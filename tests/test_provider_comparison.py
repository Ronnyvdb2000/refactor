from datetime import date
import pandas as pd
from common.provider_comparison import compare_history,company_coverage
from test_free_provider_clients import client


def frame():
    return pd.DataFrame([dict(Date=pd.Timestamp('2026-12-23'),Ticker='AAPL',
        Open=10.,High=12.,Low=9.,Close=11.,Volume=100.),
        dict(Date=pd.Timestamp('2026-12-24'),Ticker='AAPL',Open=11.,High=13.,Low=10.,Close=12.,Volume=200.)])


def test_coverage_reports_missing_latest_day_without_patching_it():
    right=frame();left=right.iloc[:1].copy()
    result=compare_history(left,right,'AAPL',date(2026,12,24))
    assert result['overlap_rows']==1 and result['missing_from_left']==['2026-12-24']
    assert result['fields']['Close']['different']==0 and not result['production_approved']
    assert len(left)==1


def test_volume_difference_is_not_hidden_by_price_agreement():
    right=frame();left=right.copy();left.loc[0,'Volume']=95.
    result=compare_history(left,right,'AAPL',date(2026,12,24))
    assert result['fields']['Volume']['different']==1
    assert result['fields']['Close']['different']==0


def test_unavailable_forward_fields_and_financial_currency_remain_unverified():
    result=company_coverage({'roeTTM':20,'bookValuePerShareQuarterly':10},
        {'currency':'USD'},{'series_latest_periods':{'quarterly:bookValue':'2026-09-30'}},
        {'currency':'USD','financialCurrency':'USD','forwardEps':3,'mostRecentQuarter':float('nan')})
    assert result['candidate_fields']['returnOnEquity']==['roeTTM']
    assert 'forwardEps' in result['missing_or_unreviewed']
    assert not result['finnhub_financial_currency_verified'] and not result['production_approved']
    assert result['yahoo_most_recent_quarter'] is None


def test_explicit_two_year_request_is_bounded_and_uses_same_adjustment_mode():
    value=client(body={},status=400)
    assert value.history('AAPL',date(2026,12,24),start=date(2024,12,25)) is None
    args=value.session.get.call_args.kwargs['params']
    assert args['start_date']=='2024-12-25' and args['end_date']=='2026-12-24'
    assert args['outputsize']==600 and args['adjust']=='all'


def test_company_profile_and_period_context_do_not_invent_reporting_currency():
    value=client('finnhub',{'symbol':'AAPL','metric':{'roeTTM':20},
        'series':{'quarterly':{'bookValue':[{'period':'2026-09-30','v':10}]}}})
    value.fundamentals('AAPL')
    assert value.fundamental_context['AAPL']['series_latest_periods']=={'quarterly:bookValue':'2026-09-30'}
    value.session.get.return_value.json.return_value={'ticker':'AAPL','currency':'USD'}
    assert value.profile('AAPL')['currency']=='USD'


def test_coverage_workflow_compares_same_window_and_keeps_bulk_private(monkeypatch,tmp_path):
    import json,sys
    from datetime import datetime,timezone
    from types import SimpleNamespace
    from common import backtest_storage,io
    from maintenance import provider_coverage as coverage
    from test_shared_quotes import Objects
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return cls(2026,12,25,12,tzinfo=timezone.utc)
    class Provider:
        def __init__(self,name,key):
            self.key=key;self.calls=0;self.last_status=200;self.fundamental_context={}
        def history(self,ticker,cutoff,*,start):
            assert str(start)=='2024-12-25'
            self.calls+=1
            return frame().iloc[:1].assign(Ticker=ticker)
        def fundamentals(self,ticker):self.calls+=1;return {'roeTTM':20}
        def profile(self,ticker):self.calls+=1;return {'ticker':ticker,'currency':'USD'}
    objects=Objects();monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys,'argv',['coverage']);monkeypatch.setattr(coverage,'datetime',Clock)
    monkeypatch.setattr(coverage,'FreeClient',Provider)
    monkeypatch.setattr(backtest_storage,'store',lambda:SimpleNamespace(client=objects,bucket='test'))
    def history(tickers,**kwargs):
        assert kwargs['start']=='2024-12-25' and kwargs['end']=='2026-12-25'
        return frame().assign(Ticker=tickers[0])
    monkeypatch.setattr(io,'download_history',history)
    import yfinance as yf
    monkeypatch.setattr(yf,'Ticker',lambda ticker:SimpleNamespace(info=dict(currency='USD',
        financialCurrency='USD',returnOnEquity=.2,forwardEps=3)))
    coverage.main()
    result=json.loads((tmp_path/'provider-coverage/report.json').read_text())
    assert result['calls']==dict(twelve_data=2,finnhub=4,yahoo_functions=4)
    assert result['quotes']['AAPL']['missing_from_left']==['2026-12-24']
    assert not result['production_enabled'] and not result['companies']['RL']['production_approved']
    bulk=json.loads(objects.data[result['r2_bulk']['key']])
    assert not bulk['production_approved'] and 'yahoo_info' in bulk['records']['RL']


def test_two_year_overlap_exercises_both_existing_pure_calculators():
    import numpy as np
    dates=pd.bdate_range(end='2026-12-24',periods=410)
    close=100+np.arange(len(dates))*.01+np.sin(np.arange(len(dates))/6)
    values=pd.DataFrame(dict(Date=dates,Ticker='AAPL',Open=close-.1,High=close+1,
        Low=close-1,Close=close,Volume=1000000.))
    result=compare_history(values,values.copy(),'AAPL',date(2026,12,24))
    assert result['overlap_rows']==410
    assert result['calculator_outputs_exact']=={'bot_00vcp':True,'bot_00mr-eod':True}
    assert not result['production_approved']


def test_calendar_skips_christmas_and_weekend_but_keeps_early_close():
    from datetime import datetime,timezone
    from common.provider_sessions import pilot_cutoff,last_session
    for day in (26,27,28):
        assert pilot_cutoff(datetime(2026,12,day,3,tzinfo=timezone.utc))==date(2026,12,24)
    assert last_session('AAPL',date(2026,12,24))==date(2026,12,24)
    assert last_session('RL',date(2026,12,25))==date(2026,12,24)


def test_calendar_detects_real_session_missing_from_both_providers():
    values=frame().iloc[:1].copy()
    result=compare_history(values,values.copy(),'AAPL',date(2026,12,27),start=date(2026,12,23))
    assert result['missing_from_left']==[]
    for side in ('left','right'):
        coverage=result['session_coverage'][side]
        assert coverage['missing_sessions']==['2026-12-24']
        assert coverage['expected_sessions']==2
        assert coverage['unexpected_sessions']==[]


def test_unknown_exchange_is_not_silently_assumed_us():
    import pytest
    from common.provider_sessions import last_session
    with pytest.raises(KeyError):last_session('ASML.AS',date(2026,12,25))


def test_router_falls_back_only_for_incomplete_ticker_and_reports_remaining_gap():
    from unittest.mock import Mock
    from common.provider_router import route
    from common.provider_sessions import validate_quote_sessions
    # 24 December was open; 25-27 December were closed.
    full=frame()
    full=pd.concat([full,pd.DataFrame([dict(Date=pd.Timestamp('2026-12-28'),
        Ticker='AAPL',Open=11.,High=13.,Low=10.,Close=12.,Volume=200.)])],ignore_index=True)
    broken=full[full.Date!=pd.Timestamp('2026-12-24')].copy()
    first=lambda ticker:(full if ticker=='AAPL' else broken).assign(Ticker=ticker)
    fallback=Mock(side_effect=lambda ticker:full.assign(Ticker=ticker))
    validate=lambda ticker,data:validate_quote_sessions(ticker,data,date(2026,12,28))
    result=route(['AAPL','RL'],[('first',first),('fallback',fallback)],validate)
    assert result['complete'] and fallback.call_args.args==('RL',)
    assert result['accepted']['AAPL']['provider']=='first'
    unavailable=route(['AAPL','RL'],[('first',first),('fallback',lambda ticker:None)],validate)
    assert unavailable['missing']==['RL'] and 'AAPL' in unavailable['accepted']
    assert unavailable['attempts'][1]['reason']=='Quote session coverage unavailable'
