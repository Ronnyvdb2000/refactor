from copy import deepcopy
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from analyses import paper_trial_legacy as legacy
from common.paper_follow_cache import covered_tickers, reuse_stored_prices


def snapshot():
    return dict(decided_at='2026-11-27T20:00:00+00:00',
                sessions=['2026-11-30', '2026-12-01'],
                books={'model': ['DV', 'A'], 'equal_universe': ['A', 'DV'], 'benchmark': ['SPY']})


def prices(s):
    return [dict(ticker=t, day=date.fromisoformat(d), open=100., close=101.,
                 dividend=0., split=0., currency='USD')
            for t in ('DV', 'A', 'SPY') for d in s['sessions']]


def run_refresh(s, rows, fetch, now=None):
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value = rows
    original = legacy.refresh_prices
    engine = SimpleNamespace(TRIAL='frozen-v1', refresh_prices=original, provider=fetch)
    batch = dict(id='original-batch', snapshot=s)
    saved = deepcopy(batch)
    with patch.object(legacy, 'execute_values') as insert:
        with reuse_stored_prices(engine):
            engine.refresh_prices(conn, batch, now or datetime(2026, 12, 2, tzinfo=timezone.utc), fetch)
    assert engine.refresh_prices is original
    assert batch == saved
    return conn, insert


def test_complete_frozen_prices_avoid_all_provider_requests_and_commits():
    s = snapshot()
    fetch = MagicMock(side_effect=AssertionError('No provider call expected'))
    conn, insert = run_refresh(s, prices(s), fetch)
    fetch.assert_not_called()
    insert.assert_not_called()
    conn.commit.assert_not_called()
    conn.cursor.return_value.__enter__.return_value.execute.assert_called_once()


def test_dv_hole_is_still_requested_and_is_not_silently_removed():
    s = snapshot()
    rows = [r for r in prices(s) if (r['ticker'], str(r['day'])) != ('DV', '2026-11-30')]
    fetch = MagicMock(return_value=(None, None))
    conn, insert = run_refresh(s, rows, fetch)
    fetch.assert_called_once_with('DV', '2026-11-27', '2026-12-02')
    insert.assert_not_called()
    conn.commit.assert_not_called()


def test_missing_prices_use_original_conflict_preserving_insert_and_commit():
    s = snapshot()
    rows = [r for r in prices(s) if r['ticker'] != 'DV']
    bars = pd.DataFrame(dict(Open=[100., 101.], Close=[101., 102.],
                             Dividends=[0., 0.], **{'Stock Splits': [0., 0.]}),
                        index=pd.to_datetime(s['sessions']))
    fetch = MagicMock(return_value=(bars, 'USD'))
    conn, insert = run_refresh(s, rows, fetch)
    fetch.assert_called_once()
    conn.commit.assert_called_once()
    assert 'ON CONFLICT(batch_id,ticker,day) DO NOTHING' in insert.call_args.args[1]
    assert {row[1] for row in insert.call_args.args[2]} == {'DV'}
    assert {row[0] for row in insert.call_args.args[2]} == {'original-batch'}


@pytest.mark.parametrize('field,value', [('open', 0), ('close', float('nan')),
                                       ('open', float('inf')), ('dividend', -1),
                                       ('split', None), ('currency', 'EUR')])
def test_invalid_stored_prices_never_satisfy_coverage(field, value):
    s = snapshot()
    rows = prices(s)
    rows[0][field] = value
    assert covered_tickers(s, rows, date(2026, 12, 2)) == {'A', 'SPY'}


def test_current_and_future_sessions_do_not_require_unclosed_prices():
    s = snapshot()
    rows = [r for r in prices(s) if str(r['day']) == '2026-11-30']
    assert covered_tickers(s, rows, date(2026, 12, 1)) == {'DV', 'A', 'SPY'}
    assert covered_tickers(s, [], date(2026, 11, 30)) == {'DV', 'A', 'SPY'}
    assert covered_tickers(s, rows, date(2026, 12, 2)) == set()


def test_provider_failure_escapes_and_original_engine_is_restored():
    original = legacy.refresh_prices
    engine = SimpleNamespace(TRIAL='frozen-v1', refresh_prices=original, provider=MagicMock())
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value = []
    fetch = MagicMock(side_effect=TimeoutError('provider unavailable'))
    with pytest.raises(TimeoutError):
        with reuse_stored_prices(engine):
            engine.refresh_prices(conn, dict(id='original', snapshot=snapshot()),
                                  datetime(2026, 12, 2, tzinfo=timezone.utc), fetch)
    assert engine.refresh_prices is original
    conn.commit.assert_not_called()


def test_other_batch_rows_cannot_hide_missing_quotes():
    s = snapshot()
    conn, insert = run_refresh(s, [], MagicMock(return_value=(None, None)))
    assert conn.cursor.return_value.__enter__.return_value.execute.call_args.args[1] == ('original-batch',)
    insert.assert_not_called()
