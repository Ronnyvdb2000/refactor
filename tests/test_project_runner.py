import os
import sys
import pytest
from maintenance.project_r2_run import execute


@pytest.mark.parametrize('exit_code',[None,0])
def test_runner_normal_exit_still_reaches_runtime_finalization(monkeypatch,exit_code):
    monkeypatch.setenv('SUPABASE_DB_URL','private-source')
    original = sys.argv
    def run(module,**kwargs):
        assert module == 'maintenance.worker'
        assert os.environ['SUPABASE_DB_URL'] == 'local-only'
        assert sys.argv == ['maintenance.worker','full']
        raise SystemExit(exit_code)
    monkeypatch.setattr('maintenance.project_r2_run.runpy.run_module',run)
    execute('maintenance.worker',['full'],'local-only')
    assert os.environ['SUPABASE_DB_URL'] == 'private-source'
    assert sys.argv is original


def test_runner_error_restores_environment_and_propagates_failure(monkeypatch):
    monkeypatch.delenv('SUPABASE_DB_URL',raising=False)
    def run(*args,**kwargs):raise SystemExit(2)
    monkeypatch.setattr('maintenance.project_r2_run.runpy.run_module',run)
    with pytest.raises(SystemExit) as error:
        execute('maintenance.worker',[],'local-only')
    assert error.value.code == 2
    assert 'SUPABASE_DB_URL' not in os.environ
