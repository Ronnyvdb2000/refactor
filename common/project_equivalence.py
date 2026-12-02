"""Read-only observations of real input queries and frozen model inference.

No training, publication, provider fetches or messages. Returned evidence contains
hashes and counts, never input rows, model parameters or predictions themselves.
"""
from datetime import date,datetime
from decimal import Decimal
import hashlib
import math
import os
from pathlib import Path

import numpy as np
import pandas as pd

from common.backtest_storage import canonical
from common.horizons import SUPPORTED_HORIZONS


def scalar(value):
    if isinstance(value,np.generic):return scalar(value.item())
    if value is None or value is pd.NA or value is pd.NaT:return ['missing']
    if isinstance(value,(pd.Timestamp,datetime,date)):return ['date',value.isoformat()]
    if isinstance(value,Decimal):return ['decimal',str(value)]
    if isinstance(value,float):
        return ['float',value.hex() if math.isfinite(value) else str(value)]
    if isinstance(value,(str,bool,int)):return [type(value).__name__,value]
    if isinstance(value,dict):return ['dict',sorted((key,scalar(item)) for key,item in value.items())]
    if isinstance(value,(list,tuple)):return ['list',[scalar(item) for item in value]]
    raise ValueError('Unsupported model observation value: '+type(value).__name__)


def frame_fingerprint(frame, *, ordered=False, require_rows=True):
    if require_rows and frame.empty:raise ValueError('Empty query/model cohort is not equivalence evidence')
    if frame.columns.duplicated().any():raise ValueError('Duplicate model observation columns')
    leaves = [hashlib.sha256(canonical(dict(values=[scalar(value) for value in row]))).digest()
              for row in frame.itertuples(index=False,name=None)]
    schema = dict(columns=list(frame.columns),dtypes=[str(dtype) for dtype in frame.dtypes])
    digest = hashlib.sha256(canonical(schema))
    for leaf in leaves if ordered else sorted(leaves):digest.update(leaf)
    return dict(rows=len(frame),**schema,sha256=digest.hexdigest(),ordered=ordered)


def _parameter_query(model):
    class Capture:
        description = []
        def cursor(self):return self
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def execute(self,query):self.query = query
        def fetchall(self):return []
    capture = Capture()
    model.get_data(capture)  # Obtain the actual model SQL, without editing its bytes.
    return capture.query


def parameter_scores(conn, frame):
    from meta_models import a_par_model as model
    result = {}
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT ON (horizon) id,horizon,mode FROM public.ml_runs "
                    "WHERE model='a_par' AND mode IN ('prospective','backtest') AND horizon IN (5,10,20,30,60) "
                    "ORDER BY horizon,recorded_at DESC,id")
        runs = cur.fetchall()
        if {row[1] for row in runs} != set(SUPPORTED_HORIZONS):
            raise ValueError('Frozen archived parameter weights missing for 5/10/20/30/60d')
        for identity,horizon,mode in runs:
            cur.execute('SELECT parameter,ic FROM public.ml_params '
                        'WHERE run_id=%s AND selected AND kind=\'signed_ic\' ORDER BY parameter',(identity,))
            weights = pd.DataFrame(cur.fetchall(),columns=['parameter','ic'])
            cur.execute('SELECT max(datum) FROM public.ml_scores WHERE run_id=%s',(identity,))
            day = cur.fetchone()[0]
            if day is None or weights.empty:raise ValueError('Frozen parameter cohort is incomplete')
            scores = model.score_voor_datum(frame,pd.Timestamp(day),weights,len(frame))
            result[str(horizon)] = dict(run_id=str(identity),archive_mode=mode,date=str(day),
                weights=frame_fingerprint(weights),scores=frame_fingerprint(scores,ordered=True))
    return result


def meta_scores(conn):
    from meta_models import a_meta_model_score as model
    from common.model_inputs import scoring_inputs
    row = model.haal_laatste_model(conn)
    if row is None:raise ValueError('Frozen meta-model missing')
    features,_,_,_ = model.model_parameters(row)
    with conn.cursor() as cur:
        cur.execute('SELECT max(datum) FROM public.meta_model_scores WHERE model_versie=%s',
                    (row['versie'],))
        day = cur.fetchone()[0]
    if day is None:raise ValueError('Frozen meta-model has no saved scoring cohort')
    frame,_ = model.haal_selecties(conn,features,str(day))
    frame,coverage = scoring_inputs(frame,features,date_column='datum',
        min_rows=model.MIN_COMPLETE_RIJEN,min_coverage=model.MIN_FEATURE_COVERAGE,
        max_age=model.MAX_INPUT_AGE_DAYS,historical=True,rank_features=True)
    scored = frame[['ticker','datum','strategie']].assign(score=model.predict_scores(frame,row))
    return dict(model_version=row['versie'],date=str(day),coverage=coverage,
                model_sha256=hashlib.sha256(canonical(dict(model=scalar(dict(row))))).hexdigest(),
                inputs=frame_fingerprint(frame),scores=frame_fingerprint(scored))


def xgboost_scores(frame):
    import joblib
    from threadpoolctl import threadpool_limits
    from common.model_definitions import ML_FEATURES,ML_HORIZONS
    result = {}
    features = list(ML_FEATURES)
    work = frame[['ticker','datum',*features]].copy()
    for column in features:work[column] = pd.to_numeric(work[column],errors='coerce')
    work = work.loc[np.isfinite(work[features].to_numpy(dtype=float)).all(axis=1)]
    if work.empty or work.duplicated(['ticker','datum']).any():
        raise ValueError('Frozen XGBoost inference requires nonempty unique complete input')
    for horizon in ML_HORIZONS:
        path = Path(__file__).resolve().parents[1]/'models'/('xgboostV3_'+horizon+'_model.pkl')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        estimator = joblib.load(path)
        if list(estimator.feature_names_in_) != features:
            raise ValueError('Frozen XGBoost feature contract differs')
        estimator.set_params(n_jobs=1)
        with threadpool_limits(limits=1):scores = estimator.predict_proba(work[features])[:,1]
        if not np.isfinite(scores).all():raise ValueError('Nonfinite frozen XGBoost predictions')
        scored = work[['ticker','datum']].assign(score=scores)
        result[horizon] = dict(model_sha256=digest,scores=frame_fingerprint(scored))
    return result


def require_readonly_snapshot(conn):
    # SELECT is supported by the prepared R2 SQL boundary; SHOW is deliberately
    # outside that boundary. Inspect the active transaction, not its default.
    with conn.cursor() as cur:
        cur.execute("SELECT current_setting('transaction_read_only')")
        if cur.fetchone()[0] != 'on':
            raise ValueError('Equivalence observer requires a read-only snapshot')
        cur.execute("SET LOCAL statement_timeout='600s'")


def observe(conn):
    # This evidence deliberately uses the snapshot's saved release flags. It is
    # not a new feature release and must not borrow a live workflow manifest.
    if os.getenv('FEATURE_BUILD_MANIFEST') or os.getenv('FEATURE_BUILD_REQUIRED') == '1':
        raise ValueError('Snapshot equivalence cannot consume a live feature-release context')
    require_readonly_snapshot(conn)
    from meta_models import a_par_model as parameter
    from meta_models import a_meta_model as meta
    from models import xgboostV3 as xgboost
    from models.xLightgbmV2_gecontroleerd import SQL as candidate_sql
    from common.sel_par_inputs import sel_par_query
    from common.model_inputs import canonical_selecties_sql
    from common.features import MODEL_FEATURES
    print('Query proof: loading model inputs',flush=True)
    parameter_frame = parameter.get_data(conn)
    xgboost_frame = xgboost.get_training_data(conn)
    candidate_frame = pd.read_sql_query(sel_par_query(candidate_sql),conn)
    meta_frame = meta.haal_data(conn,list(MODEL_FEATURES))
    ordered_sql = sel_par_query(canonical_selecties_sql()+
        'SELECT ticker,datum,strategie,id,koers FROM s ORDER BY ticker,datum,strategie,id')
    ordered = pd.read_sql_query(ordered_sql,conn)
    queries = dict(parameter=_parameter_query(parameter),xgboost=sel_par_query(xgboost.JOIN_QUERY),
                   candidate=sel_par_query(candidate_sql),canonical_order=ordered_sql)
    # No top-level ORDER BY is promised by the four model readers. Compare
    # their full row multisets; ordered selection and parameter ranks stay strict.
    print('Query proof: checking all parameter horizons, XGBoost and frozen meta inference',flush=True)
    return dict(version=2,query_sha256={key:hashlib.sha256(value.encode()).hexdigest()
                                     for key,value in queries.items()},
        inputs=dict(parameter=frame_fingerprint(parameter_frame),xgboost=frame_fingerprint(xgboost_frame),
                    catboost_lightgbm=frame_fingerprint(candidate_frame),meta=frame_fingerprint(meta_frame),
                    canonical_order=frame_fingerprint(ordered,ordered=True)),
        parameter_frozen_weights=parameter_scores(conn,parameter_frame),
        xgboost_frozen_models=xgboost_scores(xgboost_frame),
        meta_frozen_model=meta_scores(conn),
        scope=dict(training=False,notifications=False,production_release=False,
                   untested_outputs=['catboost_candidate','lightgbm_candidate']))
