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


@pytest.mark.parametrize('error', [ValueError('coverage'), SystemExit('incomplete')])
def test_logical_failure_checkpoints_committed_progress_but_remains_failure(monkeypatch,error):
    from maintenance import project_r2_run as runner
    from types import SimpleNamespace
    calls=[]
    def fail(*args): raise error
    monkeypatch.setattr(runner,'execute',fail)
    monkeypatch.setattr(runner,'checkpoint_if_due',lambda *a,**kw:calls.append(kw))
    with pytest.raises(type(error)) as raised:
        runner.execute_with_checkpoint(SimpleNamespace(dsn='local'),'maintenance.worker',[],
                                       'local',None,None,None,threshold=1000)
    assert raised.value is error
    assert calls == [dict(threshold=1000,force=False)]


def test_no_checkpoint_after_storage_failure_or_cancellation(monkeypatch):
    from maintenance import project_r2_run as runner
    from common.project_commit import DurabilityFailure
    from common.project_lease import LeaseLost
    from common.project_recovery import RecoveryFailure
    from types import SimpleNamespace
    monkeypatch.setattr(runner,'checkpoint_if_due',lambda *a,**kw:pytest.fail('must not compact'))
    for error in (DurabilityFailure(),LeaseLost(),RecoveryFailure(),KeyboardInterrupt(),
                  SystemExit(130),SystemExit(137),SystemExit(143)):
        def fail(*args): raise error
        monkeypatch.setattr(runner,'execute',fail)
        with pytest.raises(type(error)):
            runner.execute_with_checkpoint(SimpleNamespace(dsn='local'),'maintenance.worker',[],
                                           'local',None,None,None,threshold=1000,force=True)


def test_short_journal_does_not_close_or_checkpoint_runtime():
    from unittest.mock import MagicMock
    from maintenance.project_r2_run import checkpoint_if_due
    journal=MagicMock();journal.read.return_value=({'sequence':999},'etag')
    runtime=MagicMock()
    checkpoint_if_due(runtime,'unused',journal,None,None,threshold=1000)
    runtime.close.assert_not_called()


def test_production_compaction_budget_and_manual_workflow():
    import json,yaml
    from pathlib import Path
    assert json.loads(Path('config/project_runtime.json').read_text())['compact_after_transactions']==1000
    workflow=yaml.load(Path('.github/workflows/project_r2_checkpoint.yml').read_text(),Loader=yaml.BaseLoader)
    assert set(workflow['on'])=={'workflow_dispatch'}
    job=workflow['jobs']['checkpoint-r2']
    assert job['if']=="github.ref == 'refs/heads/main'"
    assert job['concurrency']['group']=='project-r2-writer'
    assert 'SUPABASE_DB_URL' not in json.dumps(job)
    assert any('--compact-now' in step.get('run','') for step in job['steps'])
