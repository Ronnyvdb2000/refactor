import json
from datetime import timedelta
from unittest.mock import Mock
import pandas as pd
import pytest
from common.shared_quotes import Quotes,canonical
from maintenance.provider_live import ensure,POINTER
from test_provider_quotes import history,publish,NOW
from test_shared_quotes import Objects


@pytest.fixture(autouse=True)
def two_symbol_cache_contract(monkeypatch):
    from maintenance import provider_live
    from common import provider_subset
    from common.free_provider_clients import US_SYMBOLS
    monkeypatch.setattr(provider_live,'live_symbols',lambda:dict(US_SYMBOLS))
    monkeypatch.setattr(provider_subset,'live_symbols',lambda:dict(US_SYMBOLS))


def package(objects):
    frames=pd.concat([history(t) for t in ('AAPL','RL')],ignore_index=True)
    store,key,_=publish(objects,frames,{'AAPL':'twelve_data_free','RL':'yahoo'})
    return store,key


def test_first_prepare_collects_and_second_prepare_reuses_without_provider_calls(tmp_path):
    objects=Objects();store,key=package(objects)
    collect=Mock(return_value={'manifest_key':key,'calls':{'twelve_data':2,'yahoo_functions':1}})
    first=ensure(store,tmp_path/'first',now=NOW,collector=collect)
    second=ensure(store,tmp_path/'second',now=NOW,collector=Mock(side_effect=AssertionError('No provider calls')))
    assert not first['reused'] and second['reused']
    assert first['manifest_key']==second['manifest_key']==key and second['provider_calls']==0
    collect.assert_called_once()
    assert json.loads(objects.data[POINTER])['manifest_key']==key


def test_old_pointer_is_refreshed_but_future_pointer_is_rejected(tmp_path):
    objects=Objects();store,key=package(objects)
    objects.put_object(Bucket='test',Key=POINTER,Body=canonical(dict(version=1,manifest_key=key,
        available_at=(NOW-timedelta(days=1)).isoformat())))
    collect=Mock(return_value={'manifest_key':key,'calls':{}})
    assert not ensure(store,tmp_path,now=NOW,collector=collect)['reused']
    objects.put_object(Bucket='test',Key=POINTER,Body=canonical(dict(version=1,manifest_key=key,
        available_at=(NOW+timedelta(seconds=1)).isoformat())))
    with pytest.raises(ValueError,match='Future shared'):ensure(store,tmp_path,now=NOW,collector=collect)
    assert collect.call_count==1


def test_corrupt_pointer_does_not_trigger_silent_provider_retry(tmp_path):
    objects=Objects();store=Quotes(objects,'test')
    objects.put_object(Bucket='test',Key=POINTER,Body=canonical(dict(version=1,manifest_key='foreign')))
    collect=Mock()
    with pytest.raises(ValueError):ensure(store,tmp_path,now=NOW,collector=collect)
    collect.assert_not_called()


def consumer_environment(monkeypatch, tmp_path, now):
    from datetime import datetime
    from common import central_quote_reader as central
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now
    monkeypatch.setattr(central, 'datetime', Clock)
    def export(folder, *, now, tickers):
        folder.mkdir(parents=True, exist_ok=True)
        value = canonical(dict(version=1, available_at=now.isoformat(), years=2,
                               entries={}, unavailable=[]))
        (folder/'manifest.json').write_bytes(value)
        (folder/'manifest.sha256').write_text(central.digest(value))
        return dict(reused_tickers=0, unavailable=0, folder=str(folder))
    export = Mock(side_effect=export)
    monkeypatch.setattr(central, 'materialize', export)
    monkeypatch.setattr(central, 'consumer_tickers', lambda _: ['AAPL', 'RL'])
    monkeypatch.setenv('SHARED_QUOTES_CONSUMER', 'bot_00mr-eod')
    monkeypatch.setenv('GITHUB_ENV', str(tmp_path/'env'))
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(tmp_path/'summary'))
    monkeypatch.chdir(tmp_path)
    return export


def test_fresh_consumer_admission_preserves_exact_prepared_package(monkeypatch, tmp_path):
    from maintenance.provider_live import fetch_for_consumer
    objects=Objects();store,key=package(objects)
    export=consumer_environment(monkeypatch,tmp_path,NOW)
    report=fetch_for_consumer(store,key,tmp_path/'shared',now=NOW)
    assert report['status']=='shared_package_ready' and report['shared_package_enabled']
    assert report['provider_requests_in_admission']==0
    value=json.loads((tmp_path/'shared/manifest.json').read_text())
    assert value['cutoff']==report['prepared_cutoff']
    assert 'SHARED_QUOTES_SUBSET_PATH='+str(tmp_path/'shared') in (tmp_path/'env').read_text()
    export.assert_called_once()


@pytest.mark.parametrize('hours',[13,22])
def test_expired_consumer_package_uses_only_current_native_data(monkeypatch,tmp_path,hours):
    from common import io
    from maintenance.provider_live import fetch_for_consumer
    objects=Objects();store,key=package(objects)
    now=NOW+timedelta(hours=hours)
    export=consumer_environment(monkeypatch,tmp_path,now)
    folder=tmp_path/'shared'
    store.fetch(key,folder,now=NOW)  # Simulate an existing local materialization.
    report=fetch_for_consumer(store,key,folder,now=now)
    assert report['status']=='expired_shared_package_native_route'
    assert not report['shared_package_enabled'] and not (folder/'manifest.json').exists()
    assert report['provider_requests_in_admission']==0
    assert 'expired_shared_package_native_route' in (tmp_path/'summary').read_text()
    assert json.loads((tmp_path/'results/shared_quote_admission.json').read_text())==report
    # Apply the environment exported to later Actions steps.
    for line in (tmp_path/'env').read_text().splitlines():
        name,_,value=line.partition('=')
        monkeypatch.setenv(name,value)
    native=history('AAPL').assign(Close=11.5)
    download=Mock(return_value=native)
    monkeypatch.setattr(io,'_download_yahoo_history',download)
    actual=io.download_history(['AAPL'])
    pd.testing.assert_frame_equal(actual,native)
    download.assert_called_once()
    assert download.call_args.args[0]==['AAPL']
    export.assert_called_once()


def test_midnight_cutoff_change_never_reuses_previous_days_rows(monkeypatch,tmp_path):
    from datetime import datetime, timezone
    from common.provider_quotes import history_start
    from common.provider_sessions import calendar
    from maintenance.provider_live import fetch_for_consumer
    start=datetime(2026,12,30,23,58,tzinfo=timezone.utc)
    cutoff=(start-timedelta(days=1)).date()
    frames=[]
    for ticker in ('AAPL','RL'):
        dates=calendar(ticker,history_start(cutoff),cutoff).sessions_in_range(history_start(cutoff),cutoff)
        frames.append(pd.DataFrame(dict(Date=dates,Ticker=ticker,Open=10.,High=12.,Low=9.,Close=11.,Volume=1e6)))
    store=Quotes(Objects(),'test')
    key,_=store.publish(pd.concat(frames,ignore_index=True),['AAPL','RL'],cutoff=str(cutoff),
        started_at=start.isoformat(),completed_at=start.isoformat(),identity={'GITHUB_SHA':'code'},
        universe_hash='a'*64,provider_sources={'AAPL':'yahoo','RL':'yahoo'})
    now=start+timedelta(minutes=12)
    consumer_environment(monkeypatch,tmp_path,now)
    result=fetch_for_consumer(store,key,tmp_path/'shared',now=now)
    assert result['status']=='expired_shared_package_native_route'
    assert result['prepared_cutoff']=='2026-12-29'
    assert not (tmp_path/'shared/manifest.json').exists()


@pytest.mark.parametrize('failure',['future','manifest_digest','block_digest','unreviewed_universe'])
def test_consumer_admission_does_not_hide_future_corrupt_or_unreviewed_packages(monkeypatch,tmp_path,failure):
    from maintenance import provider_live as live
    objects=Objects();store,key=package(objects)
    now=NOW+timedelta(hours=22)
    if failure=='future':
        now=NOW-timedelta(seconds=1)
    elif failure=='manifest_digest':
        objects.data[key]+=b' '
    elif failure=='block_digest':
        value=json.loads(objects.data[key])
        objects.data[value['blocks'][0]['key']]+=b'corrupt'
    else:
        monkeypatch.setattr(live,'live_symbols',lambda:{'AAPL':'XNAS','RL':'XNYS','MSFT':'XNAS'})
    export=consumer_environment(monkeypatch,tmp_path,now)
    with pytest.raises(ValueError):
        live.fetch_for_consumer(store,key,tmp_path/'shared',now=now)
    export.assert_not_called()
    assert not (tmp_path/'env').exists()
    assert not (tmp_path/'shared/manifest.json').exists()


def test_live_overlay_reuses_two_tickers_and_only_fetches_remaining(monkeypatch,tmp_path):
    from datetime import datetime
    from common import io,shared_quotes,provider_subset
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    objects=Objects();store,key=package(objects);store.fetch(key,tmp_path,now=NOW)
    monkeypatch.setattr(shared_quotes,'datetime',Clock);monkeypatch.setattr(provider_subset,'datetime',Clock)
    monkeypatch.setenv('SHARED_QUOTES_SUBSET_PATH',str(tmp_path));monkeypatch.setenv('SHARED_QUOTES_CONSUMER','bot_00vcp')
    other=history('AAPL').assign(Ticker='OTHER')
    download=Mock(return_value=other)
    monkeypatch.setattr(io,'_download_yahoo_history',download)
    result=io.download_history(['AAPL','OTHER','RL'])
    assert set(result.Ticker)=={'AAPL','RL','OTHER'}
    assert download.call_count==1 and download.call_args.args[0]==['OTHER']
    download.reset_mock()
    assert set(io.download_history(['AAPL','RL']).Ticker)=={'AAPL','RL'}
    download.assert_not_called()
    io.download_history(['AAPL'],period='1y')
    assert download.call_args.args[0]==['AAPL']


def test_daily_workflows_prepare_before_writer_and_use_same_subset():
    from common.shared_quotes import policy
    assert policy()['activation']=='limited_live_subset'
    from common.provider_universe import live_symbols
    assert policy()['live_subset_tickers']==sorted(live_symbols())
    from pathlib import Path
    import yaml
    for name,job,consumer in [('run_00vcp.yml','bot-00vcp-r2','bot_00vcp'),('run_00mrEOD.yml','bot-00mr-eod-r2','bot_00mr-eod')]:
        value=yaml.safe_load((Path('.github/workflows')/name).read_text());jobs=value['jobs']
        assert 'prepare-quotes' in jobs[job]['needs']
        assert jobs['prepare-quotes']['concurrency']['group']=='refactor-yahoo-daily'
        assert jobs[job]['env']['SHARED_QUOTES_CONSUMER']==consumer
        assert jobs[job]['env']['SHARED_QUOTES_SUBSET_PATH']=='shared-provider-quotes'
        assert any('provider_live fetch' in s.get('run','') for s in jobs[job]['steps'])
        assert jobs[job]['concurrency']['group']=='project-r2-writer'


def test_empty_reviewed_subset_does_not_block_other_tickers(monkeypatch,tmp_path):
    from datetime import datetime
    from common import io,shared_quotes,provider_subset
    from common.shared_quotes import empty_frame
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    objects=Objects();store=Quotes(objects,'test')
    key,_=store.publish(empty_frame(),['AAPL','RL'],cutoff='2026-12-24',
        started_at=NOW.isoformat(),completed_at=NOW.isoformat(),identity={'GITHUB_SHA':'code'},
        universe_hash='a'*64,provider_sources={})
    fetched,value,_=store.fetch(key,tmp_path,now=NOW)
    assert fetched.empty and value['missing']==['AAPL','RL'] and value['quality']=='partial'
    monkeypatch.setattr(shared_quotes,'datetime',Clock);monkeypatch.setattr(provider_subset,'datetime',Clock)
    monkeypatch.setenv('SHARED_QUOTES_SUBSET_PATH',str(tmp_path));monkeypatch.setenv('SHARED_QUOTES_CONSUMER','bot_00mr-eod')
    download=Mock(return_value=history('AAPL').assign(Ticker='OTHER'))
    monkeypatch.setattr(io,'_download_yahoo_history',download)
    result=io.download_history(['AAPL','RL','OTHER'])
    assert set(result.Ticker)=={'OTHER'} and download.call_args.args[0]==['OTHER']


@pytest.mark.parametrize('empty',[False,True])
def test_prepare_cli_proves_reuse_and_live_overlay_without_yahoo(monkeypatch,tmp_path,empty):
    import sys
    from datetime import datetime
    from common import io,shared_quotes,provider_subset
    from common.shared_quotes import empty_frame
    from maintenance import provider_live as live,provider_bulk as bulk
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    objects=Objects()
    if empty:
        store=Quotes(objects,'test')
        key,_=store.publish(empty_frame(),['AAPL','RL'],cutoff='2026-12-24',started_at=NOW.isoformat(),
            completed_at=NOW.isoformat(),identity={'GITHUB_SHA':'code'},universe_hash='a'*64,provider_sources={})
    else:store,key=package(objects)
    monkeypatch.setattr(live,'storage',lambda:store)
    collect=Mock(return_value={'manifest_key':key,'calls':{'twelve_data':2,'yahoo_functions':2}})
    monkeypatch.setattr(bulk,'main',collect)
    for module in (live,shared_quotes,provider_subset):monkeypatch.setattr(module,'datetime',Clock)
    monkeypatch.setenv('GITHUB_REF','refs/heads/main');monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys,'argv',['live','prepare','--verify-reuse'])
    download=Mock(side_effect=AssertionError('No consumer Yahoo calls'))
    monkeypatch.setattr(io,'_download_yahoo_history',download)
    live.main()
    report=json.loads((tmp_path/'provider-live/report.json').read_text())
    assert report['second_prepare_reused'] and all(report['overlay_verified'].values())
    assert report['verification_scope']['bot_00cs']=='quote_input_only'
    assert report['verification_scope']['bot_00dm']=='quote_input_only'
    assert report['verification_scope']['bot_01cointegr']=='calculator'
    assert report['verification_scope']['bot_01marktsent']=='technical_only'
    assert report['verification_scope']['bot_00vcp']=='calculator'
    assert report['verification_scope']['bot_01beurssign']=='technical_only'
    assert report['verification_scope']['bot_00oshaughnessy']=='momentum_only'
    assert set(report['adapter_verified'])=={'bot_01beurssign','bot_01volhunter','bot_00oshaughnessy'}
    assert all(report['adapter_verified'].values())
    assert report['rows']==(0 if empty else 1002)
    collect.assert_called_once();download.assert_not_called()
