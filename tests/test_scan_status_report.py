from unittest.mock import Mock
from common.scan_status_report import detailed_telegram_enabled, send_scan_status


def test_report_only_suppresses_details_but_sends_one_bounded_summary(monkeypatch):
    monkeypatch.setenv('TELEGRAM_REPORT_ONLY','1')
    monkeypatch.setenv('TELEGRAM_TOKEN','test')
    monkeypatch.setenv('TELEGRAM_CHAT_ID','test')
    assert not detailed_telegram_enabled()
    send=Mock(return_value=True)
    errors=['ticker: '+('x'*500)]*25
    send_scan_status('CAN SLIM',errors,send)
    send.assert_called_once()
    message=send.call_args.args[0]
    assert 'ONVOLLEDIG' in message and 'Fouten: 25' in message
    assert len(message)<2500
    assert send.call_args.kwargs['parse_mode'] is None


def test_no_opt_in_sends_nothing(monkeypatch):
    monkeypatch.delenv('TELEGRAM_REPORT_ONLY',raising=False)
    send=Mock()
    send_scan_status('Fisher',[],send)
    send.assert_not_called()


def test_delivery_failure_is_visible(monkeypatch):
    for key in ['TELEGRAM_REPORT_ONLY','TELEGRAM_TOKEN','TELEGRAM_CHAT_ID']:monkeypatch.setenv(key,'1')
    errors=[]
    send_scan_status('Fisher',errors,Mock(return_value=False))
    assert errors==['Telegram-eindrapport niet verstuurd']
