import pytest

from common import project_db


def test_native_connection_and_arguments_are_preserved(monkeypatch):
    monkeypatch.delenv('PROJECT_DB_BACKEND', raising=False)
    calls = []
    native = object()
    monkeypatch.setattr(project_db.psycopg2, 'connect',
                        lambda *args, **kw: calls.append((args, kw)) or native)
    assert project_db.connect('explicit-dsn', connect_timeout=15) is native
    assert calls == [(('explicit-dsn',), {'connect_timeout': 15})]


@pytest.mark.parametrize('backend', ['r2', 'local', '', 'typo'])
def test_unavailable_backend_never_opens_supabase(monkeypatch, backend):
    monkeypatch.setenv('PROJECT_DB_BACKEND', backend)
    monkeypatch.setattr(project_db.psycopg2, 'connect',
                        lambda *a, **k: pytest.fail('unexpected database connection'))
    with pytest.raises(RuntimeError, match='not enabled'):
        project_db.connect('explicit-dsn')


def test_environment_dsn_and_missing_configuration(monkeypatch):
    monkeypatch.delenv('PROJECT_DB_BACKEND', raising=False)
    monkeypatch.delenv('SUPABASE_DB_URL', raising=False)
    with pytest.raises(RuntimeError, match='ontbreekt'):
        project_db.connect()
    monkeypatch.setenv('SUPABASE_DB_URL', '  "postgresql://example/db"  ')
    monkeypatch.setattr(project_db.psycopg2, 'connect', lambda dsn: dsn)
    assert project_db.connect() == 'postgresql://example/db'
