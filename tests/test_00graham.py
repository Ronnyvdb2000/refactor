"""Graham scoring and partial-scan regressions; no network, storage or delivery."""
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from strats import bot_00graham as bot


def company():
    dates = pd.to_datetime(['2025-12-31', '2024-12-31'])
    def frame(rows):
        return pd.DataFrame.from_dict(rows, orient='index', columns=dates)
    return SimpleNamespace(
        info=dict(currentPrice=50, marketCap=3e9, currentRatio=2.5,
                  dividendYield=2., trailingPE=10., priceToBook=1.2),
        balance_sheet=frame({'Total Assets':[1000,1000], 'Current Assets':[600,400],
            'Current Liabilities':[100,200], 'Long Term Debt':[100,200], 'Share Issued':[100,110]}),
        financials=frame({'Net Income':[120,80], 'Total Revenue':[1000,800], 'Gross Profit':[500,320]}),
        cashflow=frame({'Operating Cash Flow':[150,100]}))


@pytest.fixture
def source(monkeypatch):
    obj = company()
    monkeypatch.setattr(bot.yf, 'Ticker', lambda ticker: obj)
    return obj


def test_known_financials_produce_all_nine_points(source):
    signal = bot.analyse_ticker('TEST', bot.GRAHAM_CFG)
    assert signal.score == 9
    assert signal.piotroski_score == 9
    assert signal.eps_growth_pct == 50
    assert signal.eps_cagr_pct == 50
    assert signal.peg_ratio == .2
    assert signal.graham_number_ok and signal.eps_all_positive


def test_provider_column_order_does_not_change_growth_or_piotroski(source):
    before = bot.analyse_ticker('TEST', bot.GRAHAM_CFG)
    for name in ['financials', 'balance_sheet', 'cashflow']:
        setattr(source, name, getattr(source, name).iloc[:, ::-1])
    assert bot.analyse_ticker('TEST', bot.GRAHAM_CFG) == before


@pytest.mark.parametrize('price', [None, 0, -1, float('nan'), float('inf')])
def test_invalid_price_is_not_a_candidate(source, price):
    source.info['currentPrice'] = price
    assert bot.analyse_ticker('TEST', bot.GRAHAM_CFG) is None


@pytest.mark.parametrize('field', ['marketCap', 'currentRatio', 'trailingPE', 'priceToBook'])
def test_nonfinite_valuation_does_not_earn_a_point(source, field):
    source.info[field] = float('inf')
    signal = bot.analyse_ticker('TEST', bot.GRAHAM_CFG)
    assert signal.score < 9


def test_missing_statements_are_explicitly_unknown(source):
    source.financials = None
    source.balance_sheet = None
    source.cashflow = None
    signal = bot.analyse_ticker('TEST', bot.GRAHAM_CFG)
    assert signal.eps_years == 0 and not signal.eps_all_positive
    assert signal.piotroski_score == -1 and not signal.piotroski_ok
    assert 'onbekend' in signal.stabiliteit_label


def test_negative_earnings_do_not_count_as_stable_positive_growth(source):
    source.financials.loc['Net Income'] = [-5, -10]
    signal = bot.analyse_ticker('TEST', bot.GRAHAM_CFG)
    assert not signal.eps_all_positive and not signal.peg_ok


@pytest.mark.parametrize('failed_field', ['info', 'financials', 'balance_sheet', 'cashflow'])
def test_provider_failure_is_not_an_empty_valid_selection(monkeypatch, failed_field):
    obj = company()
    class Broken:
        def __getattr__(self, field):
            if field == failed_field:
                raise OSError('SYNTHETIC_PRIVATE_URL')
            return getattr(obj, field)
    monkeypatch.setattr(bot.yf, 'Ticker', lambda ticker: Broken())
    with pytest.raises(RuntimeError, match='TEST') as error:
        bot.analyse_ticker('TEST', bot.GRAHAM_CFG)
    assert 'SYNTHETIC_PRIVATE_URL' not in str(error.value)


def test_threshold_includes_the_boundary_and_rejects_worse_pe(source):
    source.info['trailingPE'] = bot.GRAHAM_CFG['pe_max']
    assert bot.analyse_ticker('TEST', bot.GRAHAM_CFG).pe_label.startswith('✓')
    source.info['trailingPE'] += .1
    assert bot.analyse_ticker('TEST', bot.GRAHAM_CFG).pe_label.startswith('✗')


@pytest.fixture
def live(monkeypatch, source):
    monkeypatch.setenv('TELEGRAM_REPORT_ONLY', '0')
    monkeypatch.setattr(bot, 'bouw_bestandslijst', lambda: ['first', 'second'])
    monkeypatch.setattr(bot, 'load_tickers_from_file', lambda path: ['BAD', 'GOOD'])
    monkeypatch.setattr(bot, 'label_voor', lambda path: path)
    monkeypatch.setattr(bot.time, 'sleep', lambda seconds: None)
    stored, email, telegram = Mock(), Mock(return_value=True), Mock(return_value=True)
    monkeypatch.setattr(bot, 'log_selectie', stored)
    monkeypatch.setattr(bot, 'send_email', email)
    monkeypatch.setattr(bot, 'send_telegram', telegram)
    return stored, email, telegram


def test_live_scan_deduplicates_and_preserves_partial_failure(live, monkeypatch, source):
    signal = bot.analyse_ticker('GOOD', bot.GRAHAM_CFG)
    def analyse(ticker, cfg):
        if ticker == 'BAD':
            raise RuntimeError('source failure')
        return signal
    analyse_mock = Mock(side_effect=analyse)
    monkeypatch.setattr(bot, 'analyse_ticker', analyse_mock)
    with pytest.raises(RuntimeError, match='Scan onvolledig'):
        bot.run_live_engine()
    assert analyse_mock.call_count == 2  # one lookup per ticker, across both lists
    stored, email, telegram = live
    assert stored.call_count == 2  # GOOD is published in each source exchange
    assert all(c.kwargs['ticker'] == 'GOOD' for c in stored.call_args_list)
    assert '[ONVOLLEDIG]' in email.call_args.args[0]
    assert all(c.args[0].startswith('[ONVOLLEDIG]') for c in telegram.call_args_list)


def test_storage_failure_is_fatal(live, monkeypatch):
    stored, _, _ = live
    monkeypatch.setattr(bot, 'load_tickers_from_file', lambda path: ['GOOD'])
    stored.side_effect = RuntimeError('storage unconfirmed')
    with pytest.raises(RuntimeError, match='storage unconfirmed'):
        bot.run_live_engine()


def test_empty_universe_is_not_success(live, monkeypatch):
    monkeypatch.setattr(bot, 'bouw_bestandslijst', lambda: [])
    with pytest.raises(RuntimeError, match='tickerbestanden'):
        bot.run_live_engine()


def test_report_sorts_and_limits_candidates_without_claiming_eur(source):
    from dataclasses import replace
    best = bot.analyse_ticker('BEST', bot.GRAHAM_CFG)
    lower = replace(best, ticker='LOWER', score=7)
    text = bot.format_bericht('X', [lower, best], [lower, best], dict(bot.GRAHAM_CFG, top_n=1))
    assert text.index('`BEST`') < text.index('`LOWER`')
    assert 'Bronkoers:50.00' in text and 'EUR50' not in text
