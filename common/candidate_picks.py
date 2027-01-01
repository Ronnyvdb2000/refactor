"""Live selectie van een kandidaatmodel, voor het modelrapport.

Scoort de nieuwste vrijgegeven selectiedag met het zopas getrainde model en
bewaart die als 'prospective'. De kwaliteit van een kandidaat is niet bewezen:
het rapport toont dit als kandidaat, niet als bevestigd koopadvies.
"""
import hashlib
import os
import pickle

import pandas as pd

from common.feature_pipeline import load_feature_context
from common.model_archive import record
from common.model_inputs import InputUnavailable, scoring_inputs, technical_day_sql
from common.sel_par_inputs import sel_par_query

LOOKBACK_DAYS = 7


def candidate_query(features):
    columns = ', '.join(f'g.{name}' for name in features)
    return f"""
        SELECT s.ticker, s.datum, s.koers, g.datum AS technische_datum, {columns}
        FROM public.selecties s
        LEFT JOIN public.generieke_technicals g
          ON g.ticker = s.ticker AND g.datum::date = {technical_day_sql()}
        WHERE s.datum::date BETWEEN %s AND %s
        ORDER BY s.ticker, s.datum, (s.koers IS NULL), s.created_at, s.id
    """


def publish_candidate_picks(estimator, features, *, model, version, horizon, target,
                            train, config=None):
    """Geeft het aantal gescoorde aandelen terug; 0 als er geen geldige invoer is."""
    dsn, context = os.getenv('SUPABASE_DB_URL'), load_feature_context()
    if not dsn or context is None:
        print(f'[{model}] Geen bevestigde featurevrijgave; geen live selectie.', flush=True)
        return 0
    from common.project_db import connect
    cutoff = pd.Timestamp(context['selection_cutoff'])
    minimum = (context.get('readiness') or {}).get('minimum_coverage', .8)
    with connect(dsn, connect_timeout=30) as conn:
        raw = pd.read_sql_query(
            sel_par_query(candidate_query(features)), conn,
            params=((cutoff - pd.Timedelta(days=LOOKBACK_DAYS)).date(), cutoff.date()))
        # Eén rij per aandeel per dag, ook als meerdere strategieën het kozen.
        raw = raw.drop_duplicates(['ticker', 'datum'])
        try:
            ready, _ = scoring_inputs(raw, features, date_column='datum', min_coverage=minimum)
        except InputUnavailable as error:
            print(f'::warning::[{model} {horizon}] Geen live selectie: {error}', flush=True)
            return 0
        latest = ready[ready.datum == ready.datum.max()].copy()
        latest['score'] = estimator.predict_proba(latest[list(features)])[:, 1]
        record(conn, latest, model=model, version=version, horizon=horizon,
               mode='prospective', target=target,
               model_hash=hashlib.sha256(pickle.dumps(estimator, protocol=5)).hexdigest(),
               train_end=train.datum.max(),
               run_key=f"{os.getenv('GITHUB_RUN_ID')}:{os.getenv('GITHUB_RUN_ATTEMPT', '1')}"
                       f':{model}:{version}:{horizon}:{target}:live',
               config={**(config or {}), 'candidate_only': True, 'feature_build': context})
    print(f'[{model} {horizon}] Live kandidaatselectie bewaard: {len(latest)} aandelen gescoord.', flush=True)
    return len(latest)
