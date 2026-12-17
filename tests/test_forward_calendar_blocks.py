import numpy as np
import pandas as pd
import pytest
from analyses.forward_calendar_blocks import calendar_blocks
from analyses.calibrate_forward_cohorts import calibrate, SCENARIOS


def history():
    dates = pd.bdate_range('2020-01-02', periods=500)
    return pd.DataFrame({'return': np.random.default_rng(42).normal(size=500),
                         'end': dates+pd.Timedelta(days=28)}, index=dates)


def test_crossing_labels_are_excluded_and_counted():
    data = history()
    result = calendar_blocks(data, 20)
    assert result['status'] == 'experimental'
    assert 0 < result['excluded_crossing_labels'] < len(data)
    assert result['observed_blocks'] >= 4
    assert 0 <= result['p_value'] <= 1
    assert not result['validated_for_decisions']
    # Altering boundary-crossing outcomes cannot alter inference.
    epoch = pd.Timestamp('1970-01-01')
    crossing = (data.index-epoch).days//80 != (data['end']-epoch).dt.days//80
    data.loc[crossing, 'return'] = 1e9
    assert calendar_blocks(data, 20) == result


def test_sparse_history_remains_unavailable():
    result = calendar_blocks(history().iloc[:20], 20)
    assert result['p_value'] is None
    assert result['reason'] == 'insufficient_retained_dates_or_calendar_blocks'


def test_invalid_dates_and_nonfinite_values_are_visible():
    data = history()
    data.iloc[0, data.columns.get_loc('end')] = pd.NaT
    assert calendar_blocks(data, 20)['reason'] == 'missing_or_invalid_label_dates'
    data = history()
    data.iloc[0, 0] = np.inf
    assert calendar_blocks(data, 20)['reason'] == 'nonfinite_cohort_returns'
    data = history()
    assert calendar_blocks(pd.concat([data, data.iloc[:1]]), 20)['reason'] == 'invalid_or_duplicate_cohort_dates'


def test_no_probability_for_degenerate_returns_or_unsupported_horizon():
    data = history()
    data['return'] = 1.
    assert calendar_blocks(data, 20)['p_value'] is None
    with pytest.raises(ValueError):
        calendar_blocks(data, 60)


def test_runner_preserves_method_identity_and_unavailable_tests():
    from analyses.forward_calendar_blocks import METHOD
    scenario = next(s for s in SCENARIOS if s['name'] == 'short_history')
    report = calibrate(2, 982451653, [scenario], estimator=calendar_blocks, method=METHOD)
    assert report['method'] == METHOD
    assert report['scenarios'][0]['any_candidate_joint_by_null_rejection'] is None
