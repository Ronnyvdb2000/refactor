"""Data failures must be visible while independent tickers still get processed."""
from types import SimpleNamespace
from unittest.mock import Mock
import pandas as pd
import pytest
from strats import bot_00dm as dm
from common import io


def test_revenue_failures_are_reported_and_do_not_erase_other_tickers(monkeypatch, capsys):
    good = SimpleNamespace(financials=pd.DataFrame({pd.Timestamp('2025-12-31'):[120],
        pd.Timestamp('2024-12-31'):[100]}, index=['Total Revenue']))
    def company(ticker):
        if ticker == 'BAD':
            raise OSError('SYNTHETIC_PRIVATE_URL')
        return good
    monkeypatch.setattr(dm.yf, 'Ticker', company)
    errors = []
    assert dm.compute_revenue_growth(['BAD','GOOD'], diagnostics=errors) == {'GOOD':20.}
    assert len(errors) == 1 and 'BAD' in errors[0] and 'OSError' in errors[0]
    assert 'SYNTHETIC_PRIVATE_URL' not in capsys.readouterr().out
    with pytest.raises(RuntimeError, match='onvolledig'):
        dm.compute_revenue_growth(['BAD'])


def test_partial_revenue_scan_cannot_finish_green(monkeypatch):
    monkeypatch.setenv('TELEGRAM_REPORT_ONLY', '0')
    monkeypatch.setattr(dm, 'bouw_bestandslijst', lambda: ['one'])
    monkeypatch.setattr(dm, 'load_tickers_from_file', lambda path: ['BAD'])
    monkeypatch.setattr(dm, 'label_voor', lambda path: 'X')
    monkeypatch.setattr(dm, 'download_history', lambda *a, **k:
        pd.DataFrame(dict(Ticker=['BAD'], Date=[pd.Timestamp('2025-12-31')], Close=[100.])))
    monkeypatch.setattr(dm.yf, 'Ticker', Mock(side_effect=OSError('unavailable')))
    monkeypatch.setattr(dm, 'analyse_ticker', lambda *a: None)
    email = Mock(return_value=True)
    monkeypatch.setattr(dm, 'send_email', email)
    monkeypatch.setattr(dm, 'send_telegram', Mock(return_value=True))
    with pytest.raises(RuntimeError, match='Scan onvolledig'):
        dm.run_live_engine()
    assert '[ONVOLLEDIG]' in email.call_args.kwargs['subject']


def test_unexpected_batch_programming_error_is_not_swallowed(monkeypatch):
    history = pd.DataFrame({('TEST','Close'):[100.]}, index=pd.to_datetime(['2025-01-01']))
    history.columns = pd.MultiIndex.from_tuples(history.columns)
    monkeypatch.setattr(io.yf, 'download', lambda **kw: history)
    monkeypatch.setattr(io, '_normalise', Mock(side_effect=RuntimeError('unexpected implementation error')))
    with pytest.raises(RuntimeError, match='implementation error'):
        io._download_history_batch(['TEST'])
