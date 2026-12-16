import pytest

from common import project_db


def test_native_connection_and_arguments_are_preserved(monkeypatch):
    monkeypatch.setattr(project_db, "configured_backend", lambda: "supabase")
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
    monkeypatch.setattr(project_db, "configured_backend", lambda: "supabase")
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



def test_activated_r2_blocks_omitted_and_explicit_supabase_routes_before_network(monkeypatch,tmp_path):
    import json
    config=tmp_path/'runtime.json'
    config.write_text(json.dumps(dict(backend='r2',namespace='project/v1',production_activation='approved')))
    monkeypatch.setattr(project_db,'CONFIG',config)
    monkeypatch.setattr(project_db.psycopg2,'connect',lambda *a,**k:pytest.fail('Supabase must not be contacted'))
    monkeypatch.delenv('PROJECT_DB_BACKEND',raising=False)
    with pytest.raises(RuntimeError,match='not enabled'):project_db.connect('private-source')
    monkeypatch.setenv('PROJECT_DB_BACKEND','supabase')
    with pytest.raises(RuntimeError,match='explicit rollback'):project_db.connect('private-source')


def test_blocked_activation_rejects_all_connections_before_network(monkeypatch,tmp_path):
    import json
    config=tmp_path/'runtime.json'
    config.write_text(json.dumps(dict(backend='r2',namespace='project/v1',production_activation='blocked')))
    monkeypatch.setattr(project_db,'CONFIG',config)
    monkeypatch.setattr(project_db.psycopg2,'connect',lambda *a,**k:pytest.fail('No activation'))
    with pytest.raises(RuntimeError,match='activation is blocked'):project_db.connect('private-source')
