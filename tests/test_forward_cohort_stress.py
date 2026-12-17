"""Exercise the stress runner without a database or production integration."""
import json
import subprocess
import sys

import numpy as np
import pytest
from analyses.calibrate_forward_cohorts import simulate, SCENARIOS


def test_unknown_shock_model_cannot_silently_run_gaussian():
    with pytest.raises(ValueError, match='Unsupported shock'):
        simulate(np.random.default_rng(42), dict(SCENARIOS[1], shocks='typo'))


def test_stress_cli_runs_all_scenarios_with_explicit_uncertainty():
    run = subprocess.run([sys.executable, '-m', 'analyses.calibrate_forward_cohorts',
                          '--estimator', 'calendar-blocks', '--suite', 'stress',
                          '--replicates', '1', '--seed', '32452843'],
                         check=True, capture_output=True, text=True, timeout=30)
    report = json.loads(run.stdout)
    assert report['mode'] == 'simulation_only'
    assert report['validated_for_decisions'] is False
    assert len(report['scenarios']) == 5
    assert len({s['name'] for s in report['scenarios']}) == 5
    for scenario in report['scenarios']:
        assert len(scenario['tests']) == 6
        for test in scenario['tests']:
            assert test['is_null'] is True
            assert test['candidate_availability']['trials'] == 1
            assert test['average_excluded_crossing_labels'] > 0
            # With one replication the error-rate uncertainty must remain wide.
            if test['candidate_uncorrected']['trials']:
                lo, hi = test['candidate_uncorrected']['wilson_95']
                assert hi-lo > .7
