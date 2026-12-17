"""Seeded offline calibration, not evidence for a production strategy.

Synthetic returns are sums of daily increments, not compounded stock prices.
Baseline shocks are Gaussian; the stress suite specifies alternatives explicitly.
Two disjoint ticker groups share a market shock. Strategy/horizon tests
are dependent; joint BY is evaluated as a six-test family in every replication.
Missing-date selection stress uses future outcomes deliberately and is NOT a
null-size experiment. No database, network, files or notifications are used.
"""
import argparse
import json
import sys

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.multitest import multipletests

from analyses.forward_cohort_shadow import calendar_hac, HORIZONS, METHOD

SCENARIOS = (
    dict(name='independent_cohorts', kind='global_null', overlap=False, phi=0., keep=1., days=240),
    dict(name='overlapping_market', kind='global_null', overlap=True, phi=0., keep=1., days=240),
    dict(name='persistent_market', kind='global_null', overlap=True, phi=.6, keep=1., days=240),
    dict(name='missing_dates_random', kind='global_null', overlap=True, phi=0., keep=.7, days=240),
    dict(name='short_history', kind='global_null', overlap=True, phi=0., keep=1., days=20),
    dict(name='mixed_alternative', kind='mixed_alternative', overlap=True, phi=0., keep=1., days=240),
    dict(name='loss_dependent_missing', kind='selection_stress', overlap=True, phi=0., keep=1., days=240),
)

# Fixed stress suite; estimator settings do not change between scenarios.
STRESS_SCENARIOS = (
    dict(name='student_t3_shocks', kind='global_null', overlap=True, phi=0., keep=1., days=240, shocks='student_t3'),
    dict(name='long_market_memory', kind='global_null', overlap=True, phi=.98, keep=1., days=240),
    dict(name='volatility_regime_shift', kind='global_null', overlap=True, phi=.6, keep=1., days=240, volatility_shift=True),
    dict(name='random_drift_regimes', kind='global_null', overlap=True, phi=0., keep=1., days=240, drift_regimes=True),
    dict(name='long_history_market_memory', kind='global_null', overlap=True, phi=.98, keep=1., days=1260),
)


def rate_summary(successes, trials):
    if not trials:
        return dict(count=successes, trials=0, rate=None, wilson_95=None)
    interval = stats.binomtest(successes, trials).proportion_ci(method='wilson')
    return dict(count=successes, trials=trials, rate=successes/trials,
                wilson_95=[float(interval.low), float(interval.high)])


def future_sums(increments, horizon, n):
    prefix = np.vstack([np.zeros((1, increments.shape[1])), np.cumsum(increments, axis=0)])
    return prefix[horizon+1:horizon+1+n]-prefix[1:1+n]


def simulate(rng, scenario, estimator=calendar_hac):
    if scenario.get('shocks', 'gaussian') not in ('gaussian', 'student_t3'):
        raise ValueError('Unsupported shock distribution')
    stocks = 20
    n = scenario['days']
    length = n+max(HORIZONS)+1
    heavy = scenario.get('shocks') == 'student_t3'
    noise = rng.standard_t(3, size=length)/np.sqrt(3) if heavy else rng.normal(size=length)
    market = np.empty(length)
    previous = rng.normal()
    phi = scenario['phi']
    for i, innovation in enumerate(noise):
        previous = phi*previous+np.sqrt(1-phi**2)*innovation
        market[i] = previous
    idiosyncratic = (rng.standard_t(3, size=(length, stocks))/np.sqrt(3) if heavy
                     else rng.normal(size=(length, stocks)))
    increments = market[:, None]+idiosyncratic
    if scenario.get('volatility_shift'):
        # Both regimes have zero conditional mean; variance changes sharply.
        scale = np.where(np.arange(length) < n//2, .3, 3.)
        increments *= scale[:, None]
    if scenario.get('drift_regimes'):
        # Random zero-mean latent drift, constant for 60 sessions. The ensemble
        # null is zero, but individual histories can have prolonged local drift.
        drift = np.repeat(rng.normal(scale=.5, size=(length+59)//60), 60)[:length]
        increments += drift[:, None]
    dates = pd.bdate_range('2020-01-02', periods=length)
    keep = rng.random(n) < scenario['keep']
    # A deliberately informative disappearance mechanism, reported separately.
    if scenario['kind'] == 'selection_stress':
        long_returns = future_sums(increments, 20, n)
        keep &= long_returns.mean(axis=1) >= 0
    outputs = []
    for horizon in HORIZONS:
        if scenario['overlap']:
            returns = future_sums(increments, horizon, n)
        else:
            returns = np.sqrt(horizon)*(rng.normal(size=(n, 1))+rng.normal(size=(n, stocks)))
        for strategy in range(2):
            values = returns[:, strategy*10:(strategy+1)*10].copy()
            is_null = not (scenario['kind'] == 'mixed_alternative' and strategy == 1)
            if not is_null:
                values += .15*horizon
            if scenario['kind'] == 'selection_stress':
                is_null = None  # The observed-sample null is changed by future-dependent selection.
            selected = values[keep]
            cohorts = pd.DataFrame({'return': selected.mean(axis=1),
                                    'end': dates[horizon:horizon+n][keep]}, index=dates[:n][keep])
            naive_p = (float(stats.ttest_1samp(selected.ravel(), 0).pvalue)
                       if selected.size >= 3 else None)
            candidate = estimator(cohorts, horizon)
            outputs.append(dict(strategy=strategy, horizon=horizon, is_null=is_null,
                                observed_dates=len(cohorts), naive_p=naive_p, candidate=candidate))
    return outputs


def calibrate(replicates=500, seed=1729, scenarios=SCENARIOS, progress=False,
              estimator=calendar_hac, method=METHOD):
    if replicates < 1:
        raise ValueError('replicates must be positive')
    report = dict(method=method, mode='simulation_only', validated_for_decisions=False,
                  seed=seed, replicates=replicates, nominal_alpha=.05,
                  horizons=list(HORIZONS), strategies=2, stocks_per_strategy=10,
                  family='joint BY over 2 strategies x 3 horizons; unavailable p=1 for correction only',
                  model='Additive future-increment sums; scenario fields define shocks, persistence and regimes; units are synthetic percentage points',
                  scenarios=[], limitations=[
                      'Monte Carlo intervals quantify simulation noise, not validity on real market data.',
                      'Finite scenario coverage does not establish robustness to other tails, dependence or structural changes.',
                      'An unavailable test is not a correct null acceptance.',
                      'Selection-stress rejection rates are not conditional null-size estimates.',
                      'No production or strategy profitability validation.'])
    # Fixed independent streams per named scenario; changing scenario order does
    # not alter an existing scenario's draws or invite favorable seed selection.
    import hashlib
    for scenario in scenarios:
        key = int.from_bytes(hashlib.sha256(scenario['name'].encode()).digest()[:8], 'big')
        rng = np.random.default_rng(np.random.SeedSequence([seed, key]))
        counters = {(s, h): dict(valid=0, naive_valid=0, candidate_reject=0, naive_reject=0,
                                  by_reject=0, unavailable={}, dates=0,
                                  retained_dates=0, crossing_labels=0, blocks=0)
                    for s in range(2) for h in HORIZONS}
        any_false, any_naive_false, any_naive_by_false = 0, 0, 0
        fdp_sum, naive_fdp_sum = 0., 0.
        any_unavailable = 0
        for _ in range(replicates):
            outcomes = simulate(rng, scenario, estimator)
            p_values = [o['candidate']['p_value'] if o['candidate']['p_value'] is not None else 1.
                        for o in outcomes]
            rejected = multipletests(p_values, alpha=.05, method='fdr_by')[0]
            naive_rejected = multipletests([o['naive_p'] if o['naive_p'] is not None else 1.
                                           for o in outcomes], alpha=.05, method='fdr_by')[0]
            false = sum(bool(mark) and o['is_null'] is True for mark, o in zip(rejected, outcomes))
            naive_false = sum(bool(mark) and o['is_null'] is True for mark, o in zip(naive_rejected, outcomes))
            any_false += bool(false)
            any_naive_by_false += bool(naive_false)
            any_naive_false += any(o['is_null'] is True and o['naive_p'] is not None and o['naive_p'] < .05
                                   for o in outcomes)
            fdp_sum += false/max(1, int(sum(rejected)))
            naive_fdp_sum += naive_false/max(1, int(sum(naive_rejected)))
            any_unavailable += any(o['candidate']['p_value'] is None for o in outcomes)
            for o, marked in zip(outcomes, rejected):
                counter = counters[o['strategy'], o['horizon']]
                counter['dates'] += o['observed_dates']
                counter['retained_dates'] += o['candidate'].get('retained_dates', o['observed_dates'])
                counter['crossing_labels'] += o['candidate'].get('excluded_crossing_labels', 0)
                counter['blocks'] += o['candidate'].get('observed_blocks', 0)
                if o['naive_p'] is not None:
                    counter['naive_valid'] += 1
                    counter['naive_reject'] += o['naive_p'] < .05
                if o['candidate']['p_value'] is None:
                    reason = o['candidate']['reason']
                    counter['unavailable'][reason] = counter['unavailable'].get(reason, 0)+1
                else:
                    counter['valid'] += 1
                    counter['candidate_reject'] += o['candidate']['p_value'] < .05
                    counter['by_reject'] += bool(marked)
        rows = []
        for (strategy, horizon), counter in counters.items():
            rows.append(dict(strategy=strategy, horizon=horizon,
                             is_null=(None if scenario['kind'] == 'selection_stress' else
                                      not (scenario['kind'] == 'mixed_alternative' and strategy == 1)),
                             average_observed_dates=counter['dates']/replicates,
                             average_retained_dates=counter['retained_dates']/replicates,
                             average_excluded_crossing_labels=counter['crossing_labels']/replicates,
                             average_calendar_blocks=counter['blocks']/replicates,
                             candidate_availability=rate_summary(counter['valid'], replicates),
                             unavailable_reasons=counter['unavailable'],
                             naive_uncorrected=rate_summary(counter['naive_reject'], counter['naive_valid']),
                             candidate_uncorrected=rate_summary(counter['candidate_reject'], counter['valid']),
                             candidate_joint_by=rate_summary(counter['by_reject'], counter['valid'])))
        stress = scenario['kind'] == 'selection_stress'
        candidate_assessable = not stress and any_unavailable < replicates
        report['scenarios'].append(dict(**scenario, tests=rows,
            calibration_status=('selection_stress_not_a_null_size_test' if scenario['kind'] == 'selection_stress'
                                else 'incomplete_test_availability' if any_unavailable else 'reported_not_certified'),
            any_unavailable=rate_summary(any_unavailable, replicates),
            any_naive_uncorrected_null_rejection=(None if stress else rate_summary(any_naive_false, replicates)),
            any_naive_joint_by_null_rejection=(None if stress else rate_summary(any_naive_by_false, replicates)),
            any_candidate_joint_by_null_rejection=(rate_summary(any_false, replicates) if candidate_assessable else None),
            candidate_realized_mean_fdp=(fdp_sum/replicates if candidate_assessable else None),
            naive_realized_mean_fdp=(None if stress else naive_fdp_sum/replicates)))
        if progress:
            print('Calibration completed: '+scenario['name'], file=sys.stderr, flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replicates', type=int, default=500)
    parser.add_argument('--seed', type=int, default=1729)
    parser.add_argument('--estimator', choices=('hac', 'calendar-blocks'), default='hac')
    parser.add_argument('--suite', choices=('baseline', 'stress'), default='baseline')
    args = parser.parse_args()
    kwargs = {}
    if args.estimator == 'calendar-blocks':
        from analyses.forward_calendar_blocks import calendar_blocks, METHOD as block_method
        kwargs = dict(estimator=calendar_blocks, method=block_method)
    scenarios = STRESS_SCENARIOS if args.suite == 'stress' else SCENARIOS
    print(json.dumps(calibrate(args.replicates, args.seed, scenarios, progress=True, **kwargs), allow_nan=False, indent=2))


if __name__ == '__main__':
    main()
