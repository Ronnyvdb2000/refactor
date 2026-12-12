"""Shared comparison rules: coverage, clipping, ranking and missing scores."""
import numpy as np
import pandas as pd
import pytest
from common import meta_par_comparison as core
from meta_models import vergelijk_meta_par_horizons as normal
from meta_models import vergelijk_meta_par_horizons_diagnose as diagnosis


def history():
    rows=[]
    for day in pd.date_range('2026-01-01',periods=5):
        for rank in range(6):
            for strategy in ('first','second'):
                rows.append(dict(ticker=f'T{rank}',datum=day,strategie=strategy,
                    score=rank if strategy=='first' else 5-rank,
                    target=rank+(2 if strategy=='first' else 0),
                    **{factor:rank for factor in core.FACTORS}))
    return pd.DataFrame(rows)


def test_entrypoints_use_one_shared_input_and_scoring_implementation():
    for name in ('load','ic_weights','parameter_scores','meta_strategy_scores'):
        assert getattr(normal,name) is getattr(diagnosis,name) is getattr(core,name)


def test_ic_keeps_whitelist_clipping_and_minimum_coverage():
    frame=history()
    frame['future_return_leak']=frame.target
    weights=core.ic_weights(frame,'target',5,6,7)
    assert weights==dict.fromkeys(core.FACTORS,.15)
    assert core.ic_weights(frame,'target',6,6,7)=={}
    assert core.ic_weights(frame,'target',5,7,7)=={}
    assert core.ic_weights(frame,'target',5,6,8)=={}
    shuffled=frame.sample(frac=1,random_state=42)
    # Strategy duplicates cannot change the factor universe or coverage.
    assert set(core.ic_weights(shuffled,'target',5,6,7))==set(core.FACTORS)


def test_parameter_scores_preserve_unique_tickers_and_neutral_missing_factor():
    test=history().query('datum == datum.max()').copy()
    test.loc[test.ticker=='T0',core.FACTORS[0]]=np.nan
    scores=core.parameter_scores(test,{core.FACTORS[0]:.15})
    assert len(scores)==6
    assert scores['T0']==0
    assert scores['T5']==pytest.approx(.5)
    assert scores['T1']==pytest.approx(-.3)


def test_meta_requires_two_qualified_strategies_and_shrinks_excess():
    train=history()
    test=train[train.datum==train.datum.max()].copy()
    scores,quality=core.meta_strategy_scores(train,test,'target',30)
    assert quality['first']==pytest.approx(0)
    assert quality['second']==pytest.approx(-2*30/130)
    assert scores.index.tolist()==['T5','T4','T3','T2','T1','T0']
    assert scores['T5']==pytest.approx(1.01)
    scores,quality=core.meta_strategy_scores(train,test,'target',31)
    assert scores is None and quality=={}
    # Unknown current bot scores remain tied neutral ranks, never inferred labels.
    test['score']=np.nan
    scores,_=core.meta_strategy_scores(train,test,'target',30)
    assert (scores==1.005).all()
