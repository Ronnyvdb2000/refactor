from unittest.mock import patch
from common import notify
import pytest
import requests


def test_report_splits_utf16_without_losing_text():
    body = 'A' * 3899 + '📊' * 2100 + '\nlaatste deel'
    with patch.object(notify, 'send_telegram', return_value=True) as send:
        assert notify.send_telegram_report(body)
    parts = [call.args[0] for call in send.call_args_list]
    assert ''.join(parts) == body
    assert all(len(p.encode('utf-16-le')) // 2 <= 3900 for p in parts)
    assert all(call.kwargs == {'parse_mode': None} for call in send.call_args_list)


def test_report_attempts_later_parts_after_failure(capsys):
    with patch.object(notify, 'send_telegram', side_effect=[False, True]) as send:
        assert not notify.send_telegram_report('x' * 4000)
    assert send.call_count == 2
    assert 'rapportdeel 1/2 niet verzonden' in capsys.readouterr().out


@pytest.mark.parametrize('error_type', [requests.exceptions.ConnectionError,
    requests.exceptions.Timeout, ValueError])
@pytest.mark.parametrize('on_retry', [False, True])
def test_telegram_failure_never_logs_credentials_or_request_text(monkeypatch, capsys, error_type, on_retry):
    token = 'SYNTHETIC_TOKEN_MUST_STAY_PRIVATE'
    monkeypatch.setenv('TELEGRAM_TOKEN', token)
    monkeypatch.setenv('TELEGRAM_CHAT_ID', 'SYNTHETIC_CHAT')
    error = error_type('Request https://api.telegram.org/bot'+token+'/sendMessage private message')
    effects = [error]
    if on_retry:
        from unittest.mock import Mock
        effects.insert(0, Mock(status_code=400))
    with patch.object(notify.requests, 'post', side_effect=effects):
        assert notify.send_telegram('private message') is False
    output = capsys.readouterr().out
    assert token not in output
    assert 'SYNTHETIC_CHAT' not in output
    assert 'private message' not in output
    assert 'https://' not in output
    assert 'Telegram' in output


def test_successful_telegram_delivery_still_returns_true(monkeypatch):
    from unittest.mock import Mock
    monkeypatch.setenv('TELEGRAM_TOKEN', 'synthetic')
    monkeypatch.setenv('TELEGRAM_CHAT_ID', 'synthetic')
    with patch.object(notify.requests, 'post', return_value=Mock(status_code=200,
        json=Mock(return_value={'ok': True}))) as send:
        assert notify.send_telegram('hello')
    send.assert_called_once()
