import os
import sys
import pytest
from maintenance.project_r2_run import execute,checkpoint_reference
from common.backtest_storage import MARKER


def test_head_checkpoint_supersedes_stale_bootstrap_config_after_compaction():
    old = {MARKER:dict(sha256='a'*64)}
    new = {MARKER:dict(sha256='b'*64)}
    result = checkpoint_reference(dict(checkpoint_reference=old),
        dict(checkpoint='b'*64,checkpoint_reference=new))
    assert result == new
    result[MARKER]['bucket'] = 'runner-only'
    assert 'bucket' not in new[MARKER]  # Config/head inputs remain immutable.


def test_legacy_head_accepts_only_matching_bootstrap_reference():
    reference = {MARKER:dict(sha256='a'*64)}
    assert checkpoint_reference(dict(checkpoint_reference=reference),dict(checkpoint='a'*64)) == reference
    for config in ({},dict(checkpoint_reference=reference)):
        with pytest.raises(ValueError,match='matching'):
            checkpoint_reference(config,dict(checkpoint='b'*64))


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
