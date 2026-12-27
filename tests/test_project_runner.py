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
    assert job['if']=="github.ref == 'refs/heads/main' && inputs.mode != 'plan'"
    assert job['concurrency']['group']=='project-r2-writer'
    assert 'SUPABASE_DB_URL' not in json.dumps(job)
    assert any('--compact-now' in step.get('run','') for step in job['steps'])


@pytest.mark.parametrize('changes,seconds,expected', [
    (99999,119.9,[]), (100000,1,['recovery_changes']),
    (1,120,['recovery_seconds']), (149115,551.2,['recovery_changes','recovery_seconds']),
])
def test_few_large_transactions_trigger_checkpoint(changes,seconds,expected):
    from maintenance.project_r2_run import checkpoint_reasons
    head=dict(sequence=2,checkpoint='a'*64)
    metrics=dict(status='completed',checkpoint='a'*64,changes=changes,seconds=seconds)
    assert checkpoint_reasons(head,metrics,threshold=1000,recovery_limits=dict(
        compact_after_recovery_changes=100000,compact_after_recovery_seconds=120))==expected


@pytest.mark.parametrize('changes', [dict(status='failed'),dict(checkpoint='b'*64)])
def test_unverified_or_different_recovery_cannot_trigger_checkpoint(changes):
    from maintenance.project_r2_run import checkpoint_reasons
    metrics=dict(status='completed',checkpoint='a'*64,changes=200000,seconds=999)
    metrics.update(changes)
    assert checkpoint_reasons(dict(sequence=2,checkpoint='a'*64),metrics,threshold=1000,
        recovery_limits=dict(compact_after_recovery_changes=100000,compact_after_recovery_seconds=120))==[]


def test_empty_journal_and_disabled_recovery_limits_do_not_compact():
    from maintenance.project_r2_run import checkpoint_reasons
    metrics=dict(status='completed',checkpoint='a'*64,changes=200000,seconds=999)
    assert checkpoint_reasons(dict(sequence=0,checkpoint='a'*64),metrics,threshold=1000,
        recovery_limits=dict(compact_after_recovery_seconds=120))==[]
    assert checkpoint_reasons(dict(sequence=1,checkpoint='a'*64),metrics,threshold=1000)==[]


@pytest.mark.parametrize('value', [True,-1,1.5,'120'])
def test_recovery_checkpoint_limits_reject_bad_config(value):
    from maintenance.project_r2_run import checkpoint_limits
    with pytest.raises(ValueError):
        checkpoint_limits(dict(compact_after_recovery_seconds=value))


@pytest.mark.parametrize('published', [False, True])
def test_recovery_trigger_reaches_verified_compaction(monkeypatch,tmp_path,published):
    from maintenance import project_r2_run as runner
    from unittest.mock import MagicMock
    from common import project_compaction
    monkeypatch.chdir(tmp_path)
    runtime=MagicMock()
    runtime.recovery_metrics=dict(status='completed',checkpoint='a'*64,changes=149115,seconds=551.2)
    journal=MagicMock();journal.read.return_value=({'sequence':2,'checkpoint':'a'*64},'etag')
    journal.publication_metrics = None
    if published:
        runtime.recovery_metrics.update(changes=14, seconds=5)
        journal.publication_metrics = dict(status='confirmed', checkpoint='a'*64, changes=99986)
    reference={MARKER:dict(sha256='a'*64)}
    compact=MagicMock(return_value=dict(status='compacted_verified'))
    monkeypatch.setattr(project_compaction,'compact',compact)
    runner.checkpoint_if_due(runtime,'local',journal,reference,'store',threshold=1000,
                            recovery_limits=dict(compact_after_recovery_seconds=120, compact_after_recovery_changes=100000 if published else 0))
    runtime.close.assert_called_once()
    compact.assert_called_once_with('local',journal,runtime.lease,reference,'store')
    import json
    from pathlib import Path
    assert json.loads(Path('results/project_r2_compaction.json').read_text())['reasons']==(['journal_changes'] if published else ['recovery_seconds'])


def test_newly_published_rows_trigger_checkpoint_before_next_restore():
    from maintenance.project_r2_run import checkpoint_reasons
    head = dict(sequence=83, checkpoint='a'*64)
    recovered = dict(status='completed', checkpoint='a'*64, changes=14, seconds=5)
    published = dict(status='confirmed', checkpoint='a'*64, changes=99986)
    limits = dict(compact_after_recovery_changes=100000)
    assert checkpoint_reasons(head, recovered, threshold=1000, recovery_limits=limits,
                              publication_metrics=published) == ['journal_changes']
    for invalid in [dict(published, checkpoint='b'*64), dict(published, status='failed'),
                    dict(published, changes=99985)]:
        assert checkpoint_reasons(head, recovered, threshold=1000, recovery_limits=limits,
                                  publication_metrics=invalid) == []


@pytest.mark.parametrize('required,feature_fails', [('1',False),('1',True),('0',False),(None,False)])
def test_required_feature_gate_precedes_all_r2_storage_access(monkeypatch,tmp_path,required,feature_fails):
    import json
    from maintenance import project_r2_run as runner, feature_preflight
    config=tmp_path/'runtime.json'
    config.write_text(json.dumps(dict(backend='r2',namespace='project/v1')))
    monkeypatch.setattr(sys,'argv',['runner','--config',str(config),'--module','maintenance.worker'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    if required is None:
        monkeypatch.delenv('FEATURE_BUILD_REQUIRED',raising=False)
    else:
        monkeypatch.setenv('FEATURE_BUILD_REQUIRED',required)
    monkeypatch.setattr(runner,'backend',lambda config:'r2')
    calls=[]
    def preflight():
        calls.append('feature')
        if feature_fails:raise ValueError('Featurebouw niet geslaagd')
    def storage():
        calls.append('storage')
        raise LookupError('reached storage boundary')
    monkeypatch.setattr(feature_preflight,'main',preflight)
    monkeypatch.setattr(runner,'store',storage)
    with pytest.raises(ValueError if feature_fails else LookupError):
        runner.main()
    assert calls==(['feature'] if feature_fails else
                   ['feature','storage'] if required=='1' else ['storage'])


def test_inspection_reports_due_checkpoint_without_extending_writer(monkeypatch, tmp_path):
    import json
    from unittest.mock import MagicMock
    from maintenance.project_r2_run import checkpoint_if_due
    from common import project_compaction
    monkeypatch.chdir(tmp_path)
    runtime = MagicMock()
    runtime.recovery_metrics = dict(status='completed', checkpoint='a'*64, changes=150000, seconds=130)
    journal = MagicMock()
    journal.read.return_value = (dict(sequence=2, checkpoint='a'*64), 'etag')
    journal.publication_metrics = None
    compact = MagicMock()
    monkeypatch.setattr(project_compaction, 'compact', compact)
    checkpoint_if_due(runtime, 'local', journal, None, None, threshold=1000,
                      recovery_limits=dict(compact_after_recovery_changes=100000), plan_only=True)
    compact.assert_not_called()
    runtime.close.assert_not_called()
    from pathlib import Path
    plan = json.loads(Path('results/project_r2_checkpoint_plan.json').read_text())
    assert plan['status'] == 'due'
    assert plan['reasons'] == ['recovery_changes']


def test_time_trigger_waits_for_meaningful_chain_but_volume_and_manual_remain():
    from maintenance.project_r2_run import checkpoint_reasons
    head = dict(sequence=2, checkpoint='a'*64)
    metrics = dict(status='completed', checkpoint='a'*64, seconds=200, changes=10)
    limits = dict(compact_after_recovery_seconds=120, compact_min_transactions_for_time=100)
    assert checkpoint_reasons(head, metrics, threshold=1000, recovery_limits=limits) == []
    assert checkpoint_reasons({**head, 'sequence':100}, metrics, threshold=1000, recovery_limits=limits) == ['recovery_seconds']
    assert checkpoint_reasons(head, metrics, threshold=1000, recovery_limits=limits, force=True) == ['manual']
    assert 'transactions' in checkpoint_reasons({**head, 'sequence':1000}, metrics, threshold=1000, recovery_limits=limits)
