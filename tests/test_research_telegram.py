import io
import json
from unittest.mock import patch

import pytest
from research.telegram import send_text, format_result


def test_missing_credentials(monkeypatch):
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="ontbreekt"):
        send_text("test")


def test_plain_text_chunks(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "secret")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    responses = [io.BytesIO(json.dumps({'ok': True, 'result': {'message_id': n, 'chat': {'id': 123}}}).encode())
                 for n in range(1, 5)]
    with patch("research.telegram.urlopen", side_effect=responses) as post:
        receipt = send_text("<test>" * 1000)
    parts = [json.loads(call.args[0].data) for call in post.call_args_list]
    assert ''.join(p['text'] for p in parts) == '<test>' * 1000
    assert all(len(p['text']) <= 1800 and 'parse_mode' not in p for p in parts)
    assert receipt['message_ids'] == [1, 2, 3, 4]
    assert receipt['status'] == 'confirmed'


def test_delivery_failure_redacts_token(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "secret")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    for response in (lambda *a, **k: io.BytesIO(b'{"ok":false}'),
                     lambda *a, **k: (_ for _ in ()).throw(OSError('secret'))):
        with patch("research.telegram.urlopen", side_effect=response):
            with pytest.raises(RuntimeError) as error:
                send_text("test")
            assert "secret" not in str(error.value)


def test_report_labels_empty_simulation():
    text = format_result({'run_id': 'abc', 'manifest': {'currency': 'USD', 'policy': {'capital': 50000}},
                          'simulation': {'gross_exposure': 0, 'remaining_cash': 50000,
                                         'estimated_stop_loss': 0, 'positions': []}})
    assert 'geen orders' in text and 'Geen signalen' in text and 'USD' in text


def test_partial_delivery_is_uncertain_and_never_automatically_retried(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('TELEGRAM_TOKEN', 'private-token')
    monkeypatch.setenv('TELEGRAM_CHAT_ID', '987654321')
    summary = tmp_path/'summary.md'
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(summary))
    response = io.BytesIO(b'{"ok":true,"result":{"message_id":17,"chat":{"id":987654321}}}')
    with patch('research.telegram.urlopen', side_effect=[response, TimeoutError('private-token')]) as post:
        with pytest.raises(RuntimeError, match='voordat je opnieuw'):
            send_text('sensitive-report-text' * 100)
    assert post.call_count == 2
    output = capsys.readouterr().out + summary.read_text()
    assert 'uncertain' in output and '1/2' in output and '17' in output
    for private in ['private-token', '987654321', 'sensitive-report-text']:
        assert private not in output


@pytest.mark.parametrize('result', [
    {'ok': True},
    {'ok': True, 'result': {'message_id': True, 'chat': {'id': 123}}},
    {'ok': True, 'result': {'message_id': 1, 'chat': {'id': 456}}},
])
def test_unconfirmed_message_or_destination_fails(monkeypatch, result):
    monkeypatch.setenv('TELEGRAM_TOKEN', 'secret')
    monkeypatch.setenv('TELEGRAM_CHAT_ID', '123')
    with patch('research.telegram.urlopen', return_value=io.BytesIO(json.dumps(result).encode())) as post:
        with pytest.raises(RuntimeError):
            send_text('test')
    assert post.call_count == 1


def test_model_skip_summary_explains_green_noop(monkeypatch, tmp_path):
    from maintenance.weekly_model_preflight import skipped
    summary = tmp_path/'summary.md'
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(summary))
    assert skipped('modelwerk voor deze periode is al voltooid') == {'due': 'false'}
    text = summary.read_text()
    assert 'overgeslagen' in text and 'Geen training' in text and 'al voltooid' in text
