"""Real CAN SLIM engine prepares data without storage or external delivery."""
from datetime import datetime, timezone
import json
from unittest.mock import Mock

import pandas as pd
import pytest

from maintenance import project_r2_can_slim_source as adapter
from maintenance import project_r2_source_live as source
from strats import bot_00cs as bot


@pytest.fixture
def scan(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    day = datetime.now(timezone.utc).date().isoformat()
    for key, value in dict(GITHUB_SHA='offline-code', GITHUB_RUN_ID='42',
                           GITHUB_RUN_ATTEMPT='1', TELEGRAM_REPORT_ONLY='1',
                           TELEGRAM_TOKEN='capture-only', TELEGRAM_CHAT_ID='capture-only').items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(bot, 'today_str', lambda: day)
    monkeypatch.setattr(bot, 'bouw_bestandslijst', lambda: ['synthetic'])
    monkeypatch.setattr(bot, 'load_tickers_from_file', lambda name: ['A', 'B', 'C', 'D'])
    monkeypatch.setattr(bot, 'label_voor', lambda name: 'TEST')
    dates = pd.bdate_range(end=day, periods=252)
    history = pd.DataFrame([dict(Ticker=ticker, Date=date, Close=100+i*(j+1))
                            for j, ticker in enumerate('ABCD') for i, date in enumerate(dates)])
    monkeypatch.setattr(bot, 'download_history', lambda *args, **kwargs: history)
    monkeypatch.setattr(bot, 'get_fundamentals', lambda ticker: {})
    signal = bot.CSSignaal(ticker='D', price=100., score=7, score_labels=[],
        c_ok=True, a_ok=True, n_ok=True, s_ok=True, l_ok=True, i_ok=True, m_ok=True,
        eps_q_growth=30., eps_cagr=30., rs=74.25, pct_from_high=0., vol_ratio=2.,
        inst_pct=10., ma200=90., stop=92., high52w=100., total_score=7.)
    monkeypatch.setattr(bot, 'analyse_ticker', lambda ticker, *args: signal if ticker == 'D' else None)
    monkeypatch.setattr(bot, 'log_selectie', Mock(side_effect=AssertionError('No database during preparation')))
    monkeypatch.setattr(bot, 'send_telegram', Mock(side_effect=AssertionError('No Telegram during preparation')))
    monkeypatch.setattr(bot, 'send_email', Mock(side_effect=AssertionError('No email during preparation')))
    monkeypatch.setattr(source, 'require_backend', lambda: None)
    from common import project_db
    monkeypatch.setattr(project_db, 'connect', Mock(side_effect=AssertionError('No runtime connection')))
    return day


def test_prepare_captures_selection_and_final_status_without_side_effects(scan):
    source.prepare('can-slim')
    payload = json.loads(source.PATH.read_text())['payload']
    assert payload['scan_complete'] is True and payload['scan_error'] is None
    assert len(payload['rows']) == 1
    row = payload['rows'][0]
    assert (row['ticker'], row['datum'], row['strategie'], row['koers']) == ('D', scan, 'bot_00cs', 100.)
    assert 'AFGEROND' in payload['telegram'][0]
    assert len(payload['email']) == 1
    assert not source.RECEIPT.exists()
    bot.log_selectie.assert_not_called()
    bot.send_telegram.assert_not_called()
    bot.send_email.assert_not_called()


def test_provider_failure_stays_incomplete_in_prepared_payload(scan, monkeypatch):
    monkeypatch.setattr(bot, 'get_fundamentals', Mock(side_effect=RuntimeError('synthetic unavailable')))
    source.prepare('can-slim')
    payload = json.loads(source.PATH.read_text())['payload']
    assert payload['scan_complete'] is False
    assert 'synthetic unavailable' in payload['scan_error']
    assert payload['rows'] == []
    assert 'ONVOLLEDIG' in payload['telegram'][0]
    assert '[ONVOLLEDIG]' in payload['email'][0]['subject']


def test_adapter_never_runs_backtest():
    with pytest.raises(ValueError, match='live'):
        adapter.run_engine('backtest', store_selection=None, telegram=None, email=None)
