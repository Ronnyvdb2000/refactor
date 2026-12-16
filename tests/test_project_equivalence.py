from decimal import Decimal
import numpy as np
import pandas as pd
import pytest

from common.project_equivalence import frame_fingerprint,xgboost_scores,parameter_scores,observe
from common.model_definitions import ML_FEATURES


def test_observation_keeps_duplicate_counts_numeric_precision_and_column_order():
    data = pd.DataFrame(dict(ticker=['A','B'],value=[0.12345678901234568,0.5],
                              precise=[Decimal('0.123456789012345678901'),Decimal('1')]))
    expected = frame_fingerprint(data)
    assert frame_fingerprint(data.iloc[::-1]) == expected
    assert frame_fingerprint(data,ordered=True) != frame_fingerprint(data.iloc[::-1],ordered=True)
    changed = data.copy();changed.loc[0,'value'] = np.nextafter(changed.loc[0,'value'],1)
    assert frame_fingerprint(changed)['sha256'] != expected['sha256']
    changed = data.copy();changed.loc[0,'precise'] += Decimal('0.000000000000000000001')
    assert frame_fingerprint(changed)['sha256'] != expected['sha256']
    assert frame_fingerprint(data.iloc[[0,0]])['sha256'] != expected['sha256']
    assert frame_fingerprint(data[list(reversed(data.columns))])['sha256'] != expected['sha256']


def test_empty_cohorts_and_duplicate_columns_cannot_prove_equivalence():
    with pytest.raises(ValueError,match='Empty'):
        frame_fingerprint(pd.DataFrame())
    with pytest.raises(ValueError,match='Duplicate'):
        frame_fingerprint(pd.DataFrame([[1,2]],columns=['same','same']))


def test_actual_frozen_xgboost_inference_is_keyed_and_never_trains(monkeypatch):
    from xgboost import XGBClassifier
    monkeypatch.setattr(XGBClassifier,'fit',lambda *a,**k:pytest.fail('No training allowed'))
    rows = pd.DataFrame([dict(ticker=ticker,datum='2026-11-25',**{f:1.0+i for f in ML_FEATURES})
                         for i,ticker in enumerate(('A','B','C'))])
    proof = xgboost_scores(rows)
    assert set(proof) == {'10d','30d','60d'}
    assert all(value['scores']['rows'] == 3 for value in proof.values())
    assert xgboost_scores(rows.iloc[::-1]) == proof
    with pytest.raises(ValueError,match='unique complete'):
        xgboost_scores(rows.iloc[[0,0]])
    with pytest.raises(ValueError,match='unique complete'):
        xgboost_scores(rows.assign(atr14=float('nan')))


def test_observer_rejects_live_release_context_before_any_database_access(monkeypatch):
    monkeypatch.setenv('FEATURE_BUILD_REQUIRED','1')
    with pytest.raises(ValueError,match='live feature'):
        observe(None)


def test_parameter_probe_uses_saved_weights_without_refitting_them(monkeypatch):
    from meta_models import a_par_model
    monkeypatch.setattr(a_par_model,'ic_met_fallback',lambda *a,**k:pytest.fail('No weight fitting allowed'))
    class Cursor:
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def execute(self,query,args=None):self.query = query
        def fetchall(self):
            if 'DISTINCT ON' in self.query:return [('run'+str(h),h,'backtest') for h in (5,10,20,30,60)]
            return [('factor',0.05)]
        def fetchone(self):return (pd.Timestamp('2026-11-25').date(),)
    class Connection:
        def cursor(self):return Cursor()
    frame = pd.DataFrame(dict(ticker=['A','B'],datum=[pd.Timestamp('2026-11-25')]*2,factor=[1.0,2.0]))
    proof = parameter_scores(Connection(),frame)
    assert set(proof) == {'5','10','20','30','60'}
    assert all(value['archive_mode']=='backtest' and value['scores']['rows']==2 for value in proof.values())


def test_shared_meta_inference_uses_frozen_scaling_and_coefficients():
    from meta_models.a_meta_model_score import predict_scores
    from common.model_inputs import InputUnavailable
    from common.features import MODEL_FEATURES
    row=dict(features=list(MODEL_FEATURES),coefs=list(range(1,8)),scaler_mean=[0]*7,scaler_std=[2]*7)
    frame=pd.DataFrame([[1,2,3,4,5,6,7],[2,4,6,8,10,12,14]],columns=MODEL_FEATURES)
    assert np.array_equal(predict_scores(frame,row),[70.0,140.0])
    with pytest.raises(InputUnavailable,match='ongeldig'):
        predict_scores(frame,{**row,'scaler_std':[0]*7})
    with pytest.raises(InputUnavailable,match='featurevolgorde'):
        predict_scores(frame,{**row,'features':list(reversed(MODEL_FEATURES))})


@pytest.mark.parametrize('readonly', ['on', 'off'])
def test_readonly_observer_check_works_through_the_real_r2_sql_guard(readonly):
    from common.project_equivalence import require_readonly_snapshot
    from common.project_sql_guard import validate
    calls = []
    class GuardedCursor:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, query):
            validate(query)
            calls.append(query)
        def fetchone(self): return (readonly,)
    class Connection:
        def cursor(self): return GuardedCursor()
    # Reproduce the failed live probe before validating its replacement.
    with pytest.raises(ValueError, match='unsupported'):
        validate('SHOW transaction_read_only')
    if readonly == 'on':
        require_readonly_snapshot(Connection())
        assert len(calls) == 2
    else:
        with pytest.raises(ValueError, match='read-only snapshot'):
            require_readonly_snapshot(Connection())
        assert len(calls) == 1
