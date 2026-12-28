from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest
import yaml

from maintenance.sel_par_prepared import PreparedInputs, frame_data, read_frame, save_ticker


DAY = date(2026, 12, 5)


def artifact(root, **changes):
    frame = pd.DataFrame({'Close':[1.2345678901234567, 2.]},
                         index=pd.date_range('2026-12-03', periods=2))
    value = dict(ticker='TEST', earliest_selection='2026-12-01',
                 fund_requested=True, history=frame_data(frame), indicators=frame_data(frame),
                 fundamentals={'market_cap':100}, fund_status='ok',
                 observed_at='2026-12-06T00:00:00+00:00')
    value.update(changes)
    entry = save_ticker(root, 'TEST', value)
    manifest = dict(version=1, status='completed', cutoff=str(DAY), tickers={'TEST':entry},
                    created_at=datetime.now(timezone.utc).isoformat())
    (root/'manifest.json').write_text(json.dumps(manifest))
    return manifest


def test_provider_frames_preserve_float_precision_and_dates():
    original = pd.DataFrame({'Close':[1.2345678901234567, float('nan')]},
                            index=pd.date_range('2026-12-03', periods=2))
    value = json.loads(json.dumps(frame_data(original), allow_nan=False))
    pd.testing.assert_frame_equal(read_frame(value), original, check_freq=False)


def test_current_head_can_use_prepared_data_but_not_unprepared_work(tmp_path):
    artifact(tmp_path)
    cache = PreparedInputs(tmp_path, DAY)
    cache.require_tickers({'TEST':[]})
    with pytest.raises(ValueError, match='unprepared tickers'):
        cache.require_tickers({'NEW':[]})
    value = cache.load('TEST', [{'datum':'2026-12-04'}])
    assert value['observed_at'] == '2026-12-06T00:00:00+00:00'
    assert value['history'].Close.iloc[0] == 1.2345678901234567
    with pytest.raises(ValueError, match='earlier history'):
        cache.load('TEST', [{'datum':'2026-11-30'}])


def test_no_fundamental_fallback_when_current_head_needs_more(tmp_path):
    artifact(tmp_path, fund_requested=False)
    with pytest.raises(ValueError, match='unprepared fundamentals'):
        PreparedInputs(tmp_path, DAY).load('TEST', [{'datum':'2026-12-04'}])


def test_reuse_keeps_original_expiry_and_never_fetches_providers(tmp_path, monkeypatch):
    import yfinance
    from maintenance import prepare_sel_par as prepare, sel_par_direct as direct
    source, target = tmp_path/'source', tmp_path/'target'
    source.mkdir()
    manifest = artifact(source)
    observed = datetime.now(timezone.utc)-timedelta(hours=12)
    manifest['created_at'] = observed.isoformat()
    (source/'manifest.json').write_text(json.dumps(manifest))
    rows = [dict(ticker='TEST', datum='2026-12-04')]
    monkeypatch.setattr(direct, 'enrichment_plan', lambda *args: (rows, {'TEST': rows}))
    monkeypatch.setattr(yfinance, 'Ticker', lambda *args: pytest.fail('unexpected provider request'))
    result = prepare.prepare_inputs(None, DAY, target, reuse_root=source)
    assert result['created_at'] == manifest['created_at']
    assert result['reused_preparation']['tickers'] == 1
    assert (target/manifest['tickers']['TEST']['file']).read_bytes() == (source/manifest['tickers']['TEST']['file']).read_bytes()
    assert PreparedInputs(target, DAY).load('TEST', rows)['observed_at'] == '2026-12-06T00:00:00+00:00'


def test_reuse_rejects_new_head_work_before_any_provider_request(tmp_path, monkeypatch):
    import yfinance
    from maintenance import prepare_sel_par as prepare, sel_par_direct as direct
    source = tmp_path/'source'
    source.mkdir()
    artifact(source)
    monkeypatch.setattr(direct, 'enrichment_plan', lambda *args: ([], {'NEW': []}))
    monkeypatch.setattr(yfinance, 'Ticker', lambda *args: pytest.fail('unexpected provider request'))
    with pytest.raises(ValueError, match='unprepared tickers'):
        prepare.prepare_inputs(None, DAY, tmp_path/'target', reuse_root=source)
    assert not (tmp_path/'target/manifest.json').exists()


def test_durable_source_check_uses_restored_connection_before_providers(tmp_path, monkeypatch):
    from maintenance import prepare_sel_par as prepare, refresh_sel_par as refresh
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('GITHUB_REPOSITORY', 'owner/repo')
    monkeypatch.setenv('GH_TOKEN', 'unused')
    monkeypatch.setattr(refresh, 'sources', lambda: {'run_01beurssignfull.yml': ['0 20 * * *']})
    monkeypatch.setattr(refresh, 'get_runs', lambda *args: [dict(
        id=123, path='.github/workflows/run_01beurssignfull.yml',
        created_at='2026-12-04T20:05:00Z', head_branch='main',
        event='workflow_dispatch', status='completed', conclusion='success')])
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value = [dict(
        cycle_id='beurssign:123', bot='beurssign', origin_run_id='123', attempts=[],
        status='paused', first_seen='2026-12-04T20:05:00+00:00',
        updated_at='2026-12-04T20:05:00+00:00', manifest=None, manifest_hash=None)]
    monkeypatch.setattr('common.project_db.connect', lambda **kwargs: pytest.fail('unexpected production runtime'))
    with pytest.raises(ValueError, match='Bronruns zijn nog bezig'):
        prepare.check_preparation_sources(conn, DAY)
    report = json.loads(Path('results/sel_par_prepare_sources.json').read_text())
    assert report['sources']['active'][0]['id'] == 123
    assert report['r2_writer_requested'] is False
    conn.close.assert_not_called()


@pytest.mark.parametrize('change', ['cutoff', 'status', 'age', 'hash', 'path'])
def test_stale_incomplete_or_corrupt_artifact_fails_closed(tmp_path, change):
    manifest = artifact(tmp_path)
    if change == 'cutoff': manifest['cutoff'] = '2026-12-04'
    if change == 'status': manifest['status'] = 'running'
    if change == 'age': manifest['created_at'] = (datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
    if change == 'hash': manifest['tickers']['TEST']['sha256'] = '0'*64
    if change == 'path': manifest['tickers']['TEST']['file'] = '../other.json'
    (tmp_path/'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        PreparedInputs(tmp_path, DAY).load('TEST', [{'datum':'2026-12-04'}])


def test_snapshot_journal_stays_frozen_and_has_no_publication_api():
    from common.project_snapshot import FrozenJournal
    source = MagicMock()
    boundary = ({'sequence':1}, 'old-etag')
    frozen = FrozenJournal(source, boundary)
    boundary[0]['sequence'] = 2
    frozen.read()[0]['sequence'] = 3
    assert frozen.read() == ({'sequence':1}, 'old-etag')
    assert not hasattr(frozen, 'fence') and not hasattr(frozen, 'append')
    source.read.assert_not_called()


def test_preparation_has_no_writer_lane_and_publish_downloads_same_attempt():
    workflow = yaml.load(Path('.github/workflows/refresh_sel_par.yml').read_text(), Loader=yaml.BaseLoader)
    prepare = workflow['jobs']['prepare-r2']
    writer = workflow['jobs']['refresh-r2']
    assert 'concurrency' not in prepare
    assert 'project_r2_run' not in json.dumps(prepare)
    assert writer['env']['SEL_PAR_PREPARED_INPUTS'] == 'prepared-inputs'
    assert 'prepare-r2' in writer['needs']
    upload = next(s for s in prepare['steps'] if s.get('with',{}).get('path') == 'prepared-inputs/')
    download = next(s for s in writer['steps'] if s.get('uses', '').split('@')[0] == 'actions/download-artifact')
    assert upload['with']['name'] == '${{ steps.identity.outputs.artifact_name }}'
    assert download['with']['name'] == '${{ needs.prepare-r2.outputs.artifact_name }}'
    identity = next(s for s in prepare['steps'] if s.get('id') == 'identity')['run']
    assert 'github.run_id' in identity and 'github.run_attempt' in identity
    assert prepare['outputs']['artifact_name'] == upload['with']['name']


def providers(monkeypatch, tickers):
    import yfinance
    from maintenance import sel_par_direct as direct
    from maintenance import prepare_sel_par as prepare
    from scripts import bouw_generieke_technicals as tech
    from scripts import bouw_generieke_fundamentals as fund
    days = pd.bdate_range('2025-01-01', '2026-12-04')
    history = pd.DataFrame({'Close':100., 'Open':99., 'High':101., 'Low':98.,
                            'Volume':1000., 'Stock Splits':0.}, index=days)
    rows = [dict(ticker=t, datum='2026-12-04', koers_selectiedatum=100.) for t in tickers]
    monkeypatch.setattr(direct, 'enrichment_plan', lambda *args:(rows, {r['ticker']:[r] for r in rows}))
    monkeypatch.setattr(tech, 'bereken_indicatoren', lambda h,i:pd.DataFrame(
        {key.upper():1. for key in direct.TECH}, index=h.index))
    monkeypatch.setattr(fund, 'haal_fundamentals_op', lambda t:({'market_cap':1000}, 'ok'))
    monkeypatch.setattr(prepare.time, 'sleep', lambda _:None)
    monkeypatch.setattr(yfinance, 'Ticker', lambda t:MagicMock(history=lambda **kw:history.copy()))
    return prepare, direct


def test_prepare_then_publish_never_calls_provider_or_sleeps_under_writer(tmp_path, monkeypatch):
    prepare, direct = providers(monkeypatch, ['TEST'])
    prepare.prepare_inputs(None, DAY, tmp_path)
    import yfinance
    from scripts import bouw_generieke_technicals as tech
    from scripts import bouw_generieke_fundamentals as fund
    def forbidden(*args, **kwargs):
        raise AssertionError('Provider/calculation/pause under writer')
    monkeypatch.setattr(yfinance, 'Ticker', forbidden)
    monkeypatch.setattr(tech, 'bereken_indicatoren', forbidden)
    monkeypatch.setattr(fund, 'haal_fundamentals_op', forbidden)
    monkeypatch.setattr(direct.time, 'sleep', forbidden)
    monkeypatch.setenv('SEL_PAR_PREPARED_INPUTS', str(tmp_path))
    writes = []
    monkeypatch.setattr(direct, 'update_row', lambda conn,row,values,dates,status:writes.append(values))
    conn = MagicMock()
    report = direct.enrich(conn, DAY)
    assert report['complete_execution'] and not report['provider_io_under_writer']
    assert report['technical_rows'] == 1 and report['fundamental_rows'] == 1
    assert writes[0]['tech_koersdatum'] == date(2026,12,4)
    observed = PreparedInputs(tmp_path, DAY).load('TEST', [{'datum':'2026-12-04'}])['observed_at']
    assert writes[0]['fund_bijgewerkt_op'].isoformat() == observed
    conn.rollback.assert_not_called()


def test_throttle_prevents_more_batches_and_success_manifest(tmp_path, monkeypatch):
    prepare, direct = providers(monkeypatch, ['A','B','C','D'])
    import yfinance
    from common.yahoo import YahooRateLimited
    calls = []
    original = yfinance.Ticker
    def ticker(t):
        if t == '^GSPC': return original(t)
        calls.append(t)
        raise YahooRateLimited('stop')
    monkeypatch.setattr(yfinance, 'Ticker', ticker)
    with pytest.raises(YahooRateLimited):
        prepare.prepare_inputs(None, DAY, tmp_path, workers=2)
    assert len(calls) <= 2 and not ({'C','D'} & set(calls))
    assert not (tmp_path/'manifest.json').exists()


def test_preparation_fetches_two_tickers_concurrently(tmp_path, monkeypatch):
    import threading
    prepare, direct = providers(monkeypatch, ['A','B'])
    import yfinance
    original = yfinance.Ticker
    barrier = threading.Barrier(2)
    def ticker(name):
        result = original(name)
        if name != '^GSPC':
            history = result.history
            def concurrent_history(**kwargs):
                barrier.wait(timeout=3)
                return history(**kwargs)
            result.history = concurrent_history
        return result
    monkeypatch.setattr(yfinance, 'Ticker', ticker)
    prepare.prepare_inputs(None, DAY, tmp_path, workers=2)
    cache = PreparedInputs(tmp_path, DAY)
    for name in ('A','B'):
        assert not cache.load(name, [{'datum':'2026-12-04'}])['history'].empty


def test_provider_error_preserves_other_prepared_tickers_without_false_success(tmp_path, monkeypatch):
    prepare, direct = providers(monkeypatch, ['A','B'])
    import yfinance
    original = yfinance.Ticker
    def ticker(name):
        if name == 'A': raise OSError('temporary provider error')
        return original(name)
    monkeypatch.setattr(yfinance, 'Ticker', ticker)
    prepare.prepare_inputs(None, DAY, tmp_path)
    cache = PreparedInputs(tmp_path, DAY)
    with pytest.raises(RuntimeError, match='temporary provider error'):
        cache.load('A', [{'datum':'2026-12-04'}])
    assert not cache.load('B', [{'datum':'2026-12-04'}])['history'].empty


def test_prepared_writer_flushes_short_batch_after_ticker_failure_and_limit(tmp_path,monkeypatch):
    prepare,direct=providers(monkeypatch,['A','B','C','D'])
    prepare.prepare_inputs(None,DAY,tmp_path)
    monkeypatch.setenv('SEL_PAR_PREPARED_INPUTS',str(tmp_path))
    def update(conn,row,*args,**kwargs):
        if row['ticker']=='B':
            raise ValueError('ordinary ticker failure')
    monkeypatch.setattr(direct,'update_row',update)
    conn=MagicMock()
    result=direct.enrich(conn,DAY,max_tickers=3)
    assert result['tickers_processed']==3 and result['deferred']==1
    assert result['errors']==[{'ticker':'B','reason':'ordinary ticker failure'}]
    assert not result['complete_execution']
    assert result['technical_rows']==2 and result['fundamental_rows']==2
    assert result['timings']['batches']==1
    conn.commit.assert_called_once()
    conn.rollback.assert_not_called()
    statements=[c.args[0] for c in conn.cursor.return_value.__enter__.return_value.execute.call_args_list]
    assert statements.count('ROLLBACK TO SAVEPOINT sel_par_ticker')==1
    assert statements.count('RELEASE SAVEPOINT sel_par_ticker')==3


def test_incomplete_ohlc_retries_provider_repair_without_filling_close(monkeypatch):
    from maintenance.prepare_sel_par import fetch_price_history
    days = pd.bdate_range('2025-01-01', '2026-12-04')
    complete = pd.DataFrame(dict(Open=99., High=101., Low=98., Close=100.,
                                 Volume=1000.), index=days)
    broken = complete.copy()
    broken.loc[days[-1], 'Close'] = float('nan')
    client = MagicMock()
    client.history.side_effect = [broken, complete]
    result, quality = fetch_price_history(client, '2025-01-01', '2026-12-05', DAY,
                                          [dict(datum='2026-12-04')])
    assert result.iloc[-1].Close == 100
    assert quality['repair_succeeded']
    assert client.history.call_args.kwargs['repair'] is True
    assert client.history.call_count == 2


def test_failed_price_repair_preserves_missing_close():
    from maintenance.prepare_sel_par import fetch_price_history
    history = pd.DataFrame(dict(Open=[99.], High=[101.], Low=[98.], Close=[float('nan')]),
                           index=pd.to_datetime(['2026-12-04']))
    client = MagicMock()
    client.history.return_value = history
    result, quality = fetch_price_history(client, '2025-01-01', '2026-12-05', DAY,
                                          [dict(datum='2026-12-04')])
    assert pd.isna(result.iloc[-1].Close)
    assert quality['invalid_price_dates'] == ['2026-12-04']
    assert not quality['repair_succeeded']


def test_valid_bar_never_retries_and_short_history_is_not_invented():
    from maintenance.prepare_sel_par import fetch_price_history
    from maintenance.sel_par_direct import technical_values
    history = pd.DataFrame(dict(Open=[99.], High=[101.], Low=[98.], Close=[100.]),
                           index=pd.to_datetime(['2026-12-04']))
    client = MagicMock()
    client.history.return_value = history
    result, quality = fetch_price_history(client, '2025-01-01', '2026-12-05', DAY,
                                          [dict(datum='2026-12-04')])
    assert client.history.call_count == 1
    assert not quality['repair_attempted']
    assert technical_values(result, '2026-12-04') == {}


def test_missing_technical_diagnostics_can_be_persisted_as_json(tmp_path, monkeypatch):
    import json
    from psycopg2.extras import Json
    prepare, direct = providers(monkeypatch, ['TEST'])
    from scripts import bouw_generieke_technicals as tech
    def incomplete(history, index):
        return pd.DataFrame({key.upper(): float('nan') for key in direct.TECH}, index=history.index)
    monkeypatch.setattr(tech, 'bereken_indicatoren', incomplete)
    prepare.prepare_inputs(None, DAY, tmp_path)
    monkeypatch.setenv('SEL_PAR_PREPARED_INPUTS', str(tmp_path))
    captured = []
    def persist(conn, row, values, dates, status):
        Json(status).getquoted()  # Exercise the actual database JSON adapter.
        captured.append(json.loads(json.dumps(status)))
    monkeypatch.setattr(direct, 'update_row', persist)
    report = direct.enrich(MagicMock(), DAY)
    assert report['errors'] == []
    assert captured[0]['technical_details']['available_sessions'] >= 252
    assert captured[0]['technical_details']['missing_features'] == direct.REQUIRED


def test_fundamental_rate_limit_retries_only_failed_ticker_after_cooldown(tmp_path,monkeypatch):
    prepare,_=providers(monkeypatch,['A','B','C'])
    from scripts import bouw_generieke_fundamentals as fund
    calls=[];waits=[]
    def fundamentals(ticker):
        calls.append(ticker)
        if ticker=='B' and calls.count('B')==1:return None,'rate_limit'
        return {'market_cap':1000},'ok'
    monkeypatch.setattr(fund,'haal_fundamentals_op',fundamentals)
    def pause(seconds):
        if seconds>=60:
            assert calls.count('A')==1 and 'C' not in calls
            waits.append(seconds)
    monkeypatch.setattr(prepare.time,'sleep',pause)
    result=prepare.prepare_inputs(None,DAY,tmp_path,workers=2,retry_delays=prepare.PROVIDER_RETRY_DELAYS)
    assert calls.count('A')==calls.count('C')==1 and calls.count('B')==2
    assert waits==[60] and result['status']=='completed'
    assert set(result['tickers'])=={'A','B','C'}


def test_provider_retry_budget_is_global_and_no_manifest_when_exhausted(tmp_path,monkeypatch):
    prepare,_=providers(monkeypatch,['A','B','C'])
    from scripts import bouw_generieke_fundamentals as fund
    calls=[];pauses=[]
    def fundamentals(ticker):
        calls.append(ticker)
        return ({'market_cap':1000},'ok') if ticker=='A' else (None,'rate_limit')
    monkeypatch.setattr(fund,'haal_fundamentals_op',fundamentals)
    monkeypatch.setattr(prepare.time,'sleep',pauses.append)
    from common.yahoo import YahooRateLimited
    with pytest.raises(YahooRateLimited,match='uitgeput'):
        prepare.prepare_inputs(None,DAY,tmp_path,workers=1,retry_delays=prepare.PROVIDER_RETRY_DELAYS)
    assert calls.count('A')==1 and calls.count('B')==4 and 'C' not in calls
    assert [s for s in pauses if s>=60]==[60,180,600]
    assert not (tmp_path/'manifest.json').exists()


def test_benchmark_429_and_ticker_throttle_share_one_retry_budget(tmp_path,monkeypatch):
    prepare,_=providers(monkeypatch,['A'])
    import yfinance
    from yfinance.exceptions import YFRateLimitError
    from scripts import bouw_generieke_fundamentals as fund
    original=yfinance.Ticker;benchmarks=[];fund_calls=[];pauses=[]
    def ticker(name):
        if name=='^GSPC':
            benchmarks.append(name)
            if len(benchmarks)==1:raise YFRateLimitError()
        return original(name)
    def fundamentals(name):
        fund_calls.append(name)
        return (None,'rate_limit') if len(fund_calls)==1 else ({'market_cap':1000},'ok')
    monkeypatch.setattr(yfinance,'Ticker',ticker)
    monkeypatch.setattr(fund,'haal_fundamentals_op',fundamentals)
    monkeypatch.setattr(prepare.time,'sleep',pauses.append)
    prepare.prepare_inputs(None,DAY,tmp_path,workers=1,retry_delays=prepare.PROVIDER_RETRY_DELAYS)
    assert [p for p in pauses if p>=60]==[60,180]
    assert len(benchmarks)==len(fund_calls)==2


def test_backoff_drains_inflight_batch_and_downshifts_to_single_worker(monkeypatch):
    from maintenance import prepare_sel_par as prepare
    from common.yahoo import YahooRateLimited
    import threading
    active=0;lock=threading.Lock();calls=[];waiting=[]
    def fetch(item):
        nonlocal active
        name=item[0]
        with lock:active+=1;calls.append(name)
        try:
            if name=='A' and calls.count('A')==1:raise YahooRateLimited('fundamental providerstop')
            return name, {'ok':True}
        finally:
            with lock:active-=1
    def pause(seconds):
        assert active==0
        if seconds>=60:
            waiting.append(seconds)
            assert 'C' not in calls
    monkeypatch.setattr(prepare.time,'sleep',pause)
    result=list(prepare.prepared_batches([(t,[]) for t in 'ABC'],fetch,2,iter([60,180,600])))
    assert {t for t,_ in result}==set('ABC')
    assert calls.count('B')==1 and waiting==[60]


def test_feature_preparation_workflow_uses_one_provider_worker():
    workflow=yaml.load(Path('.github/workflows/refresh_sel_par.yml').read_text(),Loader=yaml.BaseLoader)
    assert workflow['jobs']['prepare-r2']['env']['SEL_PAR_PREPARE_WORKERS']=='1'
