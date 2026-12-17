"""Regressie: Minervini gebruikt expliciete koerswaarden en eigen kas per ticker.

De oude ongedefinieerde price_map/locals()-route mag niet terugkeren.
"""
import ast
import types
from pathlib import Path

import numpy as np
import pandas as pd

import strats.bot_00ms as ms

SOURCE = Path(ms.__file__)


def _market(seed=1, tickers=8, days=700):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range('2022-01-03', periods=days)
    rows = []
    for k in range(tickers):
        prices = np.maximum(50 + 10 * k + np.cumsum(rng.normal(0, 1.2, days)), 5)
        rows += [{'Date': d, 'Ticker': f'T{k}', 'Close': float(c)} for d, c in zip(dates, prices)]
    return pd.DataFrame(rows)


def _signal(ticker, group):
    group = group.sort_values('Date')
    if len(group) < 30:
        return None
    last = group['Close'].iloc[-1]
    if last > group['Close'].tail(20).mean() * 1.01:
        return types.SimpleNamespace(price=float(last), stop=float(last * 0.93),
                                     pivot=float(last * 1.10), atr=float(last * 0.02),
                                     ticker=ticker, target=float(last * 1.10),
                                     total_score=70, vcp_score=3, rs=80, rr=0.10/0.07)
    return None


def test_backtest_runs_and_sizes_positions_without_price_map_hack(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    frame = _market()
    captured = {}
    monkeypatch.setattr(ms, 'bouw_bestandslijst', lambda: ['x'])
    monkeypatch.setattr(ms, 'load_tickers_from_file', lambda name: sorted(frame['Ticker'].unique()))
    monkeypatch.setattr(ms, 'download_history', lambda tickers, period='5y': frame.copy())
    monkeypatch.setattr(ms, 'compute_rs_ratings', lambda data: {t: 50 for t in data['Ticker'].unique()})
    monkeypatch.setattr(ms, 'add_indicators', lambda data, rs: data.assign(Stage2=1.0))
    monkeypatch.setattr(ms, 'load_benchmark_series', lambda period: {})
    monkeypatch.setattr(ms, 'analyse_ticker', _signal)
    monkeypatch.setattr(ms, 'write_csv', lambda tdf, name, **kwargs: captured.setdefault('trades', tdf.copy()))
    monkeypatch.setattr(ms, 'csv_exports_enabled', lambda: False)
    report = ms.run_backtest()
    assert len(captured['trades']) > 0
    assert (captured['trades']['size'] > 0).all()
    assert len(report['accounts']) == frame.Ticker.nunique()
    assert all(account['initial_cash'] == ms.START_CAPITAL for account in report['accounts'])
    assert 'ending_equity' not in report
    assert 'Afzonderlijke rekeningen per ticker' in capsys.readouterr().out


def test_backtest_source_does_not_probe_locals():
    tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'run_backtest')
    calls = [node.func.id for node in ast.walk(function)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)]
    assert 'locals' not in calls
