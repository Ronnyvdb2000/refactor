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


def test_recovery_log_retry_discards_partial_attempt(monkeypatch):
    from maintenance.meta_score_recovery import read_recovery_log
    from maintenance.resolve_feature_manifest import request_with_retry
    monkeypatch.setattr('maintenance.resolve_feature_manifest.time.sleep', Mock())
    first, second = Mock(), Mock()
    def broken_chunks(*args):
        yield b'partial '
        raise requests.exceptions.ChunkedEncodingError('interrupted')
    first.iter_content.side_effect = broken_chunks
    second.iter_content.return_value = [b'\xef\xbb\xbfcomplete ', b'evidence']
    session = Mock()
    session.get.side_effect = [first, second]
    assert request_with_retry(session, 'https://api.github.com/logs', stream=True,
                              consume=read_recovery_log) == 'complete evidence'
    first.close.assert_called_once()
    second.close.assert_called_once()


def test_oversized_recovery_log_is_not_retried(monkeypatch):
    from maintenance import meta_score_recovery as recovery
    from maintenance.resolve_feature_manifest import request_with_retry
    pause = Mock()
    monkeypatch.setattr('maintenance.resolve_feature_manifest.time.sleep', pause)
    monkeypatch.setattr(recovery, 'LOG_LIMIT', 8)
    result = Mock()
    result.iter_content.return_value = [b'12345678', b'9']
    session = Mock()
    session.get.return_value = result
    with pytest.raises(RuntimeError, match='overschrijdt'):
        request_with_retry(session, 'https://api.github.com/logs', stream=True,
                           consume=recovery.read_recovery_log)
    session.get.assert_called_once()
    pause.assert_not_called()
    result.close.assert_called_once()
