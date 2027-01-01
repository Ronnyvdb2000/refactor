"""Score current candidate inputs without promoting historical tests or models."""
import hashlib
import os
import pickle

import numpy as np
import pandas as pd

from common.feature_pipeline import load_feature_context
from common.fundamentals import KNOWN_FUNDAMENTALS_SQL
from common.model_archive import record
from common.model_definitions import ML_FEATURES
from common.model_inputs import InputUnavailable, numeric_features, scoring_inputs, technical_day_sql, unique_snapshots
from common.sel_par_inputs import input_columns, sel_par_query

LOOKBACK_DAYS = 7


def candidate_query(features):
    technical = set(input_columns('generieke_technicals'))
    fundamental = set(input_columns('generieke_fundamentals')) - technical
    if not features or set(features) - (technical | fundamental):
        raise ValueError('Onbekende kandidaatfeatures')
    columns = ', '.join(f'{"f" if name in fundamental else "g"}."{name}"' for name in features)
    fund_join = ''
    if set(features) & fundamental:
        fund_join = f'''LEFT JOIN (
            SELECT DISTINCT ON (ticker, datum) * FROM generieke_fundamentals
            WHERE {KNOWN_FUNDAMENTALS_SQL}
            ORDER BY ticker, datum, bijgewerkt_op DESC
        ) f ON f.ticker=s.ticker AND f.datum::date={technical_day_sql()}'''
    return f'''
        SELECT s.ticker, s.datum, s.koers, g.datum AS technische_datum, {columns}
        FROM public.selecties s
        LEFT JOIN public.generieke_technicals g
          ON g.ticker = s.ticker AND g.datum::date = {technical_day_sql()}
        {fund_join}
        WHERE s.datum::date BETWEEN %s AND %s
        ORDER BY s.ticker, s.datum, (s.koers IS NULL), s.created_at, s.id
    '''


def publish_candidate_picks(estimator, features, *, model, version, horizon, target,
                            train, config=None, native_missing_values=False):
    """Publish real current predictions as candidates; never replace production models.

    Native missing-value models retain their selected feature values, including
    NaNs. They must still pass the complete shared technical snapshot contract.
    """
    dsn, context = os.getenv('SUPABASE_DB_URL'), load_feature_context()
    if not dsn or context is None:
        print(f'[{model}] Geen bevestigde featurevrijgave; geen live selectie.', flush=True)
        return 0
    features = list(features)
    if not features or type(native_missing_values) is not bool:
        raise ValueError('Ongeldig kandidaatfeaturecontract')
    required = list(ML_FEATURES) if native_missing_values else features
    query_features = list(dict.fromkeys([*features, *required]))
    cutoff = pd.Timestamp(context['selection_cutoff'])
    train_end = pd.Timestamp(train.datum.max())
    if pd.isna(train_end) or train_end.date() >= cutoff.date():
        raise ValueError('Trainingsdata overlappen de actuele selectiedatum')
    from common.project_db import connect
    with connect(dsn, connect_timeout=30) as conn:
        raw = pd.read_sql_query(
            sel_par_query(candidate_query(query_features)), conn,
            params=((cutoff - pd.Timedelta(days=LOOKBACK_DAYS)).date(), cutoff.date()))
        try:
            raw = numeric_features(raw, query_features)
            # Equal strategy repeats have no extra weight; conflicting values
            # cannot silently disappear through a ticker/date drop_duplicates.
            raw = unique_snapshots(raw, ['ticker', 'datum'], query_features + ['technische_datum'])
            ready, _ = scoring_inputs(raw, required, date_column='datum', feature_context=context)
            expected = (context.get('readiness') or {}).get('latest_selection_date', context['selection_cutoff'])
            latest = ready[ready.datum == ready.datum.max()].copy()
            if latest.datum.max().date() != pd.Timestamp(expected).date():
                raise InputUnavailable('Geen invoer op de nieuwste vrijgegeven selectiedatum')
        except InputUnavailable as error:
            print(f'::warning::[{model} {horizon}] Geen live selectie: {error}', flush=True)
            return 0
        probabilities = np.asarray(estimator.predict_proba(latest[features]), dtype=float)
        if (probabilities.shape != (len(latest), 2) or not np.isfinite(probabilities).all()
                or (probabilities < 0).any() or (probabilities > 1).any()
                or not np.allclose(probabilities.sum(axis=1), 1., atol=1e-6)):
            raise ValueError('Ongeldige kandidaatvoorspellingen')
        if hasattr(estimator, 'classes_') and list(estimator.classes_) != [0, 1]:
            raise ValueError('Onverwachte kandidaatklassen')
        latest['score'] = probabilities[:, 1]
        record(conn, latest, model=model, version=version, horizon=horizon,
               mode='prospective', target=target,
               model_hash=hashlib.sha256(pickle.dumps(estimator, protocol=5)).hexdigest(),
               train_end=train_end,
               run_key=f"{os.getenv('GITHUB_RUN_ID')}:{os.getenv('GITHUB_RUN_ATTEMPT', '1')}"
                       f':{model}:{version}:{horizon}:{target}:live',
               config={**(config or {}), 'candidate_only': True, 'feature_build': context,
                       'native_missing_features': sorted(set(features)-set(required))})
    print(f'[{model} {horizon}] Live kandidaatselectie bewaard: {len(latest)} aandelen gescoord.', flush=True)
    return len(latest)
