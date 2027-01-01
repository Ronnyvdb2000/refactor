"""Real persistent R2 objects, incremental updates and existing bot read routes."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import Mock

from botocore.exceptions import ClientError
import numpy as np
import pandas as pd
import pytest
import yaml

from common import central_history as central
from common import central_quote_reader as reader
from maintenance.central_history import run, update
from test_shared_quotes import Objects

NOW = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)


def history(ticker='AAPL', end='2026-12-24'):
    sessions = central.calendar('XNYS').sessions_in_range('2012-01-03', end)
    close = np.arange(len(sessions), dtype=float) / 10 + 50
    return pd.DataFrame(dict(Date=sessions, Ticker=ticker, Open=close,
        High=close + 1, Low=close - 1, Close=close + .1, Volume=1000000))[central.COLUMNS]


def loader_for(frame):
    return Mock(side_effect=lambda names, **kw: frame.loc[
        (frame.Date >= pd.Timestamp(kw['start'])) & (frame.Date < pd.Timestamp(kw['end']))].copy())


def populate(store, ticker='AAPL', now=NOW, frame=None):
    source = history(ticker) if frame is None else frame
    return update(store, ticker, now, loader_for(source))


def test_first_fetch_then_only_overlap_and_new_sessions_and_holiday_reuse():
    objects = Objects(); store = central.History(objects, 'bucket')
    first = populate(store)
    assert first['mode'] == 'full' and first['rows'] > 3500
    before, _, _ = store.read('AAPL')
    forbidden = Mock(side_effect=AssertionError('Holiday must reuse history'))
    assert update(store, 'AAPL', NOW + timedelta(days=1), forbidden)['mode'] == 'reused'
    forbidden.assert_not_called()
    extended = history(end='2026-12-28')
    fetch = loader_for(extended)
    result = update(store, 'AAPL', NOW + timedelta(days=3), fetch)
    assert result['mode'] == 'incremental' and fetch.call_count == 1
    assert fetch.call_args.kwargs['start'] == '2026-12-17'
    after, _, _ = store.read('AAPL')
    pd.testing.assert_frame_equal(before[before.Date < '2026-12-17'].reset_index(drop=True),
        after[after.Date < '2026-12-17'].reset_index(drop=True), check_exact=True)
    assert after.Date.max() == pd.Timestamp('2026-12-28')
    assert len([k for k in objects.data if '/tickers/' in k]) == 1


def test_adjustment_change_reloads_whole_ticker_without_mixing_price_bases():
    store = central.History(Objects(), 'bucket'); populate(store)
    corrected = history(end='2026-12-28')
    corrected[central.COLUMNS[2:6]] *= .5
    fetch = loader_for(corrected)
    result = update(store, 'AAPL', NOW + timedelta(days=3), fetch)
    assert result['mode'] == 'full' and fetch.call_count == 2
    assert fetch.call_args.kwargs['start'] == '2011-12-25'
    actual, _, _ = store.read('AAPL')
    pd.testing.assert_frame_equal(actual, corrected, check_exact=True)


def test_failed_refresh_leaves_original_atomic_object_intact():
    objects = Objects(); store = central.History(objects, 'bucket'); populate(store)
    original = objects.data[central.key_for('AAPL')]
    objects.fail_key = central.key_for('AAPL')
    with pytest.raises(RuntimeError, match='upload'):
        update(store, 'AAPL', NOW + timedelta(days=3), loader_for(history(end='2026-12-28')))
    assert objects.data[central.key_for('AAPL')] == original


def test_corruption_and_conditional_writes_fail_without_overwrite():
    objects = Objects(); store = central.History(objects, 'bucket'); populate(store)
    frame, meta, etag = store.read('AAPL')
    store.write('AAPL', frame, meta, etag, NOW)
    with pytest.raises(ClientError):
        store.write('AAPL', frame, meta, etag, NOW)
    objects.data[central.key_for('AAPL')] += b'corrupt'
    with pytest.raises(ValueError, match='integrity'):
        store.read('AAPL')
    with pytest.raises(ValueError, match='integrity'):
        run(store, ['AAPL'], now=NOW + timedelta(days=1), loader=Mock(), pause=0)


def test_resume_fairly_and_stop_immediately_on_rate_limit():
    from common.yahoo import YahooRateLimited
    store = central.History(Objects(), 'bucket')
    def source(names, **kwargs):
        if names == ['BBB']:
            raise YahooRateLimited('synthetic')
        return loader_for(history(names[0]))(names, **kwargs)
    result = run(store, ['AAA', 'BBB', 'CCC'], now=NOW, loader=source, pause=0, batch_size=1)
    assert result['attempted'] == 2 and result['stopped'] == 'provider_rate_limit'
    assert store.read('AAA')[1] and store.read('CCC')[1] is None
    calls = Mock(side_effect=AssertionError('Cooldown must stop all requests'))
    assert run(store, ['AAA', 'BBB', 'CCC'], now=NOW + timedelta(hours=1), loader=calls)['stopped'] == 'provider_cooldown'
    result = run(store, ['AAA', 'BBB', 'CCC'], now=NOW + timedelta(hours=7),
        loader=lambda names, **kw: loader_for(history(names[0]))(names, **kw), pause=0, batch_size=1)
    assert [x['ticker'] for x in result['results']] == ['CCC']
    assert result['never_attempted'] == 0


def test_budget_exhaustion_happens_before_ticker_upload(monkeypatch):
    store = central.History(Objects(), 'bucket')
    cfg = central.configuration(); cfg['max_storage_bytes'] = central.MAX_CATALOG + 10
    monkeypatch.setattr(central, 'configuration', lambda: cfg)
    with pytest.raises(ValueError, match='budget exhausted'):
        populate(store)
    assert store.client.data == {}


def test_real_io_and_native_readers_reuse_central_names_outside_old_128(tmp_path, monkeypatch):
    from common import io as quote_io, daily_quotes
    store = central.History(Objects(), 'bucket'); populate(store, 'OTHER')
    report = reader.materialize(tmp_path, store=store, now=NOW, years=2, tickers=['OTHER'])
    assert report['reused_tickers'] == 1
    monkeypatch.setenv('CENTRAL_QUOTES_PATH', str(tmp_path))
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None): return NOW
    monkeypatch.setattr(reader, 'datetime', Clock)
    fallback = Mock(side_effect=AssertionError('Central ticker must not call Yahoo'))
    monkeypatch.setattr(quote_io, '_download_yahoo_history', fallback)
    actual = quote_io.download_history(['OTHER'])
    consumed, native = daily_quotes.prepared_daily(['OTHER'], 'bot_01beurssign', start='2026-06-26')
    assert consumed == ['OTHER'] and len(actual) > len(native) > 0
    assert actual.Date.min() >= pd.Timestamp('2024-12-25')
    fallback.assert_not_called()
    # The 2y export cannot silently substitute for older/backtest or raw FX requests.
    fallback.side_effect = None; fallback.return_value = pd.DataFrame()
    quote_io.download_history(['OTHER'], period='5y')
    quote_io.download_history(['OTHER'], auto_adjust=False)
    assert fallback.call_count == 2


def test_gaps_and_unknown_calendars_never_pass_as_complete(tmp_path, monkeypatch):
    store = central.History(Objects(), 'bucket')
    bad = history().drop(index=range(3600, 3602)).reset_index(drop=True)
    populate(store, frame=bad)
    reader.materialize(tmp_path, store=store, now=NOW, tickers=['AAPL'])
    monkeypatch.setenv('CENTRAL_QUOTES_PATH', str(tmp_path))
    consumed, frame = reader.prepared(['AAPL'], now=NOW)
    assert consumed == ['AAPL'] and frame.empty
    assert central.exchange_for('THING.UNKNOWN') is None
    assert central.coverage('THING.UNKNOWN', history('THING.UNKNOWN'), NOW.date())['calendar'] is None


def test_materialization_staleness_and_integrity_are_not_silent_fallbacks(tmp_path, monkeypatch):
    store = central.History(Objects(), 'bucket'); populate(store)
    reader.materialize(tmp_path, store=store, now=NOW, tickers=['AAPL'])
    monkeypatch.setenv('CENTRAL_QUOTES_PATH', str(tmp_path))
    consumed, frame = reader.prepared(['AAPL'], now=NOW + timedelta(days=1))
    assert consumed == [] and frame.empty  # verlopen rijen worden nooit verbruikt
    with pytest.raises(ValueError, match='future'):
        reader.prepared(['AAPL'], now=NOW - timedelta(seconds=1))
    target = next(tmp_path.glob('*.bin')); target.write_bytes(target.read_bytes() + b'corrupt')
    with pytest.raises(ValueError, match='integrity'):
        reader.prepared(['AAPL'], now=NOW)


def test_universe_uses_active_source_lists_and_ignores_archives_and_status_rows(tmp_path, monkeypatch):
    data = tmp_path / 'data'; data.mkdir()
    (data / 'tickers_041x.txt').write_text('AAPL,OTHER\n')
    (data / 'tickers_048a.txt').write_text('OTHER,NEW,FILE CREATION TIME\n')
    (data / 'tickers_041m.txt').write_text('NOT A TICKER | OPNAME:DATE\n')
    (data / 'tickers_041d.txt').write_text('OLD:2020-01-01\n')
    (data / 'tickers_01.txt').write_text('MAIL\n')
    from common import active_tickers
    monkeypatch.setattr(active_tickers, 'filter_active_tickers', lambda names, **kw: [t for t in names if t != 'NEW'])
    assert central.universe(root=tmp_path) == ['AAPL', 'MAIL', 'OTHER']


def test_workflow_serializes_with_existing_yahoo_jobs_and_runs_offline_checks():
    workflow = yaml.load(Path('.github/workflows/central_history.yml').read_text(), Loader=yaml.BaseLoader)
    job = workflow['jobs']['update']
    assert workflow['permissions'] == {'contents': 'read'}
    assert job['concurrency']['group'] == 'refactor-yahoo-daily'
    assert workflow['on']['schedule'] == [{'cron': '15 * * * *'}]
    assert 'test_central_history.py' in Path('.github/workflows/shared_quote_tests.yml').read_text()


def test_same_date_ranges_are_batched_once_and_every_ticker_is_persisted():
    store = central.History(Objects(), 'bucket')
    data = pd.concat([history(t) for t in ['AAA', 'BBB', 'CCC']], ignore_index=True)
    fetch = loader_for(data)
    result = run(store, ['AAA', 'BBB', 'CCC'], now=NOW, loader=fetch, pause=0)
    assert fetch.call_count == result['provider_functions'] == 1
    assert fetch.call_args.args[0] == ['AAA', 'BBB', 'CCC']
    assert result['stored'] == 3
    for ticker in ['AAA', 'BBB', 'CCC']:
        frame, _, _ = store.read(ticker)
        assert set(frame.Ticker) == {ticker}


def test_only_failed_ticker_is_declared_unavailable_without_dropping_good_batch_data(tmp_path, monkeypatch):
    store = central.History(Objects(), 'bucket')
    fetch = loader_for(history('GOOD'))
    result = run(store, ['BAD', 'GOOD'], now=NOW, loader=fetch, pause=0)
    assert result['stored'] == 1
    reader.materialize(tmp_path, store=store, now=NOW, tickers=['BAD', 'GOOD'])
    monkeypatch.setenv('CENTRAL_QUOTES_PATH', str(tmp_path))
    consumed, frame = reader.prepared(['BAD', 'GOOD'], now=NOW)
    assert set(consumed) == {'BAD', 'GOOD'} and set(frame.Ticker) == {'GOOD'}


def test_missing_overlap_and_deleted_sessions_cannot_silently_splice(tmp_path):
    store = central.History(Objects(), 'bucket'); populate(store)
    original, _, _ = store.read('AAPL')
    from maintenance.central_history import ProviderDataUnavailable
    only_new = history(end='2026-12-28').iloc[-1:].copy()
    with pytest.raises(ProviderDataUnavailable, match='No overlap'):
        update(store, 'AAPL', NOW + timedelta(days=3), loader_for(only_new))
    dropped = history(end='2026-12-28')
    dropped = dropped[dropped.Date != pd.Timestamp('2026-12-22')]
    with pytest.raises(ProviderDataUnavailable, match='remove an existing session'):
        update(store, 'AAPL', NOW + timedelta(days=3), loader_for(dropped))
    actual, _, _ = store.read('AAPL')
    pd.testing.assert_frame_equal(actual, original, check_exact=True)


def test_unknown_source_calendar_is_retained_without_claiming_reuse(tmp_path):
    store = central.History(Objects(), 'bucket')
    populate(store, 'THING.UNKNOWN')
    assert store.read('THING.UNKNOWN')[1]['coverage']['calendar'] is None
    result = reader.materialize(tmp_path, store=store, now=NOW, tickers=['THING.UNKNOWN'])
    assert result['reused_tickers'] == 0


def test_failed_later_upload_keeps_progress_report_and_preceding_ticker(tmp_path):
    objects = Objects(); store = central.History(objects, 'bucket')
    objects.fail_key = central.key_for('BBB')
    source = pd.concat([history('AAA'), history('BBB')], ignore_index=True)
    report = tmp_path / 'progress.json'
    with pytest.raises(RuntimeError, match='upload'):
        run(store, ['AAA', 'BBB'], now=NOW, loader=loader_for(source), pause=0, report_path=report)
    assert json.loads(report.read_text())['results'][0]['ticker'] == 'AAA'
    assert store.read('AAA')[1] and store.read('BBB')[1] is None


def test_depths_follow_longest_bot_requirement_and_extension_backfills(tmp_path, monkeypatch):
    data = tmp_path / 'data'; data.mkdir()
    (data / 'tickers_041x.txt').write_text('SEASON,SHARED\n')
    (data / 'tickers_041a.txt').write_text('BROAD,SHARED\n')
    (data / 'tickers_01.txt').write_text('MAIL,SHARED\n')
    from common import active_tickers
    monkeypatch.setattr(active_tickers, 'filter_active_tickers', lambda names, **kw: names)
    assert central.universe_requirements(root=tmp_path) == dict(BROAD=2, MAIL=5, SEASON=15, SHARED=15)
    store = central.History(Objects(), 'bucket')
    source = history('BROAD'); fetch = loader_for(source)
    update(store, 'BROAD', NOW, fetch, years=2)
    assert fetch.call_args.kwargs['start'] == '2024-12-25'
    fetch.reset_mock()
    assert update(store, 'BROAD', NOW, fetch, years=15)['mode'] == 'full'
    assert fetch.call_args.kwargs['start'] == '2011-12-25'
    assert len(store.read('BROAD')[0]) == len(source)


@pytest.mark.parametrize('period', ['3y', '5y', '15y'])
def test_long_history_exports_preserve_the_requested_view(tmp_path, monkeypatch, period):
    store = central.History(Objects(), 'bucket'); populate(store)
    reader.materialize(tmp_path, store=store, now=NOW, years=15, tickers=['AAPL'])
    monkeypatch.setenv('CENTRAL_QUOTES_PATH', str(tmp_path))
    names, actual = reader.prepared(['AAPL'], period=period, now=NOW)
    assert names == ['AAPL'] and len(actual) > 500
    lower = pd.Timestamp('2026-12-25') - pd.DateOffset(years=int(period[:-1]))
    original, _, _ = store.read('AAPL')
    pd.testing.assert_frame_equal(actual, original[original.Date >= lower].reset_index(drop=True), check_exact=True)


def test_long_history_workflows_materialize_before_scan_without_passing_keys_to_mail_scan():
    specs = [('run_00kr.yml', 'bot-00kr-r2', 'bot_00kr', 5),
             ('run_01repititief.yml', 'seizoensbot-r2', 'bot_01repititief', 15),
             ('run_00supervar.yml', 'bot-00super-eu-r2', 'bot_00supervar-eu', 2),
             ('run_00mail.yml', 'run_trading_bot', 'bot_00mail', 5),
             ('run_00ultmail.yml', 'run_trading_bot', 'bot_00ultmail', 5)]
    for file, job, consumer, years in specs:
        steps = yaml.load((Path('.github/workflows') / file).read_text(), Loader=yaml.BaseLoader)['jobs'][job]['steps']
        index = next(i for i, step in enumerate(steps) if 'maintenance.central_history --fetch' in step.get('run', ''))
        assert '--consumer ' + consumer in steps[index]['run']
        assert 'R2_SECRET_ACCESS_KEY' in steps[index]['env']
        assert reader.consumer_years(consumer) == years
        assert any('requirements-shared-quotes.txt' in s.get('run', '') for s in steps[:index])
        if 'mail' in consumer:
            scan = next(s for s in steps if 'python -m strats.' in s.get('run', ''))
            assert not any(key.startswith('R2_') for key in scan['env'])


def test_old_gap_is_repaired_with_bounded_request_without_reloading_entire_history():
    store = central.History(Objects(), 'bucket')
    complete = history()
    gapped = complete[complete.Date != pd.Timestamp('2020-06-15')].reset_index(drop=True)
    populate(store, frame=gapped)
    fetch = loader_for(complete)
    result = update(store, 'AAPL', NOW + timedelta(days=1), fetch)
    assert result['mode'] == 'incremental' and result['missing_sessions'] == 0
    assert fetch.call_count == 1
    assert fetch.call_args.kwargs['start'] == '2020-06-08'
    assert fetch.call_args.kwargs['end'] == '2020-07-17'
    actual, _, _ = store.read('AAPL')
    pd.testing.assert_frame_equal(actual, complete, check_exact=True)


def test_invalid_source_rows_are_explicitly_quarantined_without_losing_valid_tickers(tmp_path):
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data/tickers_054a.txt').write_text('AAPL, 캐피탈.HE, KCR.HE')
    (tmp_path / 'data/tickers_048x.txt').write_text('AAPL, MSFT')
    with pytest.raises(ValueError, match='Invalid ticker'):
        central.universe_requirements(root=tmp_path)
    rejected = []
    assert central.universe_requirements(root=tmp_path, rejected=rejected) == {
        'AAPL': 15, 'KCR.HE': 2, 'MSFT': 15}
    assert rejected == [dict(source='tickers_054a.txt', ticker='캐피탈.HE',
                             reason='invalid_ticker_syntax')]
