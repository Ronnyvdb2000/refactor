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


def test_explicit_runtime_never_forwards_source_credentials(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    calls = []
    class Runtime:
        def connect(self, **kwargs):
            calls.append(kwargs)
            return 'local runtime connection'
    with project_db.runtime_session(Runtime()):
        assert project_db.connect('postgresql://private-source/db',connect_timeout=15) == 'local runtime connection'
    assert calls == [{'connect_timeout':15}]
    with pytest.raises(RuntimeError,match='not enabled'):
        project_db.connect('postgresql://private-source/db')


def test_bound_runtime_cannot_silently_select_supabase(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','supabase')
    with project_db.runtime_session(object()):
        with pytest.raises(RuntimeError,match='explicit'):
            project_db.connect('postgresql://private-source/db')
        with pytest.raises(RuntimeError,match='already bound'):
            with project_db.runtime_session(object()): pass


def test_runtime_rejects_admin_role_and_connection_override_before_network(monkeypatch):
    from common.project_runtime import Runtime
    from types import SimpleNamespace
    with pytest.raises(ValueError,match='restricted'):
        Runtime('postgresql://postgres:p@localhost/project_r2_verify',None,None)
    runtime = Runtime('postgresql://project_r2_app:p@localhost/project_r2_verify',None,
                      SimpleNamespace(require=lambda:pytest.fail('network must not be touched')))
    for kwargs in ({'host':'production'}, {'user':'postgres'}, {'async_':True},
                   {'options':'-c standard_conforming_strings=off'}):
        with pytest.raises(ValueError,match='overrides'):
            runtime.connect(**kwargs)
