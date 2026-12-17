import json

import numpy as np
import pytest

from analyses import calibrate_forward_cohorts as calibration


def small_scenarios():
    return [dict(s, days=60) for s in calibration.SCENARIOS[:2]]


def test_future_sum_uses_only_following_sessions_and_correct_horizon():
    increments = np.arange(30.).reshape(15, 2)
    actual = calibration.future_sums(increments, 5, 8)
    expected = np.array([increments[start+1:start+6].sum(axis=0) for start in range(8)])
    np.testing.assert_array_equal(actual, expected)


def test_named_seed_streams_are_reproducible_and_order_independent():
    scenarios = small_scenarios()
    one = calibration.calibrate(2, 1729, scenarios)
    two = calibration.calibrate(2, 1729, scenarios[::-1])
    assert {s['name']: s for s in one['scenarios']} == {s['name']: s for s in two['scenarios']}
    assert one['mode'] == 'simulation_only' and not one['validated_for_decisions']
    json.dumps(one, allow_nan=False)


def test_unavailable_tests_are_not_reported_as_successful_null_acceptances():
    scenario = next(s for s in calibration.SCENARIOS if s['name'] == 'short_history')
    result = calibration.calibrate(2, 12, [scenario])['scenarios'][0]
    assert result['calibration_status'] == 'incomplete_test_availability'
    assert result['any_unavailable']['rate'] == 1.
    assert all(t['candidate_uncorrected']['rate'] is None for t in result['tests'])
    assert all(t['candidate_availability']['rate'] == 0 for t in result['tests'])
    assert result['candidate_realized_mean_fdp'] is None
    assert result['any_candidate_joint_by_null_rejection'] is None


def test_alternative_truth_is_attached_to_strategy_not_observed_p_value():
    scenario = next(s for s in calibration.SCENARIOS if s['name'] == 'mixed_alternative')
    outcomes = calibration.simulate(np.random.default_rng(42), dict(scenario, days=60))
    assert len(outcomes) == 6
    assert all(o['is_null'] == (o['strategy'] == 0) for o in outcomes)


def test_loss_selection_stress_is_not_certified_as_a_null_size_test():
    scenario = next(s for s in calibration.SCENARIOS if s['kind'] == 'selection_stress')
    result = calibration.calibrate(1, 42, [dict(scenario, days=60)])['scenarios'][0]
    assert result['calibration_status'] == 'selection_stress_not_a_null_size_test'
    assert all(t['average_observed_dates'] < 60 for t in result['tests'])
    assert all(t['is_null'] is None for t in result['tests'])
    assert result['candidate_realized_mean_fdp'] is None
    assert result['any_candidate_joint_by_null_rejection'] is None


def test_monte_carlo_intervals_and_empty_denominator_are_explicit():
    result = calibration.rate_summary(5, 100)
    assert result['rate'] == .05
    assert result['wilson_95'][0] < .05 < result['wilson_95'][1]
    assert calibration.rate_summary(0, 0)['rate'] is None
    with pytest.raises(ValueError):
        calibration.calibrate(0)
