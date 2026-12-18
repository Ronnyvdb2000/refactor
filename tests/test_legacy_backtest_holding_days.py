"""Daily exits and per-symbol session counts in the weekly-entry backtests."""
from types import SimpleNamespace

import pandas as pd
import pytest

from strats import bot_00cs, bot_00db, bot_00dm


@pytest.fixture(params=[bot_00cs, bot_00db, bot_00dm], ids=['can-slim', 'darvas', 'dual-momentum'])
def backtest(request, monkeypatch, tmp_path):
    bot = request.param
    monkeypatch.chdir(tmp_path)
    days = pd.bdate_range('2020-01-01', '2022-01-31')
    history = pd.DataFrame(dict(Date=days, Ticker='TEST', Close=100.0))
    positions, analysed, trades = [], [], []
    position_type = bot.BTPosition

    def position(**kwargs):
        value = position_type(**kwargs)
        positions.append(value)
        return value

    def analyse(ticker, group, *args):
        if ticker != 'TEST':
            return None
        day = group.Date.max()
        analysed.append(day)
        if day == pd.Timestamp('2021-01-04'):
            return SimpleNamespace(price=100.0, stop=90.0, atr=1.0, score=8,
                                   n_ok=True, l_ok=True, m_ok=True, high52w=200.0,
                                   breakout=True,
                                   db=SimpleNamespace(breakout=True,
                                                      huidige_box=SimpleNamespace(top=200.0)))
        return None

    monkeypatch.setattr(bot, 'bouw_bestandslijst', lambda: ['synthetic'])
    monkeypatch.setattr(bot, 'load_tickers_from_file', lambda _: ['TEST'])
    monkeypatch.setattr(bot, 'download_history', lambda *args, **kwargs: history)
    monkeypatch.setattr(bot, 'BACKTEST_START', '2021-01-04')
    monkeypatch.setattr(bot, 'BACKTEST_END', '2021-12-31')
    monkeypatch.setattr(bot, 'BTPosition', position)
    monkeypatch.setattr(bot, 'analyse_ticker', analyse)

    if bot is bot_00dm:
        monkeypatch.setattr(bot, 'compute_rs_ratings', lambda frame: {'TEST': 99.0})
        monkeypatch.setattr(bot, 'top_pct_filter', lambda *args: ['TEST'])
        monkeypatch.setattr(bot, 'write_csv', lambda *args, **kwargs: None)
    return SimpleNamespace(bot=bot, history=history, positions=positions,
                           analysed=analysed, trades=trades)


@pytest.mark.parametrize('missing_close', [None, 0.0, float('inf')], ids=['absent', 'zero', 'infinite'])
def test_time_exit_counts_actual_symbol_sessions(backtest, missing_close):
    run = backtest
    # Another venue trades on a day when TEST has no quote. Its session must not
    # age TEST, and an absent quote must not produce an executable exit.
    if missing_close is None:
        run.history.drop(run.history.index[run.history.Date == '2021-01-05'], inplace=True)
    else:
        run.history.loc[run.history.Date == '2021-01-05', 'Close'] = missing_close
    run.history.loc[len(run.history) + 10] = [pd.Timestamp('2021-01-05'), 'OTHER', 100.0]
    expected = run.history.loc[(run.history.Ticker == 'TEST') &
                               (run.history.Date > '2021-01-04') &
                               (run.history.Close > 0) &
                               (run.history.Close < float('inf')), 'Date'].iloc[run.bot.MAX_HOLD_DAYS - 1]
    run.trades[:] = run.bot.run_backtest()['trades']
    assert len(run.positions) == 1
    assert run.positions[0].days == run.bot.MAX_HOLD_DAYS
    assert all(day.weekday() == 0 for day in run.analysed)
    assert len(run.trades) == 1
    assert run.trades[0]['exit_date'] == expected.date().isoformat()
    assert run.trades[0]['reason'].startswith('Time')


def test_stop_exit_between_entry_mondays(backtest, monkeypatch):
    run = backtest
    monkeypatch.setattr(run.bot, 'BACKTEST_END', '2021-01-08')
    # Finish before the next Monday, so a weekly-only exit loop cannot pass.
    run.history.loc[run.history.Date == '2021-01-06', 'Close'] = 80.0
    run.trades[:] = run.bot.run_backtest()['trades']
    assert len(run.positions) == 1
    assert run.positions[0].days == 2
    assert len(run.trades) == 1
    assert run.trades[0]['exit_date'] == '2021-01-06'


def test_no_entry_on_another_venues_monday(backtest, monkeypatch):
    run = backtest
    monkeypatch.setattr(run.bot, 'BACKTEST_END', '2021-01-04')
    run.history.drop(run.history.index[run.history.Date == '2021-01-04'], inplace=True)
    run.history.loc[len(run.history) + 10] = [pd.Timestamp('2021-01-04'), 'OTHER', 100.0]
    run.trades[:] = run.bot.run_backtest()['trades']
    assert run.positions == []
    assert pd.Timestamp('2021-01-01') not in run.analysed
