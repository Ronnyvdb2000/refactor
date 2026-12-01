import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from common.project_db import runtime_session,connect
from common.project_process import run


def test_supabase_keeps_subprocess_contract(monkeypatch):
    monkeypatch.delenv('PROJECT_DB_BACKEND',raising=False)
    seen=[]
    monkeypatch.setattr(subprocess,'run',lambda command,**kwargs:seen.append((command,kwargs)) or 'result')
    assert run(['python','worker.py'],check=True)=='result'
    assert seen==[(['python','worker.py'],dict(check=True))]


def test_unprepared_r2_never_starts_a_child(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setattr(subprocess,'run',lambda *a,**k:pytest.fail('No child may lose the runtime'))
    with pytest.raises(RuntimeError,match='prepared runtime'):
        run([sys.executable,'-m','meta_models.a_par_model'])


def test_prepared_model_uses_same_runtime_and_restores_environment_and_arguments(monkeypatch):
    from maintenance import project_r2_run
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setenv('SUPABASE_DB_URL','old-logical-url')
    previous=sys.argv
    seen=[]
    runtime=SimpleNamespace(dsn='local-prepared-dsn',connect=lambda **kwargs:seen.append(kwargs) or 'same-runtime')
    def worker(module,**kwargs):
        assert module=='meta_models.a_par_model'
        assert os.environ['SUPABASE_DB_URL']==runtime.dsn
        assert sys.argv==[module,'--geen-notify']
        assert connect(connect_timeout=20)=='same-runtime'
    monkeypatch.setattr(project_r2_run.runpy,'run_module',worker)
    with runtime_session(runtime):
        assert run([sys.executable,'-m','meta_models.a_par_model','--geen-notify']).returncode==0
    assert sys.argv is previous and os.environ['SUPABASE_DB_URL']=='old-logical-url'
    assert seen==[dict(connect_timeout=20)]


def test_nonzero_exit_is_not_marked_success_and_shell_commands_are_rejected(monkeypatch):
    from maintenance import project_r2_run
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    def failed(*args,**kwargs):raise SystemExit(7)
    monkeypatch.setattr(project_r2_run.runpy,'run_module',failed)
    with runtime_session(SimpleNamespace(dsn='local')):
        command=[sys.executable,'-m','models.worker']
        assert run(command).returncode==7
        with pytest.raises(subprocess.CalledProcessError):run(command,check=True)
        with pytest.raises(ValueError):run(['bash','-c','python worker.py'])


def test_native_nested_model_commit_survives_prepared_runtime_restart(native,monkeypatch):
    from common import project_checkpoint as checkpoint
    from common.backtest_storage import R2Store,MARKER
    from common.project_journal import Journal
    from common.project_runtime import prepared
    from maintenance import project_r2_run
    from test_project_runtime import FilesS3,clear_runner
    source_dsn,local_dsn=native
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    proof=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(proof['manifest'][MARKER]['sha256'],proof['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    def worker(*args,**kwargs):
        with connect() as connection:
            with connection.cursor() as cur:cur.execute('UPDATE parent SET precise=13 WHERE id=1')
    monkeypatch.setattr(project_r2_run.runpy,'run_module',worker)
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,proof['manifest'],objects):
        assert run([sys.executable,'-m','models.worker']).returncode==0
    assert journal.read()[0]['sequence']==1
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,proof['manifest'],objects) as runtime:
        with runtime.connect() as connection:
            with connection.cursor() as cur:
                cur.execute('SELECT precise FROM parent WHERE id=1')
                assert cur.fetchone()[0]==13


from test_project_checkpoint import native
