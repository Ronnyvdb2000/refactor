"""Current candidate scoring must preserve provenance, missingness and HOLD status."""
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from common import candidate_picks as picks
from common import model_inputs
from test_model_release_coverage import context, DAY


class BinaryModel:
    classes_ = np.array([0, 1])

    def predict_proba(self, frame):
        self.seen = frame.copy()
        return np.tile([.25, .75], (len(frame), 1))


@pytest.fixture
def scoring(monkeypatch):
    monkeypatch.setenv('SUPABASE_DB_URL', 'offline')
    for key in ('FEATURE_EXPECTED_RUN_ID', 'FEATURE_EXPECTED_RUN_ATTEMPT', 'FEATURE_EXPECTED_SHA'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(picks, 'load_feature_context', context)
    monkeypatch.setattr(model_inputs, 'market_closed', lambda *args: False)
    conn = MagicMock(); conn.__enter__.return_value = conn
    monkeypatch.setattr('common.project_db.connect', lambda *args, **kwargs: conn)
    archive = MagicMock(); monkeypatch.setattr(picks, 'record', archive)
    raw = pd.DataFrame(dict(ticker=[f'T{i}' for i in range(10)], datum=[DAY]*10,
        technische_datum=[model_inputs.technical_day(DAY)]*10, koers=[12.]*10,
        rsi14=[50.]*7+[None]*3, trailing_pe=[None]*10))
    from common.model_definitions import ML_FEATURES
    for name in ML_FEATURES:
        if name not in raw: raw[name] = 1.
    monkeypatch.setattr(pd, 'read_sql_query', lambda *args, **kwargs: raw.copy())
    return raw, archive


def publish(model=None, **kwargs):
    return picks.publish_candidate_picks(model or BinaryModel(), kwargs.pop('features', ['rsi14']),
        model='candidate', version='v1', horizon='10d', target='excess',
        train=kwargs.pop('train', pd.DataFrame({'datum':[pd.Timestamp(DAY)-pd.Timedelta(days=30)]})), **kwargs)


def test_exact_release_publishes_only_real_complete_current_predictions(scoring):
    raw, archive = scoring
    assert publish() == 7
    frame = archive.call_args.args[1]
    assert frame.ticker.tolist() == [f'T{i}' for i in range(7)]
    assert set(frame.datum.dt.date) == {pd.Timestamp(DAY).date()}
    assert set(frame.score) == {.75}
    assert archive.call_args.kwargs['mode'] == 'prospective'
    assert archive.call_args.kwargs['config']['candidate_only'] is True


def test_optional_xgb_features_are_passed_natively_without_imputation(scoring):
    raw, archive = scoring
    raw['macd_hist'] = None
    model = BinaryModel()
    assert publish(model, features=['rsi14', 'macd_hist', 'trailing_pe'], native_missing_values=True) == 7
    assert model.seen[['macd_hist','trailing_pe']].isna().all().all()
    assert archive.call_args.kwargs['config']['native_missing_features'] == ['macd_hist', 'trailing_pe']
    # The model accepts NaN fundamentals, but a missing base snapshot still cannot pass.
    raw, archive = scoring
    archive.reset_mock(); raw['ma200'] = None
    assert publish(model, features=['rsi14', 'trailing_pe'], native_missing_values=True) == 0
    archive.assert_not_called()


def test_identical_repeats_are_not_weighted_and_conflicts_are_not_hidden(scoring, monkeypatch):
    raw, archive = scoring
    monkeypatch.setattr(pd, 'read_sql_query', lambda *a, **k:pd.concat([raw,raw.iloc[:1]], ignore_index=True))
    assert publish() == 7
    archive.reset_mock()
    conflict = raw.iloc[:1].copy(); conflict['rsi14'] = 99.
    monkeypatch.setattr(pd, 'read_sql_query', lambda *a, **k:pd.concat([raw,conflict], ignore_index=True))
    assert publish() == 0
    archive.assert_not_called()


def test_bad_technical_dates_and_old_cohort_are_not_current_picks(scoring):
    raw, archive = scoring
    raw.loc[:3, 'technische_datum'] = pd.Timestamp(DAY)-pd.Timedelta(days=5)
    assert publish() == 0
    archive.assert_not_called()
    earlier = pd.Timestamp(DAY)-pd.Timedelta(days=1)
    raw['datum'] = earlier; raw['technische_datum'] = model_inputs.technical_day(earlier); raw['rsi14'] = 50.
    assert publish() == 0
    archive.assert_not_called()


def test_invalid_policy_cannot_lower_coverage(scoring, monkeypatch):
    _, archive = scoring
    ctx = context(); ctx['source_event'] = 'schedule'
    monkeypatch.setattr(picks, 'load_feature_context', lambda:ctx)
    with pytest.raises(ValueError):
        publish()
    archive.assert_not_called()


def test_train_overlap_and_invalid_probabilities_never_reach_archive(scoring):
    _, archive = scoring
    with pytest.raises(ValueError, match='overlappen'):
        publish(train=pd.DataFrame({'datum':[pd.Timestamp(DAY)]}))
    for values in ([np.nan, .8], [.5, 1.1], [.2, -.1], [.2, .2]):
        model = BinaryModel(); model.predict_proba = lambda frame:np.tile(values,(len(frame),1))
        with pytest.raises(ValueError, match='voorspellingen'):
            publish(model)
    archive.assert_not_called()


def test_query_projects_only_known_features_and_guards_fundamental_availability():
    query = picks.candidate_query(['rsi14', 'trailing_pe'])
    assert 'g."rsi14"' in query and 'f."trailing_pe"' in query
    assert 'bijgewerkt_op' in query and "AT TIME ZONE 'UTC'" in query
    assert 'f.datum::date=' in query and query.count('%s') == 2
    from common.sel_par_inputs import sel_par_query
    rewritten = sel_par_query(query)
    assert 'fundamentals_tijdig_bekend' in rewritten
    with pytest.raises(ValueError): picks.candidate_query(['rsi14; DROP TABLE x'])
