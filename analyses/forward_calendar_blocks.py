"""Experimental fixed calendar-block means; no production integration.

Calendar blocks use a fixed epoch and a prespecified width per horizon. Labels
crossing a block boundary are excluded from inference and counted explicitly.
This changes the estimand to equal-weight observed block means. Sparse blocks,
informative missingness and dependence across adjacent blocks remain limitations.
Initial stress calibration fails under long dependence and random drift regimes;
this estimator is not approved for decision making.
"""
import numpy as np
import pandas as pd
from scipy import stats

METHOD = 'fixed_calendar_block_means_v1_experimental'


def calendar_blocks(cohorts, horizon, min_dates=30):
    if min_dates < 3:
        raise ValueError('min_dates must be at least 3')
    if horizon not in (5, 10, 20):
        raise ValueError('Only prespecified horizons 5/10/20 are supported')
    width = max(28, 4*horizon)
    result = dict(status='unavailable', reason='', mean_pct=None, se=None, p_value=None,
                  block_calendar_days=width, observed_blocks=0, retained_dates=0,
                  excluded_crossing_labels=0,
                  calibration_status='stress_tests_failed',
                  validated_for_decisions=False)
    if cohorts.empty:
        return dict(result, reason='no_observed_cohorts')
    cohorts = cohorts.sort_index()
    if (not isinstance(cohorts.index, pd.DatetimeIndex) or cohorts.index.has_duplicates
            or cohorts.index.hasnans):
        return dict(result, reason='invalid_or_duplicate_cohort_dates')
    values = cohorts['return'].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        return dict(result, reason='nonfinite_cohort_returns')
    ends = pd.to_datetime(cohorts['end'])
    if ends.isna().any() or (ends <= cohorts.index).any():
        return dict(result, reason='missing_or_invalid_label_dates')
    epoch = pd.Timestamp('1970-01-01')
    block_ids = ((cohorts.index-epoch).days//width).to_numpy()
    end_ids = ((ends-epoch).dt.days//width).to_numpy()
    keep = block_ids == end_ids
    result['excluded_crossing_labels'] = int((~keep).sum())
    result['retained_dates'] = int(keep.sum())
    means = pd.Series(values[keep]).groupby(block_ids[keep]).mean().to_numpy()
    result['observed_blocks'] = len(means)
    if len(values[keep]) < min_dates or len(means) < 4:
        return dict(result, reason='insufficient_retained_dates_or_calendar_blocks')
    result['mean_pct'] = float(means.mean())
    se = float(means.std(ddof=1)/np.sqrt(len(means)))
    if not np.isfinite(se) or se <= 0:
        return dict(result, reason='invalid_or_degenerate_block_variance')
    p = float(2*stats.t.sf(abs(result['mean_pct']/se), df=len(means)-1))
    if not np.isfinite(p):
        return dict(result, reason='nonfinite_block_probability')
    return dict(result, status='experimental', se=se, p_value=p)
