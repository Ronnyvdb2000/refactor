"""Exercise runtime settings and failure paths across the extracted modules."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from models import score_xgboost as score
from models import xLightgbmV2 as lightgbm
from models import xgboostV3 as trainer


def test_score_top_limit_and_tie_order_follow_runtime_configuration(monkeypatch):
    rows = [dict(ticker='B', score=.9), dict(ticker='A', score='.9'),
            dict(ticker='C', score=.8), dict(ticker='BAD', score='unknown')]
    monkeypatch.setattr(score, 'TOP_N', 1)
    assert score.bepaal_top_resultaten(rows).ticker.tolist() == ['A']
    monkeypatch.setattr(score, 'TOP_N', 3)
    assert score.bepaal_top_resultaten(rows).ticker.tolist() == ['A', 'B', 'C']


def test_column_read_failure_preserves_cause_when_rollback_also_fails():
    conn = MagicMock()
    original = OSError('synthetic read failure')
    conn.cursor.side_effect = original
    conn.rollback.side_effect = OSError('synthetic rollback failure')
    with pytest.raises(RuntimeError, match='synthetic read failure') as error:
        score.haal_kolommen_op(conn, 'xgboost_scores')
    assert error.value.__cause__ is original
    conn.rollback.assert_called_once()


def test_database_connection_uses_current_connector(monkeypatch):
    connection = MagicMock()
    connect = MagicMock(return_value=connection)
    monkeypatch.setattr(score, 'project_connect', connect)
    monkeypatch.setattr(score, 'SUPABASE_DB_URL', 'offline')
    assert score.open_database() is connection
    connect.assert_called_once()


def test_lightgbm_summary_uses_current_output_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(lightgbm, 'RESULTS_DIR', str(tmp_path))
    args = SimpleNamespace(target='absolute', geen_embargo=False, exclude_strategie=[])
    path = Path(lightgbm.write_summary(
        [dict(horizon='10d', status='getraind', auc=float('nan'))], args))
    assert path.parent == tmp_path
    text = path.read_text()
    assert 'HORIZON: 10d' in text and 'auc: None' in text
    assert 'Embargo: True' in text


def test_lightgbm_report_thresholds_follow_current_configuration(monkeypatch):
    result = dict(status='getraind', auc=.6)
    monkeypatch.setattr(lightgbm, 'AUC_GOED', .65)
    assert lightgbm._status_emoji(result) == ('🟡', 'getraind (zwak)')
    monkeypatch.setattr(lightgbm, 'AUC_GOED', .55)
    assert lightgbm._status_emoji(result) == ('🟢', 'getraind')


def test_model_status_validates_the_configured_file_before_claiming_availability(tmp_path, monkeypatch):
    validate = MagicMock(return_value=False)
    monkeypatch.setattr(trainer, 'MODEL_DIR', str(tmp_path))
    monkeypatch.setattr(trainer, 'valideer_modelbestand', validate)
    assert trainer.model_status('30d') == 'geen technisch bruikbaar modelbestand'
    validate.assert_called_once_with(
        str(tmp_path / 'xgboostV3_30d_model.pkl'), trainer.FEATURE_COLUMNS, '30d', stil=True)
    validate.return_value = True
    assert trainer.model_status('30d') == (
        'bestaand model technisch gecontroleerd; kwaliteit niet bevestigd')
