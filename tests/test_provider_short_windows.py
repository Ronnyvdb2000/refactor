"""Native short-window price readers reuse intact packages without company/FX mixing."""
from datetime import datetime
import json
from pathlib import Path
from unittest.mock import Mock
import numpy as np
import pandas as pd
import pytest
import yaml
from common.shared_quotes import empty_frame,Quotes
from common.provider_subset import prepared_daily
from maintenance.shared_quote_pilot import calculate,calculate_prepared,DIRECT_DAILY_CONSUMERS
from test_provider_quotes import history,publish,NOW
from test_shared_quotes import Objects


@pytest.fixture
def package(tmp_path,monkeypatch):
    from common import shared_quotes,provider_subset
    from strats import bot_01beurssign as beurs,bot_01volhunter as vol,bot_00oshaughnessy as osh
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    for module in (shared_quotes,provider_subset):monkeypatch.setattr(module,'datetime',Clock)
    for module in (beurs,vol,osh):monkeypatch.setattr(module,'today_str',lambda:NOW.date().isoformat())
    monkeypatch.setattr(provider_subset,'live_symbols',lambda:{'AAPL':'NASDAQ','RL':'NYSE'})
    frames=[]
    for ticker in ('AAPL','RL'):
        frame=history(ticker)
        ramp=np.arange(len(frame))*.015+np.sin(np.arange(len(frame))*.1)*.1
        for col in ('Open','High','Low','Close'):frame[col]+=ramp
        frames.append(frame)
    frame=pd.concat(frames,ignore_index=True)
    objects=Objects();store,key,_=publish(objects,frame,{'AAPL':'yahoo','RL':'twelve_data_free'})
    store.fetch(key,tmp_path,now=NOW)
    monkeypatch.delenv('SHARED_QUOTES_PATH',raising=False)
    monkeypatch.setenv('SHARED_QUOTES_SUBSET_PATH',str(tmp_path))
    return tmp_path,frame


@pytest.mark.parametrize('consumer',DIRECT_DAILY_CONSUMERS)
def test_native_adapters_match_real_calculations_with_yahoo_forbidden(package,monkeypatch,consumer):
    folder,frame=package
    monkeypatch.setenv('SHARED_QUOTES_CONSUMER',consumer)
    assert calculate_prepared(['AAPL','RL'],consumer)==calculate(frame,consumer)


@pytest.mark.parametrize('consumer,months',[('bot_01beurssign',6),('bot_01volhunter',8),('bot_00oshaughnessy',12)])
def test_calendar_ranges_are_sliced_without_changing_price_values(package,monkeypatch,consumer,months):
    folder,baseline=package;monkeypatch.setenv('SHARED_QUOTES_CONSUMER',consumer)
    begin=pd.Timestamp(NOW.date())-pd.DateOffset(months=months)
    selected,actual=prepared_daily(['AAPL','RL','OTHER','AAPL'],consumer,start=begin.date().isoformat(),end='2026-12-25')
    assert selected==['AAPL','RL']
    expected=baseline.loc[(baseline.Date>=begin)&(baseline.Date<pd.Timestamp('2026-12-25'))].reset_index(drop=True)
    pd.testing.assert_frame_equal(actual,expected,check_exact=True)
    assert actual.Date.max()==pd.Timestamp('2026-12-24')


def test_older_request_does_not_splice_two_years_into_longer_history(package,monkeypatch):
    monkeypatch.setenv('SHARED_QUOTES_CONSUMER','bot_00oshaughnessy')
    selected,frame=prepared_daily(['AAPL'],'bot_00oshaughnessy',start='2021-01-01')
    assert selected==[] and frame.empty


def test_oshaughnessy_long_momentum_and_non_subset_use_whole_original_route(package,monkeypatch):
    from strats import bot_00oshaughnessy as osh
    folder,frame=package;monkeypatch.setenv('SHARED_QUOTES_CONSUMER','bot_00oshaughnessy')
    ticker=Mock();ticker.history.return_value=frame[frame.Ticker=='AAPL'].drop(columns='Ticker').set_index('Date')
    factory=Mock(return_value=ticker);monkeypatch.setattr(osh.yf,'Ticker',factory)
    osh.bereken_momentum_pct('AAPL',36)
    assert factory.call_args.args==('AAPL',)
    assert ticker.history.call_args.kwargs['start']=='2023-12-12'
    factory.reset_mock();ticker.reset_mock()
    osh.bereken_momentum_pct('OTHER',6)
    assert factory.call_args.args==('OTHER',) and ticker.history.call_args.kwargs['start']=='2026-06-12'


def test_volhunter_only_downloads_other_names_and_retains_shared_on_provider_stop(package,monkeypatch):
    from strats import bot_01volhunter as vol
    folder,frame=package;monkeypatch.setenv('SHARED_QUOTES_CONSUMER','bot_01volhunter')
    calls=[]
    def fail(tickers,**kwargs):
        calls.append(tickers)
        raise vol.YFRateLimitError()
    monkeypatch.setattr(vol.yf,'download',fail)
    monkeypatch.setattr(vol,'pause',lambda *args:None)
    forbidden=Mock(side_effect=AssertionError('No individual shared-ticker fallback'))
    monkeypatch.setattr(vol.yf,'Ticker',forbidden)
    gate=vol.RequestGate();out=vol.download_batch(['AAPL','OTHER','RL'],gate=gate)
    assert set(out)=={'AAPL','RL'} and gate.blocked_reason
    assert calls==[['OTHER'],['OTHER']]
    forbidden.assert_not_called()


@pytest.mark.parametrize('consumer',DIRECT_DAILY_CONSUMERS)
def test_declared_missing_shared_tickers_are_not_retried(package,monkeypatch,consumer):
    from strats import bot_01beurssign as beurs,bot_01volhunter as vol,bot_00oshaughnessy as osh
    folder,_=package;objects=Objects();store=Quotes(objects,'test')
    key,_=store.publish(empty_frame(),['AAPL','RL'],cutoff='2026-12-24',started_at=NOW.isoformat(),
        completed_at=NOW.isoformat(),identity={'GITHUB_SHA':'code'},universe_hash='a'*64,provider_sources={})
    store.fetch(key,folder,now=NOW);monkeypatch.setenv('SHARED_QUOTES_CONSUMER',consumer)
    forbidden=Mock(side_effect=AssertionError('No hidden retry for declared missing data'))
    monkeypatch.setattr(beurs.yf,'Ticker',forbidden);monkeypatch.setattr(vol.yf,'download',forbidden)
    if consumer=='bot_01beurssign':
        with pytest.raises(beurs.DataUnavailable):beurs.analyse_ticker('AAPL',beurs.MODUS_CFG['live'],False)
    elif consumer=='bot_01volhunter':
        issues=[];assert vol.download_batch(['AAPL','RL'],issues=issues)=={} and len(issues)==2
    else:assert np.isnan(osh.bereken_momentum_pct('AAPL',6))
    forbidden.assert_not_called()


@pytest.mark.parametrize('consumer',DIRECT_DAILY_CONSUMERS)
def test_corrupt_package_never_triggers_fallback(package,monkeypatch,consumer):
    from strats import bot_01beurssign as beurs,bot_01volhunter as vol,bot_00oshaughnessy as osh
    folder,_=package;(folder/'quotes.parquet').write_bytes(b'corrupt')
    monkeypatch.setenv('SHARED_QUOTES_CONSUMER',consumer)
    forbidden=Mock(side_effect=AssertionError('Corruption must not become a Yahoo retry'))
    monkeypatch.setattr(beurs.yf,'Ticker',forbidden);monkeypatch.setattr(vol.yf,'download',forbidden)
    if consumer=='bot_00oshaughnessy':assert np.isnan(osh.bereken_momentum_pct('AAPL',6))
    else:
        with pytest.raises(ValueError,match='integrity'):
            if consumer=='bot_01beurssign':beurs.analyse_ticker('AAPL',beurs.MODUS_CFG['live'],False)
            else:vol.download_batch(['AAPL'])
    forbidden.assert_not_called()


def test_us_insiders_remain_explicit_separate_company_request(package,monkeypatch):
    from strats import bot_01beurssign as beurs
    monkeypatch.setenv('SHARED_QUOTES_CONSUMER','bot_01beurssign')
    insider=Mock(return_value=123.);monkeypatch.setattr(beurs,'_insider_net_shares',insider)
    forbidden=Mock(side_effect=AssertionError('No Yahoo history for shared ticker'))
    monkeypatch.setattr(beurs.yf,'Ticker',forbidden)
    us=beurs.analyse_ticker('AAPL',beurs.MODUS_CFG['live'],True)
    technical=beurs.analyse_ticker('AAPL',beurs.MODUS_CFG['live'],False)
    assert us.insider_net_shares==123. and us.max_score==4 and technical.max_score==3
    assert us.score==technical.score+1
    insider.assert_called_once_with('AAPL');forbidden.assert_not_called()


def test_workflow_routes_keep_writer_boundaries_and_same_budget():
    routes=[('run_01beurssign.yml','prepare-source-r2','bot_01beurssign'),
        ('run_01beurssignfull.yml','bot-01beurssig-full-r2','bot_01beurssign'),
        ('run_01volatieledipscan.yml','bot-01volhunter-r2','bot_01volhunter'),
        ('run_00oshaughnessy.yml','bot-00oshaughnessy-r2','bot_00oshaughnessy')]
    for filename,job,consumer in routes:
        jobs=yaml.safe_load((Path('.github/workflows')/filename).read_text())['jobs']
        assert jobs[job]['needs']==['backend','prepare-quotes']
        assert jobs['prepare-quotes']['concurrency']['group']=='refactor-yahoo-daily'
        assert jobs[job]['env']['SHARED_QUOTES_CONSUMER']==consumer
        assert jobs[job]['env']['SHARED_QUOTES_SUBSET_PATH']=='shared-provider-quotes'
        assert 'prepare-quotes' in jobs['pipeline-followup']['needs']
        assert sum('provider_live fetch' in s.get('run','') for s in jobs[job]['steps'])==1
        assert 'SUPABASE_DB_URL' not in json.dumps(jobs[job])
        if job=='prepare-source-r2':
            assert jobs[job]['concurrency']['group']=='refactor-yahoo-daily'
            assert not any(k.startswith('R2_') for k in jobs[job]['env'])
            assert jobs['bot-01beurssig-r2']['needs']==['backend','prepare-source-r2']
        else:assert jobs[job]['concurrency']['group']=='project-r2-writer'
    policy=json.loads(Path('config/provider_universe.json').read_text())
    assert policy['max_symbols']==128 and policy['daily_credits']==128
    consumers=json.loads(Path('config/shared_quotes.json').read_text())['enabled_consumers']
    assert len(consumers)==13
    assert not {'bot_00kr','bot_00mail','bot_01repititief','bot_01hoogl'}&set(consumers)


@pytest.mark.parametrize('consumer',DIRECT_DAILY_CONSUMERS)
def test_price_package_is_not_confused_with_usable_technical_data(package,monkeypatch,consumer):
    folder,frame=package;frame=frame.assign(Volume=0.)
    objects=Objects();store,key,_=publish(objects,frame,{'AAPL':'yahoo','RL':'yahoo'})
    store.fetch(key,folder,now=NOW);monkeypatch.setenv('SHARED_QUOTES_CONSUMER',consumer)
    assert calculate_prepared(['AAPL','RL'],consumer)==calculate(frame,consumer)


@pytest.mark.parametrize('consumer',DIRECT_DAILY_CONSUMERS)
def test_disabled_adapter_keeps_original_route_without_object_storage_dependencies(package,monkeypatch,consumer):
    import builtins
    from strats import bot_01beurssign as beurs,bot_01volhunter as vol,bot_00oshaughnessy as osh
    folder,frame=package;monkeypatch.delenv('SHARED_QUOTES_SUBSET_PATH')
    source=frame.loc[frame.Ticker=='AAPL'].drop(columns='Ticker').set_index('Date')
    ticker=Mock();ticker.history.return_value=source
    factory=Mock(return_value=ticker);batch=Mock(return_value=source)
    monkeypatch.setattr(beurs.yf,'Ticker',factory);monkeypatch.setattr(vol.yf,'download',batch)
    original=builtins.__import__
    def no_object_dependencies(name,*args,**kwargs):
        if name.startswith(('common.provider_subset','common.shared_quotes','botocore','boto3')):
            raise AssertionError('Disabled adapter must not import object storage')
        return original(name,*args,**kwargs)
    monkeypatch.setattr(builtins,'__import__',no_object_dependencies)
    if consumer=='bot_01beurssign':
        assert beurs.analyse_ticker('AAPL',beurs.MODUS_CFG['live'],False).ticker=='AAPL'
        assert ticker.history.call_args.kwargs['period']=='6mo'
    elif consumer=='bot_01volhunter':
        assert set(vol.download_batch(['AAPL']))=={'AAPL'}
        assert batch.call_args.kwargs['period']=='8mo'
    else:
        assert np.isfinite(osh.bereken_momentum_pct('AAPL',6))
        assert ticker.history.call_args.kwargs['start']=='2026-06-12'
