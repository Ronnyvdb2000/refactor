"""Exercise the actual analysis bodies without provider calls or bot startup."""
import ast
import math
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest


def functions(filename):
    tree = ast.parse(Path('strats', filename).read_text())
    selected = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                and n.name in ('get_fundamentals', 'analyse_ticker', '_row')]
    cfg = {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body
           if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
           and n.targets[0].id in ('CS_CFG', 'FISHER_CFG')}
    scope = dict(math=math, yf=SimpleNamespace(Ticker=Mock()),
                 safe_float=lambda v: float(v) if v is not None else float('nan'), **cfg)
    code = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)]+selected,
                      type_ignores=[])
    exec(compile(ast.fix_missing_locations(code), filename, 'exec'), scope)
    return scope


@pytest.mark.parametrize('filename', ['bot_00cs.py', 'bot_00Fisher.py'])
def test_provider_error_is_not_a_valid_empty_selection(filename):
    scope = functions(filename)
    failure = OSError('provider unavailable')
    scope['yf'].Ticker.side_effect = failure
    with pytest.raises(RuntimeError, match='TEST') as error:
        if 'get_fundamentals' in scope:
            scope['get_fundamentals']('TEST')
        else:
            scope['analyse_ticker']('TEST', scope['FISHER_CFG'])
    assert error.value.__cause__ is failure


@pytest.mark.parametrize('filename', ['bot_00cs.py', 'bot_00Fisher.py'])
def test_financial_statement_failure_is_not_missing_fundamentals(filename):
    scope = functions(filename)
    class Company:
        info = {'currentPrice':10, 'marketCap':1e9}
        @property
        def financials(self):
            raise OSError('statement unavailable')
    scope['yf'].Ticker.return_value = Company()
    with pytest.raises(RuntimeError, match='TEST'):
        if 'get_fundamentals' in scope:
            scope['get_fundamentals']('TEST')
        else:
            scope['analyse_ticker']('TEST', scope['FISHER_CFG'])


def test_can_slim_programming_error_propagates():
    scope = functions('bot_00cs.py')
    with pytest.raises(RuntimeError, match='TEST') as error:
        scope['analyse_ticker']('TEST', object(), {}, {})
    assert isinstance(error.value.__cause__, AttributeError)


@pytest.mark.parametrize('phase', ['company_info', 'annual_financials'])
def test_can_slim_fundamental_diagnosis_is_specific_without_raw_provider_text(phase):
    import requests
    scope = functions('bot_00cs.py')
    failure = requests.HTTPError('URL contains SYNTHETIC_SECRET and private provider body')
    failure.response = SimpleNamespace(status_code=429)

    class Company:
        @property
        def info(self):
            if phase == 'company_info':
                raise failure
            return {}

        @property
        def financials(self):
            raise failure

    scope['yf'].Ticker.return_value = Company()
    with pytest.raises(RuntimeError) as error:
        scope['get_fundamentals']('TEST')
    message = str(error.value)
    assert f'fase={phase}' in message
    assert 'oorzaak=HTTPError' in message and 'http_status=429' in message
    assert 'SYNTHETIC_SECRET' not in message and 'provider body' not in message


def test_fisher_legitimate_missing_price_still_has_no_signal():
    scope = functions('bot_00Fisher.py')
    scope['yf'].Ticker.return_value = SimpleNamespace(info={})
    assert scope['analyse_ticker']('TEST', scope['FISHER_CFG']) is None


def test_fisher_continues_after_ticker_errors_then_emails_and_fails():
    tree = ast.parse(Path('strats/bot_00Fisher.py').read_text())
    live = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'run_live_engine')
    calls=[]
    def analyse(ticker, cfg):
        calls.append(ticker)
        if ticker == 'BAD':
            raise RuntimeError('provider failed')
        return None
    email=Mock(return_value=True)
    scope=dict(today_str=lambda:'2026-12-16',FISHER_CFG=dict(throttle_sec=0,min_score=4,top_n=10),
               bouw_bestandslijst=lambda:['list'],load_tickers_from_file=lambda p:['BAD','GOOD'],
               label_voor=lambda p:'Test',analyse_ticker=analyse,time=SimpleNamespace(sleep=lambda _:None),
               format_bericht=lambda *args:None,send_email=email)
    code=ast.Module(body=[ast.ImportFrom(module='__future__',names=[ast.alias(name='annotations')],level=0),live],type_ignores=[])
    from common.scan_status_report import detailed_telegram_enabled, send_scan_status
    scope.update(detailed_telegram_enabled=detailed_telegram_enabled, send_scan_status=send_scan_status, send_telegram=Mock(return_value=True))
    exec(compile(ast.fix_missing_locations(code),'fisher-live','exec'),scope)
    with pytest.raises(RuntimeError,match='Scan onvolledig'):
        scope['run_live_engine']()
    assert calls == ['BAD','GOOD']
    assert '[ONVOLLEDIG]' in email.call_args.args[0]
    assert 'BAD' in email.call_args.args[1] and 'provider failed' in email.call_args.args[1]


def test_can_slim_fundamental_error_skips_only_that_ticker_and_reports():
    import pandas as pd
    tree=ast.parse(Path('strats/bot_00cs.py').read_text())
    live=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='run_live_engine')
    frames=[]
    for i in range(10):
        frames.append(pd.DataFrame(dict(Ticker=f'T{i}', Date=pd.bdate_range('2025-01-01',periods=260),
                                        Close=[100+j*(i+1) for j in range(260)])))
    history=pd.concat(frames)
    requested=[];analysed=[]
    def fundamentals(ticker):
        requested.append(ticker)
        if ticker=='T8':raise RuntimeError('fundamental provider failed')
        return {}
    def analyse(ticker,*args):analysed.append(ticker);return None
    email=Mock(return_value=True)
    scope=dict(today_str=lambda:'2026-12-16',bouw_bestandslijst=lambda:['list'],
        load_tickers_from_file=lambda p:[f'T{i}' for i in range(10)],label_voor=lambda p:'Test',
        download_history=lambda *a,**kw:history,math=math,safe_float=float,START_CAPITAL=50000,
        get_fundamentals=fundamentals,analyse_ticker=analyse,format_bericht=lambda *a:None,send_email=email,
        log_selectie=Mock(side_effect=AssertionError("No selection expected")))
    code=ast.Module(body=[ast.ImportFrom(module='__future__',names=[ast.alias(name='annotations')],level=0),live],type_ignores=[])
    from common.scan_status_report import detailed_telegram_enabled, send_scan_status
    scope.update(detailed_telegram_enabled=detailed_telegram_enabled, send_scan_status=send_scan_status, send_telegram=Mock(return_value=True))
    exec(compile(ast.fix_missing_locations(code),'cs-live','exec'),scope)
    with pytest.raises(RuntimeError,match='Scan onvolledig'):scope['run_live_engine']()
    assert 'T8' in requested and 'T9' in requested
    assert 'T8' not in analysed and 'T9' in analysed
    assert '[ONVOLLEDIG]' in email.call_args.kwargs['subject']
    assert 'T8' in email.call_args.kwargs['body']
