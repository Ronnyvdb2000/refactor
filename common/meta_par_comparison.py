"""Shared read-only inputs and scoring for meta/parameter horizon comparisons.

Callers retain their own walk-forward orchestration and diagnostic reports.
"""
from common.horizons import SUPPORTED_HORIZONS
from common.sel_par_inputs import sel_par_query
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

HORIZONS = SUPPORTED_HORIZONS
STRATEGIES = ['bot_00xxxV2', 'bot_00vcp', 'bot_00mr', 'bot_00dm', 'bot_00ms']
FACTORS = ['atr14_pct', 'rsi14', 'ibs', 'pct_from_ma50', 'pct_from_ma200',
           'vol_ratio_20d', 'pct_from_high52w']
# Absolute price/MA levels excluded to avoid ticker fingerprints.


def load(conn):
    targets = ', '.join(f'fwd_ret_{h}d' for h in HORIZONS) + ', ' + ', '.join(f'label_end_{h}d' for h in HORIZONS) + ', labels_review'
    gcols = ', '.join(FACTORS)
    query = f'''
    WITH s AS (
      SELECT DISTINCT ON (ticker, datum, strategie)
        ticker, datum, strategie, score FROM selecties
      WHERE strategie = ANY(%s)
      ORDER BY ticker, datum, strategie
    ), f AS (
      SELECT DISTINCT ON (ticker, datum, strategie)
        ticker, datum, strategie, {targets}
      FROM forward_returns ORDER BY ticker, datum, strategie
    ), g AS (
      SELECT DISTINCT ON (ticker, datum)
        ticker, datum, {gcols} FROM generieke_technicals
      ORDER BY ticker, datum
    )
    SELECT s.ticker, s.datum, s.strategie, s.score,
           {', '.join('f.'+f'fwd_ret_{h}d' for h in HORIZONS)},
           {', '.join('f.'+f'label_end_{h}d' for h in HORIZONS)}, f.labels_review,
           {', '.join('g.'+c for c in FACTORS)}
    FROM s JOIN f ON s.ticker=f.ticker AND s.datum=f.datum AND s.strategie=f.strategie
    LEFT JOIN g ON s.ticker=g.ticker AND s.datum=g.datum
    '''
    with conn.cursor() as cur:
        cur.execute(sel_par_query(query), (STRATEGIES,))
        cols = [d[0] for d in cur.description]
        records = cur.fetchall()
    df = pd.DataFrame.from_records(records, columns=cols)
    if df.empty:
        return df
    df['datum'] = pd.to_datetime(df['datum'], utc=True).dt.tz_localize(None).dt.normalize()
    for c in ['score'] + FACTORS + [f'fwd_ret_{h}d' for h in HORIZONS]:
        df[c] = pd.to_numeric(df[c], errors='coerce')
    return df


def ic_weights(train, target, min_dates, min_tickers, min_factors):
    # Strict whitelist: never pass labels, targets or engineered future columns as factors.
    unique = train.drop_duplicates(['ticker', 'datum'])
    daily = {f: [] for f in FACTORS}
    for _, day in unique.groupby('datum'):
        if len(day) < min_tickers:
            continue
        for factor in FACTORS:
            z = day[[factor, target]].dropna()
            if len(z) < min_tickers or z[factor].nunique() < 3 or z[target].nunique() < 3:
                continue
            ic = spearmanr(z[factor], z[target]).statistic
            if np.isfinite(ic):
                daily[factor].append(float(ic))
    weights = {}
    for f, vals in daily.items():
        if len(vals) >= min_dates:
            ic = float(np.clip(np.mean(vals), -.15, .15))
            if abs(ic) >= .02:
                weights[f] = ic
    return weights if len(weights) >= min_factors else {}


def parameter_scores(test, weights):
    unique = test.drop_duplicates(['ticker', 'datum']).set_index('ticker')
    result = pd.Series(0.0, index=unique.index)
    denom = sum(abs(v) for v in weights.values())
    for factor, weight in weights.items():
        result += weight * (unique[factor].rank(pct=True).fillna(.5) - .5)
    return result / denom


def meta_strategy_scores(train, test, target, min_strategy_obs):
    """Rank strategies by historically achieved excess return, with shrinkage.

    Strategy quality uses only embargoed realized returns; stock within a strategy
    is ranked by that strategy's own selection score (if available).
    """
    daily_market = train.drop_duplicates(['ticker', 'datum']).groupby('datum')[target].mean()
    hist = train[['datum', 'strategie', target]].copy()
    hist['market'] = hist['datum'].map(daily_market)
    hist['excess'] = hist[target] - hist['market']
    perf = hist.groupby('strategie')['excess'].agg(['mean', 'count'])
    perf = perf[perf['count'] >= min_strategy_obs]
    if len(perf) < 2:
        return None, {}
    # Empirical shrinkage toward 0; prevent tiny strategy samples dominating.
    quality = (perf['mean'] * perf['count'] / (perf['count'] + 100)).to_dict()
    scored = test.copy()
    scored['strategy_quality'] = scored['strategie'].map(quality)
    scored['within_rank'] = scored.groupby('strategie')['score'].rank(pct=True).fillna(.5)
    # Strategy priority dominates, bot score breaks ties within strategy.
    # Rank strategy quality to avoid mixing return units with arbitrary bot scores.
    qrank = pd.Series(quality).rank(pct=True).to_dict()
    scored['meta_score'] = scored['strategie'].map(qrank) + .01 * scored['within_rank']
    scored = scored.dropna(subset=['meta_score'])
    if scored.empty:
        return None, quality
    return scored.sort_values('meta_score', ascending=False).drop_duplicates('ticker').set_index('ticker')['meta_score'], quality


