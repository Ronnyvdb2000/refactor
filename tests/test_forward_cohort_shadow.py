import json
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest
from statsmodels.stats.sandwich_covariance import cov_hac
import statsmodels.api as sm

from analyses import forward_cohort_shadow as shadow


def rows():
    # Unequal cohort sizes: row-weighted mean 9; date-weighted mean 5.
    return pd.DataFrame([dict(strategie='s', ticker=f'A{i}', datum='2026-01-05',
                              **{f'fwd_ret_{h}d': 10. for h in shadow.HORIZONS},
                              **{f'label_end_{h}d': '2026-02-05' for h in shadow.HORIZONS})
                         for i in range(9)] + [dict(strategie='s', ticker='B', datum='2026-01-06',
                              **{f'fwd_ret_{h}d': 0. for h in shadow.HORIZONS},
                              **{f'label_end_{h}d': '2026-02-06' for h in shadow.HORIZONS})])


def test_equal_date_weighting_is_explicit_and_does_not_change_input():
    frame = rows()
    original = frame.copy(deep=True)
    report = shadow.compare(frame, '2026-03-01')
    for result in report['results']:
        assert result['row_mean_pct'] == 9.
        assert result['mean_pct'] == 5.
        assert result['unique_dates'] == 2
        assert result['p_value'] is None
        assert not result['by_marked_experimental']
    assert report['mode'] == 'shadow_only' and not report['validated_for_decisions']
    pd.testing.assert_frame_equal(frame, original)
    json.dumps(report, allow_nan=False)


def test_duplicates_get_one_vote_and_conflicting_duplicates_are_visible():
    frame = rows()
    repeated = pd.concat([frame, frame.iloc[:1]], ignore_index=True)
    result = shadow.compare(repeated, '2026-03-01')['results'][0]
    assert result['raw_rows'] == 11 and result['unique_selections'] == 10
    assert result['mean_pct'] == 5.
    repeated.loc[10, 'fwd_ret_5d'] = -99.
    result = shadow.compare(repeated, '2026-03-01')['results'][0]
    assert result['status'] == 'unavailable' and result['conflicting_keys'] == 1
    assert result['p_value'] is None


def test_missing_outcomes_remain_in_coverage_and_no_zero_return_is_invented():
    frame = rows()
    frame.loc[9, 'fwd_ret_5d'] = np.nan
    result = shadow.compare(frame, '2026-03-01')['results'][0]
    assert result['labeled_selections'] == 9 and result['unknown_selections'] == 1
    assert result['mean_pct'] == 10.
    assert result['unique_dates'] == 1


def cohorts(values, gaps=False):
    days = pd.date_range('2026-01-01', periods=len(values), freq='2D' if gaps else 'D')
    return pd.DataFrame({'return': values, 'end': days+pd.Timedelta(days=5)}, index=days)


def test_calendar_score_hac_matches_standard_hac_on_complete_daily_grid():
    values = np.random.default_rng(42).normal(.2, 1, 120)
    candidate = shadow.calendar_hac(cohorts(values), 5)
    model = sm.OLS(values, np.ones(len(values))).fit()
    expected = cov_hac(model, nlags=5, use_correction=True)[0, 0]
    assert candidate['status'] == 'experimental'
    assert candidate['se']**2 == pytest.approx(expected)
    assert candidate['mean_pct'] == pytest.approx(values.mean())


def test_calendar_gaps_are_not_compressed_or_filled_with_zero_returns():
    values = np.random.default_rng(52).normal(1, 1, 90)
    candidate = shadow.calendar_hac(cohorts(values, gaps=True), 5)
    residuals = values-values.mean()
    grid = np.zeros(2*len(values)-1)
    grid[::2] = residuals
    meat = grid @ grid + sum(2*(1-lag/6)*(grid[lag:] @ grid[:-lag]) for lag in range(1, 6))
    assert candidate['se']**2 == pytest.approx(meat/(len(values)*(len(values)-1)))
    assert candidate['mean_pct'] == pytest.approx(values.mean())


def test_short_and_degenerate_series_have_no_invented_significance():
    short = shadow.calendar_hac(cohorts(np.arange(10.)), 5)
    assert short['status'] == 'unavailable' and short['p_value'] is None
    constant = shadow.calendar_hac(cohorts(np.ones(100)), 5)
    assert constant['reason'] == 'invalid_or_degenerate_hac_variance'
    assert constant['p_value'] is None


def test_unknown_label_end_and_future_labels_block_inference():
    frame = rows()
    frame.loc[0, 'label_end_5d'] = None
    result = shadow.compare(frame, '2026-03-01')['results'][0]
    assert result['reason'] == 'missing_or_invalid_label_dates'
    frame = rows()
    result = shadow.compare(frame, '2026-01-20')['results'][0]
    assert result['future_labels'] == 10 and result['labeled_selections'] == 0
    assert result['p_value'] is None


def test_reviewed_labels_are_unknown_even_if_a_duplicate_has_no_review_flag():
    frame = rows()
    frame['labels_review'] = None
    duplicate = frame.iloc[:1].copy()
    duplicate['labels_review'] = 'split basis uncertain'
    frame = pd.concat([frame, duplicate], ignore_index=True)
    result = shadow.compare(frame, '2026-03-01')['results'][0]
    assert result['review_selections'] == 1
    assert result['unknown_selections'] == 1 and result['labeled_selections'] == 9


def test_prespecified_family_keeps_all_strategy_horizon_pairs(monkeypatch):
    def candidate(*args):
        return dict(status='experimental', reason='', mean_pct=1., se=1., p_value=.03,
                    lag_calendar_days=5, nonoverlapping_blocks=3)
    monkeypatch.setattr(shadow, 'calendar_hac', candidate)
    report = shadow.compare(rows(), '2026-03-01')
    assert len(report['results']) == 3
    assert not any(r['by_marked_experimental'] for r in report['results'])
    assert all(r['by_adjusted_p'] > .05 for r in report['results'])


def test_loader_is_select_only_and_keeps_unlabeled_selections():
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = []
    assert shadow.load_frame(conn).empty
    sql = cursor.execute.call_args.args[0]
    assert 'LEFT JOIN' in sql
    assert 'INSERT INTO' not in sql and 'UPDATE ' not in sql
    assert 'label_end_5d' in sql


def test_cli_sets_connection_readonly_and_only_prints_comparison(monkeypatch, capsys):
    from common import project_db
    conn = MagicMock()
    manager = MagicMock()
    manager.__enter__.return_value = conn
    monkeypatch.setattr(project_db, 'connect', lambda *args, **kwargs: manager)
    monkeypatch.setenv('SUPABASE_DB_URL', 'offline')
    def load(connection):
        connection.set_session.assert_called_once_with(readonly=True)
        return rows()
    monkeypatch.setattr(shadow, 'load_frame', load)
    monkeypatch.setattr('sys.argv', ['shadow', '--as-of', '2026-03-01'])
    shadow.main()
    report = json.loads(capsys.readouterr().out)
    assert report['mode'] == 'shadow_only'
    conn.cursor.assert_not_called()
    conn.commit.assert_not_called()
