#!/usr/bin/env python3
"""Read-only walk-forward: strategy-meta vs parameter IC vs MA50, per horizon.
No DB writes. Each horizon trains only on mature, embargoed outcomes.
"""
from common.project_db import connect as project_connect

from common.temporal_contract import purge_before
import argparse
from common.reports import write_json
import json
from common.horizons import calendar_embargo

import os
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg2

from common.meta_par_comparison import (
    HORIZONS, STRATEGIES, FACTORS, load, ic_weights, parameter_scores, meta_strategy_scores,
)
OUT = Path('results/meta_par_horizons')


def run_horizon(df, horizon, args):
    target = f'fwd_ret_{horizon}d'
    df = df.dropna(subset=[target]).sort_values('datum').copy()
    dates = sorted(df['datum'].unique())
    summary = {'horizon': f'{horizon}d', 'status': 'insufficient_data',
               'observaties': len(df), 'datums': len(dates),
               'embargo_calendar_days': calendar_embargo(horizon, minimum=25),
               'folds': 0, 'results': []}
    if len(dates) < args.min_train_dates + 4:
        summary['reden'] = 'Te weinig datums met ingevulde forward returns'
        return summary, [], []
    cutoff = pd.Timestamp(dates[int(len(dates) * .7)])
    summary['cutoff_70pct'] = cutoff.date().isoformat()
    embargo = calendar_embargo(horizon, minimum=25)
    rows, picks = [], []
    for day in dates:
        day = pd.Timestamp(day)
        if day <= cutoff:
            continue
        train = purge_before(df[df['datum'] < day - pd.Timedelta(days=embargo)], horizon, day)
        test = df[df['datum'] == day]
        if train['datum'].nunique() < args.min_train_dates or len(train) < args.min_train or len(test) < args.min_test:
            continue
        weights = ic_weights(train, target, args.min_ic_dates, args.min_tickers, args.min_factors)
        if not weights:
            continue
        par = parameter_scores(test, weights)
        meta, quality = meta_strategy_scores(train, test, target, args.min_strategy_obs)
        if meta is None:
            continue
        # Equal universe: unique ticker/date, irrespective of strategy duplicates.
        universe = test.sort_values('strategie').drop_duplicates('ticker').set_index('ticker')
        universe['par'] = par
        universe['meta'] = meta
        universe['ma50'] = -universe['pct_from_ma50']
        # Compare on common eligible tickers; avoid unequal coverage bias.
        universe = universe.dropna(subset=['par', 'meta', 'ma50', target])
        if len(universe) < args.min_test:
            continue
        baseline = float(universe[target].mean())
        k = max(1, int(np.ceil(len(universe) * args.top_fraction)))
        for method in ('meta', 'a_par_model', 'ma50'):
            scorecol = {'meta': 'meta', 'a_par_model': 'par', 'ma50': 'ma50'}[method]
            top = universe.nlargest(k, scorecol)
            ret = float(top[target].mean())
            rows.append({'horizon': f'{horizon}d', 'datum': day.date().isoformat(),
                         'methode': method, 'n': len(universe), 'n_top': k,
                         'top_ret': ret, 'baseline_ret': baseline,
                         'excess': ret-baseline, 'n_factors': len(weights),
                         'n_strategies': len(quality)})
            for ticker, r in top.iterrows():
                picks.append({'horizon': f'{horizon}d', 'datum': day.date().isoformat(),
                              'methode': method, 'ticker': ticker,
                              'score': float(r[scorecol]), 'forward_return': float(r[target])})
    if not rows:
        summary['reden'] = 'Geen folds die voldoen aan alle minimale datavereisten'
        return summary, rows, picks
    result = pd.DataFrame(rows)
    summary['status'] = 'ok'
    summary['folds'] = int(result['datum'].nunique())
    for method in ('meta', 'a_par_model', 'ma50'):
        sub = result[result['methode'] == method]
        summary['results'].append({'methode': method, 'folds': len(sub),
            'gem_top20_ret_pct': round(float(sub['top_ret'].mean()), 4),
            'gem_baseline_ret_pct': round(float(sub['baseline_ret'].mean()), 4),
            'gem_excess_pp': round(float(sub['excess'].mean()), 4),
            'win_fold_pct': round(float((sub['excess'] > 0).mean() * 100), 1)})
    return summary, rows, picks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--min-train', type=int, default=200)
    ap.add_argument('--min-train-dates', type=int, default=10)
    ap.add_argument('--min-test', type=int, default=20)
    ap.add_argument('--min-ic-dates', type=int, default=5)
    ap.add_argument('--min-tickers', type=int, default=10)
    ap.add_argument('--min-factors', type=int, default=3)
    ap.add_argument('--min-strategy-obs', type=int, default=50)
    ap.add_argument('--top-fraction', type=float, default=.2)
    args = ap.parse_args()
    if not 0 < args.top_fraction <= 1:
        ap.error('top-fraction moet tussen 0 en 1 liggen')
    url = os.getenv('SUPABASE_DB_URL')
    if not url:
        ap.error('SUPABASE_DB_URL ontbreekt')
    OUT.mkdir(parents=True, exist_ok=True)
    with project_connect(url) as conn:
        conn.set_session(readonly=True)
        df = load(conn)
    print(f'Opgehaald: {len(df)} signalen')
    summaries, rows, picks = [], [], []
    for h in HORIZONS:
        summary, hr, hp = run_horizon(df, h, args) if not df.empty else (
            {'horizon': f'{h}d', 'status': 'insufficient_data', 'reden': 'Geen data'}, [], [])
        summaries.append(summary)
        rows.extend(hr)
        picks.extend(hp)
        print(f"{h}d: {summary['status']} ({summary.get('folds', 0)} folds)")
    report = {'status': 'ok' if any(s['status']=='ok' for s in summaries) else 'insufficient_data',
              'notes': 'Read-only onderzoeksvergelijking; geen productievoorspellingen. '
                       'Meta = historische strategie-excess; parameter = historische factor-IC; '
                       'MA50 = eenvoudige referentie. Embargo >= max(25, ceil(horizon*7/5)+2) kalenderdagen.',
              'horizons': summaries}
    (OUT / 'samenvatting.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    write_json(pd.DataFrame(rows), OUT / 'folds.json')
    write_json(pd.DataFrame(picks), OUT / 'top_selecties.json')
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()

