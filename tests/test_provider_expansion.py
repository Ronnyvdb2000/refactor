from datetime import date,timedelta,datetime,timezone
import json
from unittest.mock import Mock
import pandas as pd
import pytest
from common.provider_universe import live_symbols,reserve_credits
from common.free_provider_clients import FreeClient,US_SYMBOLS
from common.provider_quotes import collect
from common.shared_quotes import Quotes,canonical
from maintenance.provider_live import ensure
from test_shared_quotes import Objects
from test_provider_quotes import history,publish,NOW


def test_32_symbol_config_matches_active_source_lists_and_keeps_old_probes_small():
    from common.io import load_active_tickers_from_file
    mapping=live_symbols()
    assert len(mapping)==32 and mapping['AAPL']=='NASDAQ' and mapping['RL']=='NYSE'
    assert set(mapping)-set(US_SYMBOLS)<=set(load_active_tickers_from_file('data/tickers_057x.txt'))
    default=FreeClient('twelve_data','test')
    assert default.symbols==US_SYMBOLS and default.limit==4
    expanded=FreeClient('twelve_data','test',symbols=mapping,limit=32)
    assert expanded.limit==32
    with pytest.raises(ValueError):FreeClient('twelve_data','test',limit=32)
    with pytest.raises(ValueError):FreeClient('twelve_data','test',symbols={'FAKE':'NYSE'},limit=1)


def test_free_credit_limit_is_atomic_conservative_and_resets_per_utc_day():
    objects=Objects();store=Quotes(objects,'test');day=date(2026,12,25)
    assert all(reserve_credits(store,32,day) for _ in range(4))
    assert not reserve_credits(store,1,day)
    assert reserve_credits(store,32,day+timedelta(days=1))
    assert json.loads(objects.data[f'market-data/v1/provider-bulk/credits/{day}.json'])['reserved']==128


def test_corrupt_credit_ledger_never_grants_api_budget():
    objects=Objects();store=Quotes(objects,'test');day=date(2026,12,25)
    reserve_credits(store,32,day)
    objects.put_object(Bucket='test',Key=f'market-data/v1/provider-bulk/credits/{day}.json',Body=canonical({'version':1,'day':str(day),'reserved':-1}))
    with pytest.raises(ValueError,match='Invalid provider credit ledger'):reserve_credits(store,32,day)


def test_migration_from_two_to_32_symbols_refreshes_once_then_reuses(tmp_path):
    from maintenance.provider_live import POINTER
    mapping=live_symbols();objects=Objects()
    store,oldkey,_=publish(objects,pd.concat([history(t) for t in US_SYMBOLS],ignore_index=True),{'AAPL':'yahoo','RL':'yahoo'})
    objects.put_object(Bucket='test',Key=POINTER,Body=canonical(dict(version=1,manifest_key=oldkey,available_at=NOW.isoformat())))
    frames=pd.concat([history(t) for t in mapping],ignore_index=True)
    _,newkey,_=publish(objects,frames,{t:'yahoo' for t in mapping})
    collector=Mock(return_value={'manifest_key':newkey,'calls':{'twelve_data':32,'yahoo_functions':32}})
    report=ensure(store,tmp_path,now=NOW,collector=collector)
    assert not report['reused'] and report['rows']==32*501 and len(report['sources'])==32
    second=ensure(store,tmp_path,now=NOW,collector=Mock(side_effect=AssertionError('No recollection')))
    assert second['reused'] and second['manifest_key']==newkey
    collector.assert_called_once()


def test_expanded_route_accepts_free_symbols_and_only_missing_symbol_uses_yahoo():
    mapping=live_symbols();names=['AAPL','ABT','RL']
    client=Mock();client.history.side_effect=lambda t,*a,**k:None if t=='ABT' else history(t)
    fallback=Mock(side_effect=lambda names,**kwargs:history(names[0]).assign(Close=11.2))
    result,calls=collect(names,date(2026,12,24),client,yahoo_loader=fallback)
    assert result['complete'] and calls==['ABT']
    assert result['accepted']['ABT']['provider']=='yahoo'
    assert result['accepted']['RL']['provider']=='twelve_data_free'


def test_active_exclusions_do_not_make_provider_requests(monkeypatch):
    from common import active_tickers
    monkeypatch.setattr(active_tickers,'filter_active_tickers',lambda names,**kwargs:[n for n in names if n!='ABT'])
    client=Mock();client.history.side_effect=lambda t,*a,**k:history(t)
    yahoo=Mock(side_effect=AssertionError('No fallback'))
    result,_=collect(['AAPL','ABT'],date(2026,12,24),client,yahoo_loader=yahoo)
    assert result['missing']==['ABT'] and client.history.call_count==1
    assert result['attempts'][-1]['status']=='excluded'


def test_request_day_boundary_stops_before_new_credit_is_consumed(monkeypatch):
    import common.free_provider_clients as module
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return cls(2026,12,26,tzinfo=timezone.utc)
    monkeypatch.setattr(module,'datetime',Clock)
    session=Mock();client=FreeClient('twelve_data','test',symbols={'ABT':'NYSE'},limit=1,
        request_day=date(2026,12,25),session=session)
    from common.provider_router import ProviderUnavailable
    with pytest.raises(ProviderUnavailable,match='day changed'):client.history('ABT',date(2026,12,24))
    assert client.calls==0;session.get.assert_not_called()


def test_spent_free_budget_uses_yahoo_without_free_http(monkeypatch,tmp_path):
    import sys
    from common import io,shared_quotes
    from maintenance import provider_bulk as bulk,project_r2_combi
    import common.free_provider_clients as clients
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    objects=Objects();monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys,'argv',['bulk']);monkeypatch.setenv('GITHUB_REF','refs/heads/main')
    monkeypatch.setenv('TWELVE_DATA_API_KEY','must-not-use')
    monkeypatch.setattr(bulk,'datetime',Clock);monkeypatch.setattr(shared_quotes,'datetime',Clock)
    monkeypatch.setattr(bulk,'live_symbols',lambda:dict(US_SYMBOLS))
    monkeypatch.setattr(bulk,'reserve_credits',lambda *args:False)
    monkeypatch.setattr(bulk,'storage',lambda:Quotes(objects,'test'))
    monkeypatch.setattr(project_r2_combi,'identity',lambda:{'GITHUB_SHA':'code'})
    session=Mock();session.get.side_effect=AssertionError('No free HTTP after budget exhaustion')
    monkeypatch.setattr(clients.requests,'Session',lambda:session)
    monkeypatch.setattr(io,'download_history',lambda names,**kwargs:history(names[0]))
    report=bulk.main()
    assert not report['credit_reserved'] and report['calls']=={'twelve_data':0,'yahoo_functions':2}
    assert report['sources']=={'AAPL':'yahoo','RL':'yahoo'}
    session.get.assert_not_called()


def test_credit_reservation_race_reloads_winner_before_spending():
    from test_shared_quotes import error
    day=date(2026,12,25)
    class Racing(Objects):
        raced=False
        def put_object(self,**kwargs):
            if '/credits/' in kwargs['Key'] and not self.raced:
                self.raced=True
                super().put_object(**dict(kwargs,Body=canonical({'version':1,'day':str(day),'reserved':64})))
                raise error(412)
            return super().put_object(**kwargs)
    objects=Racing();assert reserve_credits(Quotes(objects,'test'),32,day)
    key=f'market-data/v1/provider-bulk/credits/{day}.json'
    assert json.loads(objects.data[key])['reserved']==96


def test_expanded_pointer_does_not_replace_old_two_symbol_runs(tmp_path):
    from maintenance.provider_live import POINTER
    legacy='market-data/v1/provider-bulk/latest.json'
    assert POINTER!=legacy
    objects=Objects();mapping=live_symbols()
    store,key,_=publish(objects,pd.concat([history(t) for t in mapping],ignore_index=True),{t:'yahoo' for t in mapping})
    old_pointer=canonical({'version':1,'manifest_key':'legacy-unchanged','available_at':NOW.isoformat()})
    objects.put_object(Bucket='test',Key=legacy,Body=old_pointer)
    report=ensure(store,tmp_path,now=NOW,collector=lambda:{'manifest_key':key,'calls':{}})
    assert not report['reused'] and objects.data[legacy]==old_pointer
    assert json.loads(objects.data[POINTER])['manifest_key']==key
