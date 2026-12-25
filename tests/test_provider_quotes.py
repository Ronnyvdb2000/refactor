from datetime import date,datetime,timezone
from types import SimpleNamespace
from unittest.mock import Mock
import json
import pandas as pd
import pytest
from common.free_provider_clients import US_SYMBOLS
from common.provider_quotes import collect,history_start,validate_history
from common.provider_sessions import calendar
from common.shared_quotes import Quotes,validate_manifest,local_history
from test_shared_quotes import Objects

@pytest.fixture(autouse=True)
def two_symbol_bulk_contract(monkeypatch):
    from maintenance import provider_bulk
    monkeypatch.setattr(provider_bulk,'live_symbols',lambda:dict(US_SYMBOLS))


CUT=date(2026,12,24)
NOW=datetime(2026,12,26,3,tzinfo=timezone.utc)


def history(ticker):
    dates=calendar(ticker,history_start(CUT),CUT).sessions_in_range(history_start(CUT),CUT)
    return pd.DataFrame(dict(Date=dates,Ticker=ticker,Open=10.,High=12.,Low=9.,Close=11.,Volume=1000000.))


def publish(objects,frames,sources,requested=None):
    store=Quotes(objects,'test')
    key,metrics=store.publish(frames,requested or sorted(sources),cutoff=CUT,
        started_at=NOW.isoformat(),completed_at=NOW.isoformat(),
        identity={'GITHUB_SHA':'code'},universe_hash='a'*64,provider_sources=sources)
    return store,key,metrics


def test_valid_free_snapshots_are_used_without_yahoo_price_matching():
    client=SimpleNamespace(history=Mock(side_effect=lambda ticker,*args,**kwargs:history(ticker)))
    yahoo=Mock(side_effect=AssertionError('No Yahoo needed'))
    result,calls=collect(['AAPL','RL'],CUT,client,yahoo_loader=yahoo)
    assert result['complete'] and calls==[]
    assert all(v['provider']=='twelve_data_free' for v in result['accepted'].values())
    yahoo.assert_not_called()


def test_only_incomplete_ticker_falls_back_and_packages_are_never_spliced():
    def free(ticker,*args,**kwargs):
        values=history(ticker)
        return values if ticker=='AAPL' else values.iloc[:-1].copy()
    # Different valid snapshot prices are accepted, without equality checks.
    def fallback(tickers,**kwargs):return history(tickers[0]).assign(Close=11.2).rename_axis('Price',axis=1)
    yahoo=Mock(side_effect=fallback)
    result,calls=collect(['AAPL','RL'],CUT,SimpleNamespace(history=free),yahoo_loader=yahoo)
    assert result['complete'] and calls==['RL'] and yahoo.call_count==1
    assert result['accepted']['AAPL']['provider']=='twelve_data_free'
    assert result['accepted']['RL']['package'].Close.eq(11.2).all()
    assert result['accepted']['RL']['package'].columns.name is None
    assert result['attempts'][1]['status']=='rejected'


def test_incomplete_history_is_rejected_even_when_latest_session_exists():
    with pytest.raises(ValueError,match='Quote session coverage unavailable'):
        validate_history('AAPL',history('AAPL').iloc[1:],CUT)


def test_yahoo_throttle_stops_provider_without_discarding_accepted_free_ticker():
    from common.yahoo import YahooRateLimited
    free=lambda ticker,*args,**kwargs:history(ticker) if ticker=='AAPL' else None
    yahoo=Mock(side_effect=YahooRateLimited('blocked'))
    result,calls=collect(['AAPL','RL'],CUT,SimpleNamespace(history=free),yahoo_loader=yahoo)
    assert result['missing']==['RL'] and set(result['accepted'])=={'AAPL'}
    assert result['disabled_providers']==['yahoo'] and calls==['RL']


def test_unknown_universe_never_calls_providers():
    provider=Mock()
    with pytest.raises(ValueError,match='Unreviewed quote universe'):
        collect(['ASML.AS'],CUT,provider)
    provider.history.assert_not_called()


def test_routed_manifest_preserves_sources_and_works_on_closed_calendar_day(tmp_path):
    values=pd.concat([history(t) for t in US_SYMBOLS],ignore_index=True)
    sources={'AAPL':'twelve_data_free','RL':'yahoo'}
    objects=Objects();store,key,metrics=publish(objects,values,sources)
    loaded,manifest,_=store.fetch(key,tmp_path,now=NOW)
    assert manifest['version']==2 and manifest['provider_sources']==sources
    assert manifest['cutoff']=='2026-12-24' and manifest['quality']=='complete'
    shared=local_history(tmp_path,list(US_SYMBOLS),period='2y',start=None,end=None,
        auto_adjust=True,consumer='bot_00vcp',now=NOW)
    pd.testing.assert_frame_equal(loaded,shared,check_exact=True)
    with pytest.raises(ValueError):
        validate_manifest(dict(manifest,provider_sources={'AAPL':'unknown','RL':'yahoo'}),NOW)
    with pytest.raises(ValueError):
        validate_manifest(dict(manifest,provider_sources={'AAPL':'yahoo'}),NOW)


def test_bad_provenance_and_missing_sessions_cannot_reserve_or_publish():
    objects=Objects()
    with pytest.raises(ValueError,match='Invalid routed quote provenance'):
        publish(objects,history('AAPL'),{'AAPL':'unknown'})
    with pytest.raises(ValueError,match='Quote session coverage unavailable'):
        publish(objects,history('AAPL').iloc[1:],{'AAPL':'twelve_data_free'})
    assert objects.data=={}


def test_partial_manifest_keeps_missing_ticker_explicit(tmp_path):
    objects=Objects();store,key,_=publish(objects,history('AAPL'),{'AAPL':'yahoo'},['AAPL','RL'])
    _,manifest,_=store.fetch(key,tmp_path,now=NOW)
    assert manifest['quality']=='partial' and manifest['missing']==['RL']
    assert manifest['provider_sources']=={'AAPL':'yahoo'}


@pytest.mark.parametrize('use_yahoo',[False,True])
def test_bulk_workflow_publishes_and_reads_real_shared_input(monkeypatch,tmp_path,use_yahoo):
    import sys
    from common import shared_quotes,io
    from maintenance import provider_bulk as bulk,project_r2_combi
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    class Provider:
        def __init__(self,*args,**kwargs):self.calls=0
        def history(self,ticker,*args,**kwargs):
            self.calls+=1
            return history(ticker).iloc[:-1].copy() if use_yahoo else history(ticker)
    objects=Objects();monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(io,'download_history',lambda tickers,**kwargs:history(tickers[0]).rename_axis('Price',axis=1))
    monkeypatch.setattr(sys,'argv',['bulk']);monkeypatch.setenv('GITHUB_REF','refs/heads/main')
    monkeypatch.setattr(bulk,'datetime',Clock);monkeypatch.setattr(shared_quotes,'datetime',Clock)
    monkeypatch.setattr(bulk,'FreeClient',Provider)
    monkeypatch.setattr(bulk,'storage',lambda:Quotes(objects,'test'))
    monkeypatch.setattr(project_r2_combi,'identity',lambda:{'GITHUB_SHA':'code'})
    bulk.main()
    report=json.loads((tmp_path/'provider-bulk/report.json').read_text())
    assert report['complete'] and report['calls']=={'twelve_data':2,'yahoo_functions':2 if use_yahoo else 0}
    assert all(report['verified'].values()) and report['rows']==1002
    assert report['sources']=={t:('yahoo' if use_yahoo else 'twelve_data_free') for t in US_SYMBOLS}
    assert not (tmp_path/'provider-bulk/materialized').exists()


def test_empty_bulk_fails_explicitly_without_storage_publication(monkeypatch,tmp_path):
    import sys
    from maintenance import provider_bulk as bulk
    monkeypatch.chdir(tmp_path);monkeypatch.setattr(sys,'argv',['bulk'])
    monkeypatch.setenv('GITHUB_REF','refs/heads/main')
    monkeypatch.setattr(bulk,'collect',lambda *args,**kwargs:({'complete':False,'missing':['AAPL','RL'],
        'accepted':{},'attempts':[],'disabled_providers':[]},[]))
    objects=Objects()
    monkeypatch.setattr(bulk,'storage',lambda:Quotes(objects,'test'))
    with pytest.raises(ValueError,match='No valid provider histories'):bulk.main()
    report=json.loads((tmp_path/'provider-bulk/report.json').read_text())
    assert report['publication']=='no_valid_tickers' and not report['complete']
    assert not any('/manifests/' in key for key in objects.data)
