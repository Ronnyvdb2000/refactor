"""Native quote units must never share capital or become implicit EUR amounts."""
import json
from types import SimpleNamespace

import pandas as pd
import pytest

from common.native_accounts import report_accounts
from strats import bot_00cs, bot_00db, bot_00dm, bot_00ms, bot_00kr


def test_report_keeps_cash_profit_and_valuation_separate(tmp_path):
    history = pd.DataFrame(dict(Ticker=['US', 'GB', 'US'],
                                Date=pd.to_datetime(['2021-01-04', '2021-01-05', '2022-01-01']),
                                Close=[110.0, 10000.0, 9999.0]))
    report = report_accounts({'US': 40000.0, 'GB': 30000.0, 'NO_DATA': 50000.0},
                             {'US': SimpleNamespace(size=100, entry_price=100),
                              'GB': SimpleNamespace(size=2, entry_price=10000)},
                             [dict(ticker='US', net=50.0, tax=5.0)], history,
                             initial_cash=50000.0, start='2021-01-01', end='2021-01-08',
                             strategy='synthetic', tax_rate=.1, output_dir=tmp_path)
    accounts = {row['ticker']: row for row in report['accounts']}
    assert accounts['US']['ending_equity'] == 51000.0
    assert accounts['GB']['ending_equity'] == 50000.0
    assert accounts['US']['valued_through'] == '2021-01-04'
    assert accounts['GB']['realized_net'] == 0.0
    assert accounts['GB']['tax_scenario'] == 0.0
    assert accounts['NO_DATA']['return_pct'] is None
    assert accounts['NO_DATA']['status'] == 'no_observed_quotes'
    assert 'ending_equity' not in report
    assert json.loads((tmp_path / 'synthetic_backtest_accounts.json').read_text()) == report


def test_open_account_without_a_valid_mark_stays_unavailable(tmp_path):
    report = report_accounts({'TEST': 40000.0}, {'TEST': SimpleNamespace(size=100, entry_price=100)}, [],
                             pd.DataFrame(dict(Ticker=['TEST'], Date=['2021-01-04'], Close=[float('inf')])),
                             initial_cash=50000.0, start='2021-01-01', end='2021-01-08',
                             strategy='synthetic', tax_rate=.1, output_dir=tmp_path)
    assert report['accounts'][0]['ending_equity'] is None
    assert report['accounts'][0]['status'] == 'missing_valuation_price'


def signal(ticker, price):
    return SimpleNamespace(ticker=ticker, price=price, stop=price*.9, target=price*2,
        high52w=price*2, pivot=price*1.1, atr=price*.05, score=5, total_score=99,
        breakout=True, n_ok=True, l_ok=True, m_ok=True, rs=99, vcp_score=3, rr=2,
        eps_q_growth=25, inst_pct=50, pct_from_high=5, vol_ratio=2,
        rev_growth=20, rev_rank=90, rs_rank=90, breakout_vol=2, score_labels=[],
        tp_pct=1.0, resistance=price*2, rr_pct=30, rsi_monthly=50, rsi_label='RSI', macd_label='MACD',
        db=SimpleNamespace(breakout=True, n_boxes=2, huidige_box=SimpleNamespace(top=price*2, pct=5)))


@pytest.fixture(params=[bot_00cs, bot_00db, bot_00dm, bot_00ms, bot_00kr], ids=['cs', 'db', 'dm', 'ms', 'kr'])
def native_backtest(request, monkeypatch, tmp_path):
    bot = request.param
    days = pd.bdate_range('2020-01-01', '2021-01-18')
    frames = [pd.DataFrame(dict(Date=days, Ticker=t, Close=p, Stage2=1.0))
              for t, p in [('US.TEST', 100.0), ('GB.TEST', 10000.0)]]
    history = pd.concat(frames, ignore_index=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(bot, 'download_history', lambda *args, **kwargs: history.copy())
    monkeypatch.setattr(bot, 'BACKTEST_START', '2021-01-04')
    monkeypatch.setattr(bot, 'BACKTEST_END', '2021-01-08')
    # A legacy shared slot must not make unrelated native accounts compete.
    monkeypatch.setattr(bot, 'MAX_POSITIONS', 1)
    monkeypatch.setattr(bot, 'bouw_bestandslijst', lambda: ['synthetic'])
    monkeypatch.setattr(bot, 'load_tickers_from_file', lambda _: ['US.TEST', 'GB.TEST'])
    monkeypatch.setattr(bot, 'analyse_ticker', lambda t, g, *args, **kwargs:
                        signal(t, float(g.Close.iloc[-1])) if g.Date.max() == pd.Timestamp('2021-01-04') else None)
    if bot is bot_00dm:
        monkeypatch.setattr(bot, 'compute_rs_ratings', lambda frame: dict.fromkeys(frame.Ticker.unique(), 99.0))
        monkeypatch.setattr(bot, 'top_pct_filter', lambda scores, *args: list(scores))
    if bot is bot_00ms:
        monkeypatch.setattr(bot, 'load_exchange_universe', lambda **kwargs: {'synthetic': ['US.TEST', 'GB.TEST']})
        monkeypatch.setattr(bot, 'compute_rs_timeseries', lambda frame: pd.DataFrame({'TEST': [99.0]}))
        monkeypatch.setattr(bot, 'add_indicators', lambda frame, *args: frame)
        monkeypatch.setattr(bot, 'compute_breadth', lambda *args: None)
        monkeypatch.setattr(bot, 'load_benchmark_series', lambda *args: {})
        monkeypatch.setattr(bot, 'regime_at', lambda *args: SimpleNamespace(ok=True))
    return bot, history


def test_native_backtests_have_independent_cash_and_no_combined_equity(native_backtest):
    bot, history = native_backtest
    report = bot.run_backtest()
    assert report['mode'] == 'independent_native_accounts'
    accounts = {row['ticker']: row for row in report['accounts']}
    assert len(accounts) == 2
    assert all(row['initial_cash'] == 50000.0 for row in accounts.values())
    assert all(row['open_positions'] == 1 for row in accounts.values())
    assert all(0 <= row['cash'] < 50000.0 for row in accounts.values())
    assert all(row['ending_equity'] <= 50000.0 for row in accounts.values())
    assert all(row['valued_through'] == '2021-01-08' for row in accounts.values())
    assert 'ending_equity' not in report
    # Reprice only the GB holding after entry. US has the exact same balance,
    # exposure and return; its account cannot borrow GB profits or cash.
    history.loc[(history.Ticker == 'GB.TEST') & (history.Date > '2021-01-04'), 'Close'] = 11000.0
    changed = {row['ticker']: row for row in bot.run_backtest()['accounts']}
    assert changed['US.TEST'] == accounts['US.TEST']
    assert changed['GB.TEST']['ending_equity'] > accounts['GB.TEST']['ending_equity']


@pytest.mark.parametrize('exit_close', [80.0, 250.0], ids=['loss', 'taxable_gain'])
def test_closed_native_account_reconciles_cash_and_net_profit(native_backtest, monkeypatch, exit_close):
    bot, history = native_backtest
    monkeypatch.setattr(bot, 'BACKTEST_END', '2021-01-11')
    # Dual Momentum has no profit target: its profitable position closes at the
    # time limit, while other engines may hit their existing target first.
    monkeypatch.setattr(bot, 'MAX_HOLD_DAYS', 5)
    history.loc[(history.Ticker == 'US.TEST') & (history.Date == '2021-01-11'), 'Close'] = exit_close
    report = bot.run_backtest()
    account = next(row for row in report['accounts'] if row['ticker'] == 'US.TEST')
    assert account['status'] == 'cash'
    assert account['closed_trades'] == 1
    assert account['cash'] == pytest.approx(account['initial_cash'] + account['realized_net'])
    assert account['ending_equity'] == account['cash']


def test_quotes_after_test_end_cannot_close_a_native_account(native_backtest):
    bot, history = native_backtest
    history.loc[history.Date > '2021-01-08', 'Close'] = 1.0
    report = bot.run_backtest()
    assert report['trades'] == []
    assert all(row['status'] == 'open' for row in report['accounts'])


@pytest.mark.parametrize('bot', [bot_00cs, bot_00db, bot_00dm, bot_00ms, bot_00kr])
def test_live_report_has_native_prices_without_unsupported_position_size(bot):
    candidate = signal('US.TEST', 100.0)
    if bot is bot_00dm:
        text = bot.format_dm_per_exchange('Test', [candidate], [], 50000.0)
    elif bot is bot_00kr:
        text = bot.format_bericht('Test', [candidate], [candidate], 50000.0)
    else:
        text = bot.format_bericht('Test', [candidate], 50000.0)
    assert 'Oorspronkelijke koerseenheden' in text
    assert 'EUR100' not in text
    assert 'stuks' not in text
    assert 'Investering:' not in text
