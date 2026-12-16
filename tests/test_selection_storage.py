import builtins
import importlib
import sys
import types
from unittest.mock import Mock

import pytest
from common.selection_storage import log_selectie, SelectionStorageError


def test_confirmed_insert_or_existing_selection(monkeypatch):
    persist = Mock(return_value=True)
    monkeypatch.setitem(sys.modules, 'common.db_logger', types.SimpleNamespace(log_selectie=persist))
    assert log_selectie(ticker='A', datum='2026-12-16') is True
    persist.assert_called_once_with(ticker='A', datum='2026-12-16')


@pytest.mark.parametrize('result', [False, None, 0])
def test_unconfirmed_storage_cannot_be_ignored(monkeypatch, result):
    monkeypatch.setitem(sys.modules, 'common.db_logger', types.SimpleNamespace(log_selectie=lambda **kw:result))
    with pytest.raises(SelectionStorageError, match='Opslag niet bevestigd voor A'):
        log_selectie(ticker='A')


def test_import_failure_is_lazy_but_fatal_on_write(monkeypatch):
    original = builtins.__import__
    def fail(name, *args, **kwargs):
        if name == 'common.db_logger':
            raise ImportError('missing driver')
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', fail)
    import common.selection_storage as module
    importlib.reload(module)
    with pytest.raises(module.SelectionStorageError) as error:
        module.log_selectie(ticker='A')
    assert isinstance(error.value.__cause__, ImportError)


def test_storage_exception_is_preserved(monkeypatch):
    failure = RuntimeError('write failed')
    monkeypatch.setitem(sys.modules, 'common.db_logger', types.SimpleNamespace(log_selectie=Mock(side_effect=failure)))
    with pytest.raises(RuntimeError) as error:
        log_selectie(ticker='A')
    assert error.value is failure
