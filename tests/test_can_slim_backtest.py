"""Exercise chronological CAN SLIM scans without provider or storage calls."""
from types import SimpleNamespace

import pandas as pd
import pytest

from strats import bot_00cs as bot


@pytest.fixture
def history(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    days = pd.bdate_range('2020-01-01', '2021-01-18')
    frame = pd.DataFrame(dict(Date=days, Ticker='TEST', Close=100.0))
    monkeypatch.setattr(bot, 'bouw_bestandslijst', lambda: ['synthetic'])
    monkeypatch.setattr(bot, 'load_tickers_from_file', lambda _: ['TEST'])
    monkeypatch.setattr(bot, 'download_history', lambda *args, **kwargs: frame)
    monkeypatch.setattr(bot, 'BACKTEST_START', '2021-01-04')
    monkeypatch.setattr(bot, 'BACKTEST_END', '2021-01-18')
    return frame


def test_every_monday_uses_only_history_available_at_that_scan(history, monkeypatch):
    calls = []

    def analyse(ticker, group, ratings, fundamentals):
        calls.append((group.Date.max(), len(group), dict(ratings)))
        return None

    monkeypatch.setattr(bot, 'analyse_ticker', analyse)
    bot.run_backtest()

    expected = list(pd.date_range('2021-01-04', '2021-01-18', freq='W-MON'))
    assert [day for day, _, _ in calls] == expected
    assert [size for _, size, _ in calls] == [int((history.Date <= day).sum()) for day in expected]
    assert all(ratings == {'TEST': 0.0} for _, _, ratings in calls)


def test_position_opens_on_monday_and_hits_target_midweek(history, monkeypatch):
    history.loc[history.Date >= '2021-01-06', 'Close'] = 120.0
    saved = []

    def analyse(ticker, group, ratings, fundamentals):
        if group.Date.max() == pd.Timestamp('2021-01-04'):
            return SimpleNamespace(price=100.0, stop=90.0, high52w=110.0,
                                   n_ok=True, l_ok=True, m_ok=True)
        return None

    monkeypatch.setattr(bot, 'analyse_ticker', analyse)
    monkeypatch.setattr(bot, 'write_csv', lambda frame, *args, **kwargs: saved.append(frame.copy()))
    bot.run_backtest()

    assert len(saved) == 1
    trades = saved[0]
    assert len(trades) == 1
    assert trades.iloc[0].entry_date == '2021-01-04'
    assert trades.iloc[0].exit_date == '2021-01-06'
    assert trades.iloc[0].days == 2
    assert trades.iloc[0].reason.startswith('TP')


def test_period_without_scan_mondays_finishes_without_analysis(history, monkeypatch, capsys):
    monkeypatch.setattr(bot, 'BACKTEST_START', '2021-01-05')
    monkeypatch.setattr(bot, 'BACKTEST_END', '2021-01-08')

    def unexpected_analysis(*args):
        pytest.fail('A period without scan dates must not analyse a ticker')

    monkeypatch.setattr(bot, 'analyse_ticker', unexpected_analysis)
    bot.run_backtest()
    assert 'Geen trades gegenereerd.' in capsys.readouterr().out
