from datetime import date
from unittest.mock import Mock
import pytest
from common.free_provider_clients import FreeClient
from common.provider_router import ProviderUnavailable


def client(provider='twelve_data',body=None,status=200):
    session=Mock();session.get.return_value.status_code=status
    session.get.return_value.json.return_value=body or {}
    return FreeClient(provider,'secret',session=session,pause=lambda seconds:None)


@pytest.mark.parametrize('provider',['finnhub','twelve_data'])
def test_key_is_only_in_header_and_no_demo_substitution(provider):
    value=client(provider)
    value.get('/test',{'symbol':'AAPL'})
    args,kwargs=value.session.get.call_args
    assert 'secret' not in args[0] and 'secret' not in str(kwargs['params'])
    assert 'secret' in str(kwargs['headers']) and kwargs['timeout']==20


@pytest.mark.parametrize('status',[401,403,429,500])
def test_quota_and_access_errors_stop_further_calls(status):
    value=client(status=status)
    for _ in range(2):
        with pytest.raises(ProviderUnavailable):value.get('/test',{})
    assert value.calls==1 and value.session.get.call_count==1 and value.last_status==status


def test_unsupported_international_tickers_cost_no_credits():
    value=client()
    assert value.history('ASML.AS',date(2026,12,24)) is None
    value.session.get.assert_not_called()


def test_company_raw_metrics_are_not_promoted_to_hoogland_package():
    value=client('finnhub',{'symbol':'AAPL','metric':{'roeTTM':20}})
    assert value.fundamentals('AAPL')=={'roeTTM':20}
    value.session.get.return_value.json.return_value={'symbol':'RL','metric':{}}
    with pytest.raises(ValueError):value.fundamentals('AAPL')


def test_quote_fields_dates_currency_and_duplicates_are_checked():
    body=dict(meta=dict(symbol='AAPL',currency='USD',exchange='NASDAQ',interval='1day'),
        values=[dict(datetime='2026-12-24',open='10',high='12',low='9',close='11',volume='100')])
    value=client(body=body)
    frame=value.history('AAPL',date(2026,12,24))
    assert len(frame)==1 and frame.Close.iloc[0]==11
    body['values'][0]['close']='13'
    with pytest.raises(ValueError):value.history('AAPL',date(2026,12,24))
    body['values'][0]['close']='11';body['meta']['currency']='EUR'
    with pytest.raises(ValueError):value.history('AAPL',date(2026,12,24))


def test_missing_key_and_pilot_budget_prevent_network_calls():
    value=client();value.key=''
    with pytest.raises(ProviderUnavailable):value.get('/test',{})
    value.session.get.assert_not_called()
    value.key='secret';value.limit=1;value.get('/test',{})
    with pytest.raises(ProviderUnavailable):value.get('/test',{})
    assert value.calls==1


@pytest.mark.parametrize('missing_ticker',[None,'RL'])
def test_shadow_pilot_only_sends_missing_tickers_to_yahoo(monkeypatch,tmp_path,missing_ticker):
    import json
    import sys
    from datetime import datetime,timezone
    from types import SimpleNamespace
    import pandas as pd
    from common import backtest_storage,io
    from maintenance import free_provider_pilot as pilot
    from test_shared_quotes import Objects
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return cls(2026,12,25,12,tzinfo=timezone.utc)
    class Provider:
        def __init__(self,name,key):self.key=key;self.calls=0;self.last_status=200
        def fundamentals(self,ticker):self.calls+=1;return {'roeTTM':20}
        def history(self,ticker,cutoff):
            self.calls+=1
            if ticker==missing_ticker:return None
            return pd.DataFrame([dict(Date=pd.Timestamp('2026-12-24'),Ticker=ticker,
                Open=10.,High=12.,Low=9.,Close=11.,Volume=100.)])
    objects=Objects()
    monkeypatch.chdir(tmp_path);monkeypatch.setattr(sys,'argv',['pilot'])
    monkeypatch.setattr(pilot,'datetime',Clock);monkeypatch.setattr(pilot,'FreeClient',Provider)
    monkeypatch.setenv('FINNHUB_API_KEY','private');monkeypatch.setenv('TWELVE_DATA_API_KEY','private')
    monkeypatch.setattr(backtest_storage,'store',lambda:SimpleNamespace(client=objects,bucket='test'))
    yahoo=Mock(return_value=pd.DataFrame([dict(Date=pd.Timestamp('2026-12-24'),
        Open=10.,High=12.,Low=9.,Close=11.,Volume=100.,Ticker='RL',extra=123)]))
    monkeypatch.setattr(io,'download_history',yahoo)
    pilot.main()
    report=json.loads((tmp_path/'provider-pilot/report.json').read_text())
    assert report['complete'] and len(report['accepted'])==2
    assert report['calls']=={'twelve_data':2,'finnhub':2}
    assert not report['production_enabled'] and 'private' not in json.dumps(report)
    bulk=json.loads(objects.data[report['r2_shadow_bulk']['key']])
    assert not bulk['production_approved'] and set(bulk['quotes'])=={'AAPL','RL'}
    assert bulk['finnhub_unreviewed_fundamentals']['RL']=={'roeTTM':20}
    if missing_ticker is None:yahoo.assert_not_called()
    else:
        assert yahoo.call_count==1 and yahoo.call_args.args[0]==['RL']
        assert report['accepted']['RL']['provider']=='yahoo'
