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


def test_fisher_legitimate_missing_price_still_has_no_signal():
    scope = functions('bot_00Fisher.py')
    scope['yf'].Ticker.return_value = SimpleNamespace(info={})
    assert scope['analyse_ticker']('TEST', scope['FISHER_CFG']) is None
