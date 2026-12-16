"""Retry read-only admission queries without repeating training or bypassing history."""
from unittest.mock import Mock

import pytest
import requests

from maintenance import weekly_model_preflight as gate
from test_weekly_model_handoff import NOW, response, run


def failed_response(status):
    result = Mock(status_code=status)
    result.raise_for_status.side_effect = requests.HTTPError(response=result)
    return result


@pytest.mark.parametrize('error', [requests.Timeout('timeout'), failed_response(503), failed_response(429)])
def test_temporary_history_failure_preserves_completed_training_decision(monkeypatch, error):
    pause = Mock()
    monkeypatch.setattr('maintenance.resolve_feature_manifest.time.sleep', pause)
    session = Mock()
    history = response({'workflow_runs': [run()]})
    jobs = response({'total_count': 1, 'jobs': [{'name': 'train', 'conclusion': 'success'}]})
    session.get.side_effect = [error, history, jobs]
    assert gate.completed_week(session, 'o/r', 'x.yml', ['train'], gate.weekly_slot(NOW, 2), 8)
    assert session.get.call_count == 3
    assert session.get.call_args_list[0] == session.get.call_args_list[1]
    pause.assert_called_once_with(1)
    history.close.assert_called_once()
    jobs.close.assert_called_once()


def test_exhausted_history_stays_blocked(monkeypatch):
    monkeypatch.setattr('maintenance.resolve_feature_manifest.time.sleep', Mock())
    session = Mock()
    session.get.side_effect = requests.Timeout('unavailable')
    with pytest.raises(requests.Timeout):
        gate.completed_week(session, 'o/r', 'x.yml', ['train'], gate.weekly_slot(NOW, 2), 8)
    assert session.get.call_count == 5


def test_authorization_failure_does_not_retry(monkeypatch):
    pause = Mock()
    monkeypatch.setattr('maintenance.resolve_feature_manifest.time.sleep', pause)
    session = Mock()
    session.get.return_value = failed_response(403)
    with pytest.raises(requests.HTTPError):
        gate.completed_week(session, 'o/r', 'x.yml', ['train'], gate.weekly_slot(NOW, 2), 8)
    session.get.assert_called_once()
    pause.assert_not_called()
