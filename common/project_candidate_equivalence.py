"""Frozen candidate inference on real snapshot cohorts; no publication or provider I/O."""
import hashlib
from importlib.metadata import version
import pickle

import numpy as np
import pandas as pd

from common.project_equivalence import frame_fingerprint,observe
from common.model_definitions import ML_HORIZONS


class CandidateObserver:
    """Fit each eligible snapshot candidate once, reuse its frozen weights after restore."""
    def __init__(self):
        self.frozen={}

    def candidates(self,frame,*,horizons=ML_HORIZONS):
        from models import catboostV1 as cat
        from models import xLightgbmV2_gecontroleerd as light
        result={}
        for name,module,fit in [('catboost',cat,cat.fit_model),('lightgbm',light,light.model_fit)]:
            reports={}
            for horizon in horizons:
                print('Snapshot candidate inference: '+name+'/'+horizon,flush=True)
                report=dict(target='excess',production_release=False)
                try:
                    work=module.prepare(frame,horizon,'excess')
                except ValueError as error:
                    reports[horizon]=dict(report,status='INPUT_REJECTED',reason=str(error))
                    continue
                report['prepared_input']=frame_fingerprint(work,require_rows=False)
                try:
                    train,test,start,cutoff=module.split(work,horizon)
                    if test.datum.nunique()<5:raise ValueError('Minder dan vijf testdatums')
                except ValueError as error:
                    reports[horizon]=dict(report,status='WAIT_DATA',reason=str(error))
                    continue
                train_proof=frame_fingerprint(train,ordered=True)
                test_proof=frame_fingerprint(test,ordered=True)
                key=(name,horizon)
                if key not in self.frozen:
                    full=fit(train,module.FEATURES)
                    relative=fit(train,module.RELATIVE)
                    digest=hashlib.sha256(pickle.dumps((full,relative),protocol=5)).hexdigest()
                    self.frozen[key]=(full,relative,digest,train_proof,test_proof)
                full,relative,digest,expected_train,expected_test=self.frozen[key]
                if train_proof!=expected_train or test_proof!=expected_test:
                    raise ValueError('Restored candidate cohort differs from its frozen training/test inputs')
                scores=np.asarray(full.predict_proba(test[module.FEATURES]))[:,1]
                controls=np.asarray(relative.predict_proba(test[module.RELATIVE]))[:,1]
                if not np.isfinite(scores).all() or not np.isfinite(controls).all():
                    raise ValueError('Nonfinite candidate inference')
                scored=test[['ticker','datum','target']].assign(score=scores,relative_score=controls)
                reports[horizon]=dict(report,status='FROZEN_INFERENCE_VERIFIED',
                    train=train_proof,test=test_proof,frozen_model_sha256=digest,
                    test_start=str(start.date()),train_cutoff=str(cutoff.date()),
                    embargo_days=module.embargo_days(horizon),
                    scores=frame_fingerprint(scored,ordered=True))
            result[name]=reports
        statuses=[r['status'] for family in result.values() for r in family.values()]
        return dict(models=result,all_requested_horizons_verified=bool(statuses) and all(
            status=='FROZEN_INFERENCE_VERIFIED' for status in statuses),
            scope='snapshot_frozen_candidate_inference_only',
            candidate_quality_accepted=False,production_release=False)

    def __call__(self,conn):
        # The existing observer enforces a read-only snapshot and rejects live
        # release context before this function may train any isolated estimator.
        proof=observe(conn)
        from models.xLightgbmV2_gecontroleerd import SQL
        from common.sel_par_inputs import sel_par_query
        frame=pd.read_sql_query(sel_par_query(SQL),conn)
        proof['candidate_runtime_versions']={name:version(name) for name in ('numpy','pandas','catboost','lightgbm')}
        proof['candidate_frozen_models']=self.candidates(frame)
        proof['scope']['training']=bool(self.frozen)
        proof['scope']['production_training']=False
        proof['scope']['untested_outputs']=[family+'/'+horizon
            for family,rows in proof['candidate_frozen_models']['models'].items()
            for horizon,row in rows.items() if row['status']!='FROZEN_INFERENCE_VERIFIED']
        return proof
