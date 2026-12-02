import numpy as np
import pandas as pd
import pytest
from common.project_candidate_equivalence import CandidateObserver
from common.model_definitions import ML_FEATURES


def data():
    rng=np.random.default_rng(42)
    days=pd.bdate_range('2024-01-01',periods=160)
    n=len(days)*12
    frame=pd.DataFrame({name:rng.normal(size=n) for name in ML_FEATURES})
    frame['ticker']=np.tile([f'T{i:02}' for i in range(12)],len(days))
    frame['datum']=np.repeat(days,12)
    for horizon in ('10d','30d','60d'):
        frame['label_end_'+horizon]=frame['datum']+pd.offsets.BDay(int(horizon[:-1]))
        frame['fwd_ret_'+horizon]=frame.rsi14*5+rng.normal(size=n)
    return frame


def test_real_candidates_are_fitted_once_and_frozen_across_restored_input(monkeypatch,tmp_path):
    pytest.importorskip('catboost');pytest.importorskip('lightgbm')
    from models import catboostV1 as cat,xLightgbmV2_gecontroleerd as light
    monkeypatch.chdir(tmp_path)
    observer=CandidateObserver();frame=data()
    first=observer.candidates(frame,horizons=('10d',))
    assert first['all_requested_horizons_verified'] is True
    assert first['candidate_quality_accepted'] is False
    assert len(observer.frozen)==2  # One full/relative model pair per family.
    def no_fit(*a,**kw):pytest.fail('Restored inference must reuse the exact frozen weights')
    monkeypatch.setattr(cat,'fit_model',no_fit);monkeypatch.setattr(light,'model_fit',no_fit)
    assert observer.candidates(frame.iloc[::-1],horizons=('10d',))==first
    changed=frame.copy();changed.loc[0,'rsi14']+=.123
    with pytest.raises(ValueError,match='cohort differs'):observer.candidates(changed,horizons=('10d',))
    assert not list(tmp_path.iterdir())


def test_insufficient_real_history_never_becomes_a_verified_candidate(monkeypatch):
    from models import catboostV1 as cat,xLightgbmV2_gecontroleerd as light
    def no_fit(*a,**kw):pytest.fail('Insufficient history must not train a model')
    monkeypatch.setattr(cat,'fit_model',no_fit);monkeypatch.setattr(light,'model_fit',no_fit)
    observer=CandidateObserver()
    report=observer.candidates(data().iloc[:60],horizons=('10d',))
    assert report['all_requested_horizons_verified'] is False
    assert all(family['10d']['status']=='WAIT_DATA' for family in report['models'].values())
    assert not observer.frozen


def test_candidate_observer_rejects_live_manifest_before_network_or_training(monkeypatch):
    monkeypatch.setenv('FEATURE_BUILD_REQUIRED','1')
    observer=CandidateObserver()
    with pytest.raises(ValueError,match='live feature'):observer(None)
    assert not observer.frozen


def test_empty_60d_training_window_is_wait_data_instead_of_timezone_type_error(monkeypatch):
    from models import catboostV1 as cat,xLightgbmV2_gecontroleerd as light
    def no_fit(*args, **kwargs):
        pytest.fail('A training window emptied by the embargo must never fit')
    monkeypatch.setattr(cat,'fit_model',no_fit)
    monkeypatch.setattr(light,'model_fit',no_fit)
    # Enough observed dates to reach split(), but the unchanged 86-day embargo
    # places the training cutoff before the first observation.
    frame=data().iloc[:70*12]
    result=CandidateObserver().candidates(frame,horizons=('60d',))
    assert all(family['60d']['status']=='WAIT_DATA' for family in result['models'].values())
    assert result['all_requested_horizons_verified'] is False
