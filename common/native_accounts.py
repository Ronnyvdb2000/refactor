"""Reports for independent per-ticker research accounts in native quote units."""
import json
import math
from pathlib import Path

import pandas as pd
from common.sizing import TRADE_COST_FIXED, TRADE_COST_PCT, SLIPPAGE_PCT


def report_accounts(cash, positions, trades, history, *, initial_cash, start, end,
                    strategy, tax_rate, output_dir='results'):
    """Never add native monetary values across tickers or imply an FX conversion.

    Open positions are marked at their last valid observed close within the test
    period. Missing marks remain unavailable, and their dates stay explicit.
    """
    if not math.isfinite(initial_cash) or initial_cash <= 0:
        raise ValueError('Positief en eindig startkapitaal per ticker vereist')
    if set(positions) - set(cash) or any(row['ticker'] not in cash for row in trades):
        raise ValueError('Positie of transactie zonder eigen rekening')
    days = pd.to_datetime(history['Date'], errors='coerce')
    prices = pd.to_numeric(history['Close'], errors='coerce')
    valid = (days.between(pd.Timestamp(start), pd.Timestamp(end)) &
             prices.gt(0) & prices.lt(float('inf')))
    latest = history.loc[valid, ['Ticker']].assign(Date=days[valid], Close=prices[valid])
    latest = latest.sort_values('Date').drop_duplicates('Ticker', keep='last').set_index('Ticker')
    own_trades = {ticker: [] for ticker in cash}
    for row in trades:
        own_trades[row['ticker']].append(row)
    accounts = []
    for ticker, balance in sorted(cash.items()):
        if not math.isfinite(balance) or balance < -1e-8:
            raise ValueError('Ongeldig kassaldo in oorspronkelijke koerseenheden')
        own = own_trades[ticker]
        position = positions.get(ticker)
        mark = float(latest.loc[ticker, 'Close']) if ticker in latest.index else None
        equity = balance + position.size * mark if position and mark is not None else (
            balance if position is None else None)
        quote_day = latest.loc[ticker, 'Date'].date().isoformat() if mark is not None else None
        status = ('missing_valuation_price' if position and mark is None else
                  'no_observed_quotes' if mark is None else 'open' if position else 'cash')
        gains = sum(max(0.0, float(row['net'])) for row in own)
        losses = -sum(min(0.0, float(row['net'])) for row in own)
        accounts.append(dict(ticker=ticker, price_unit='native_quote_unit', status=status,
                             initial_cash=initial_cash, cash=float(balance),
                             ending_equity=float(equity) if equity is not None else None,
                             return_pct=100 * (equity / initial_cash - 1) if equity is not None and mark is not None else None,
                             valued_through=quote_day, open_positions=int(position is not None),
                             shares=position.size if position else 0, mark=mark,
                             entry_price=position.entry_price if position else None,
                             closed_trades=len(own),
                             win_rate=sum(row['net'] > 0 for row in own) / len(own) if own else None,
                             profit_factor=gains / losses if losses else None,
                             realized_net=sum(float(row['net']) for row in own),
                             tax_scenario=sum(float(row['tax']) for row in own)))
    report = dict(schema_version=1, mode='independent_native_accounts', strategy=strategy,
                  start=str(start), end=str(end), initial_cash_per_ticker=initial_cash,
                  price_unit='native_quote_unit', accounts=accounts, trades=trades,
                  assumptions=dict(fx_conversion=False, shared_capital=False,
                      max_positions_per_account=1,
                      commission=dict(minimum_per_side=TRADE_COST_FIXED, fraction_per_side=TRADE_COST_PCT,
                                      unit='native_quote_unit', formula='max(minimum, fraction * notional)'),
                      slippage_fraction=SLIPPAGE_PCT,
                      tax_rate=tax_rate, tax_basis='existing positive-trade-profit scenario; no tax-law claim',
                      open_valuation='last observed close, no fictional sale or exit costs'))
    target = Path(output_dir) / f'{strategy}_backtest_accounts.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + '\n')
    print('Afzonderlijke rekeningen per ticker in oorspronkelijke koerseenheden; '
          'geen gezamenlijke portefeuille, valutaomrekening of EUR-rendement.')
    print(f'Start per rekening: {initial_cash:,.2f} oorspronkelijke koerseenheden. '
          'Kosten en belasting zijn de vastgelegde rekenscenario’s in diezelfde eenheden.')
    for account in accounts:
        value = account['ending_equity']
        result = account['return_pct']
        text = f'{value:.2f} | {result:+.2f}%' if result is not None else 'niet beschikbaar'
        print(f"{account['ticker']}: {text} | {account['status']} | koersdatum {account['valued_through']}")
    print(f'Per-ticker rapport: {target}')
    return report
