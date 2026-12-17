"""Read-only experimental comparison; never used for scoring or publication.

Each ticker has one vote within a strategy/date; each observed date then has
one vote. The HAC prototype uses actual calendar distances between cohorts.
Missing dates contribute zero estimating-score, NOT a zero investment return.
Bandwidth is the largest observed label span (at least the horizon in days).
Its p-values are approximate. Initial simulation shows inflated rejection rates;
this prototype is not approved for decisions.
The prespecified family is every observed strategy x {5,10,20}; BY is applied
jointly, retaining unavailable tests conservatively as p=1 inside correction.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import math
import os

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.multitest import multipletests

HORIZONS = (5, 10, 20)
METHOD = 'calendar_score_hac_v1_experimental'


def finite(value):
    value = float(value)
    return value if math.isfinite(value) else None


def calendar_hac(cohorts, horizon, min_dates=30):
    """Intercept estimate with Bartlett covariance on calendar-date scores."""
    result = dict(status='unavailable', reason='', mean_pct=None, se=None, p_value=None,
                  lag_calendar_days=None, nonoverlapping_blocks=0)
    if cohorts.empty:
        return dict(result, reason='no_observed_cohorts')
    cohorts = cohorts.sort_index()
    values = cohorts['return'].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        return dict(result, reason='nonfinite_cohort_returns')
    result['mean_pct'] = float(values.mean())
    if cohorts['end'].isna().any() or (cohorts['end'] <= cohorts.index).any():
        return dict(result, reason='missing_or_invalid_label_dates')
    lag = max(horizon, int(max((cohorts['end']-cohorts.index).dt.days)))
    result['lag_calendar_days'] = lag
    # Count actual disjoint holding intervals as a separate adequacy gate.
    end = None
    for day, target in cohorts['end'].items():
        if end is None or day > end:
            result['nonoverlapping_blocks'] += 1
            end = target
    if len(values) < min_dates or result['nonoverlapping_blocks'] < 3:
        return dict(result, reason='insufficient_dates_or_nonoverlapping_blocks')
    residuals = values-values.mean()
    # Pair only observed scores; gaps retain their actual calendar distance.
    # This equals the Bartlett sandwich numerator on a daily score grid, without
    # allocating an unbounded grid or filling missing return observations.
    day_numbers = (cohorts.index-cohorts.index[0]).days.to_numpy()
    numerator = float(residuals @ residuals)
    for i in range(len(values)):
        last = np.searchsorted(day_numbers, day_numbers[i]+lag, side='right')
        distances = day_numbers[i+1:last]-day_numbers[i]
        numerator += float(2*residuals[i]*np.dot(1-distances/(lag+1), residuals[i+1:last]))
    variance = numerator/(len(values)*(len(values)-1))
    if not math.isfinite(variance) or variance <= 0:
        return dict(result, reason='invalid_or_degenerate_hac_variance')
    se = math.sqrt(variance)
    probability = float(2*stats.t.sf(abs(result['mean_pct']/se), df=len(values)-1))
    if not math.isfinite(probability):
        return dict(result, reason='nonfinite_hac_probability')
    return dict(result, status='experimental', se=se, p_value=probability)


def compare(frame, as_of, min_dates=30, alpha=.05):
    if min_dates < 3 or not 0 < alpha < 1:
        raise ValueError('min_dates >= 3 en 0 < alpha < 1 vereist')
    required = {'strategie', 'ticker', 'datum'} | {
        f'{prefix}{h}d' for h in HORIZONS for prefix in ('fwd_ret_', 'label_end_')}
    if not required <= set(frame):
        raise ValueError('Vergelijkingsinvoer mist identiteit, rendementen of labeldatums')
    df = frame.copy()
    df['datum'] = pd.to_datetime(df['datum'], errors='coerce').dt.normalize()
    if df[['strategie', 'ticker', 'datum']].isna().any().any():
        raise ValueError('Ongeldige selectie-identiteit; geen stille verwijdering')
    as_of = pd.Timestamp(as_of).normalize()
    df = df.loc[df['datum'] <= as_of]
    results = []
    for strategy, group in df.groupby('strategie', sort=True):
        for horizon in HORIZONS:
            ret, end = f'fwd_ret_{horizon}d', f'label_end_{horizon}d'
            g = group[['ticker', 'datum', ret, end]].copy()
            g[ret] = pd.to_numeric(g[ret], errors='coerce').replace([np.inf, -np.inf], np.nan)
            g[end] = pd.to_datetime(g[end], errors='coerce').dt.normalize()
            future = g[end] > as_of
            g.loc[future, ret] = np.nan
            keys = ['ticker', 'datum']
            review_keys = set()
            if 'labels_review' in group:
                review = group['labels_review'].fillna('').astype(str).str.strip().ne('')
                review_keys = set(map(tuple, g.loc[review, keys].to_numpy()))
                # One review flag protects the whole repeated selection key.
                g.loc[[tuple(key) in review_keys for key in g[keys].to_numpy()], ret] = np.nan
            conflicts = g.groupby(keys)[[ret, end]].nunique(dropna=True).gt(1).any(axis=1)
            info = dict(strategy=str(strategy), horizon=horizon, raw_rows=len(g),
                        unique_selections=len(conflicts), conflicting_keys=int(conflicts.sum()),
                        selection_dates_total=int(g['datum'].nunique()),
                        labeled_selections=None, unknown_selections=None, future_labels=int(future.sum()),
                        review_selections=len(review_keys),
                        unique_dates=0, row_mean_pct=None, naive_p_value=None,
                        status='unavailable', reason='conflicting_duplicate_labels',
                        mean_pct=None, se=None, p_value=None, by_adjusted_p=None,
                        by_marked_experimental=False, lag_calendar_days=None, nonoverlapping_blocks=0)
            # Do not silently select a preferred result among conflicting copies.
            if conflicts.any():
                results.append(info)
                continue
            # first() coalesces identical repeated keys; missing copies do not
            # create an additional vote or overwrite an observed label.
            unique = g.groupby(keys, as_index=False).first()
            known = unique.loc[unique[ret].notna()]
            info.update(labeled_selections=len(known), unknown_selections=len(unique)-len(known))
            raw = g[ret].dropna()  # Legacy row weighting, for explicit comparison.
            if len(raw):
                info['row_mean_pct'] = finite(raw.mean())
                if len(raw) >= 3 and raw.std() > 0:
                    info['naive_p_value'] = finite(stats.ttest_1samp(raw, 0).pvalue)
            cohorts = known.groupby('datum').agg(**{'return': (ret, 'mean'), 'end': (end, 'max')})
            # One ticker with an unknown endpoint invalidates covariance inference
            # for the strategy/horizon; max() must not conceal that missing date.
            if known[end].isna().any() or (known[end] <= known['datum']).any():
                cohorts['end'] = pd.NaT
            info['unique_dates'] = len(cohorts)
            info.update(calendar_hac(cohorts, horizon, min_dates))
            results.append(info)
    if results:
        probabilities = [r['p_value'] if r['p_value'] is not None else 1. for r in results]
        reject, adjusted, _, _ = multipletests(probabilities, alpha=alpha, method='fdr_by')
        for row, marked, probability in zip(results, reject, adjusted):
            if row['p_value'] is not None:
                row['by_adjusted_p'] = float(probability)
                row['by_marked_experimental'] = bool(marked)
    return dict(mode='shadow_only', method=METHOD, validated_for_decisions=False,
                as_of=as_of.date().isoformat(), min_dates=min_dates, min_nonoverlapping_blocks=3,
                alpha=alpha, multiplicity='BY jointly over every strategy x {5,10,20}',
                weighting='one ticker per strategy/date; equal weight per observed cohort date',
                limitations=['Initial simulation shows inflated rejection rates; not approved for decisions.',
                             'Calendar-score HAC bandwidth is data-dependent and finite-sample inference approximate.',
                             'Unknown outcomes include unavailable and not-yet-mature labels; absence alone cannot distinguish them.',
                             'Unknown outcomes remain missing; survivorship/selection bias is unresolved.',
                             'Raw returns versus zero; no benchmark-relative edge or tradable portfolio proof.'],
                results=results)


def load_frame(conn):
    from common.sel_par_inputs import sel_par_query
    from psycopg2.extras import RealDictCursor
    columns = ', '.join(f'f.fwd_ret_{h}d, f.label_end_{h}d' for h in HORIZONS)
    columns += ', f.labels_review'
    query = f'''SELECT s.strategie, s.ticker, s.datum, {columns}
        FROM selecties s LEFT JOIN forward_returns f
        ON s.ticker=f.ticker AND s.datum=f.datum AND s.strategie=f.strategie'''
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sel_par_query(query))
        rows = cur.fetchall()
    return pd.DataFrame(rows, columns=['strategie', 'ticker', 'datum', 'labels_review'] +
                        [f'{prefix}{h}d' for h in HORIZONS for prefix in ('fwd_ret_', 'label_end_')])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', default=(datetime.now(timezone.utc).date()-timedelta(days=1)).isoformat())
    parser.add_argument('--min-dates', type=int, default=30)
    args = parser.parse_args()
    from common.project_db import connect
    with connect(os.environ['SUPABASE_DB_URL'], connect_timeout=30) as conn:
        conn.set_session(readonly=True)
        report = compare(load_frame(conn), args.as_of, args.min_dates)
    print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == '__main__':
    main()
