from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import yaml
from maintenance import project_r2_activate as activate
from test_project_checkpoint import objects


def test_state_claim_cannot_overwrite_another_cutover(objects):
    state=activate.State(objects);state.save(status='starting')
    state.save(status='drained')
    with pytest.raises(Exception):activate.State(objects).save(status='another owner')
    assert state.value['status']=='drained'


def test_plan_includes_automatic_database_and_newly_paired_recovery_workflows():
    root=Path(__file__).resolve().parents[1]
    rows=[dict(id=i,path=str(p.relative_to(root)),state='active') for i,p in
          enumerate(sorted((root/'.github/workflows').glob('*.yml')),1)]
    plan=activate.workflow_plan(root,rows)
    assert any(p['path'].endswith('paper_trial.yml') and p['resume_on_r2'] for p in plan)
    assert any(p['path'].endswith('sel_par_recovery.yml') and p['resume_on_r2'] for p in plan)
    assert not any(p['path'].endswith('project_r2_activate.yml') for p in plan)


def test_unpaired_manual_workflow_remains_paused(tmp_path):
    path=tmp_path/'.github/workflows/manual.yml';path.parent.mkdir(parents=True)
    path.write_text('on:\n  workflow_dispatch:\njobs:\n  read:\n    env:\n      SUPABASE_DB_URL: secret\n')
    assert activate.workflow_plan(tmp_path,[dict(id=1,path='.github/workflows/manual.yml',state='active')])==[
        dict(id=1,path='.github/workflows/manual.yml',resume_on_r2=False)]


def test_plan_rejects_unpaired_scheduled_source_writer(tmp_path):
    path=tmp_path/'.github/workflows/unsafe.yml';path.parent.mkdir(parents=True)
    path.write_text('on:\n  schedule: []\njobs:\n  write:\n    env:\n      SUPABASE_DB_URL: secret\n')
    with pytest.raises(ValueError,match='lacks R2 route'):
        activate.workflow_plan(tmp_path,[dict(id=1,path='.github/workflows/unsafe.yml',state='active')])


def test_removed_historical_workflows_are_drained_and_never_resumed_on_r2(tmp_path):
    plan=activate.workflow_plan(tmp_path,[dict(id=42,path='.github/workflows/removed.yml',state='active')])
    assert plan==[dict(id=42,path='.github/workflows/removed.yml',resume_on_r2=False,removed_file=True)]


def test_workflow_state_confirmation_polls_fresh_metadata(monkeypatch):
    api=object.__new__(activate.GitHub)
    api.call=MagicMock(side_effect=[None,{'state':'active'},{'state':'disabled_manually'}])
    sleep=MagicMock();monkeypatch.setattr(activate.time,'sleep',sleep)
    api.workflow(7,'disable')
    assert api.call.call_count==3 and sleep.call_count==1
    assert api.call.call_args.kwargs['headers']=={'Cache-Control':'no-cache'}


def test_dynamic_run_counts_may_change_but_static_catalogue_must_be_complete():
    api=object.__new__(activate.GitHub)
    api.call=MagicMock(return_value={'total_count':2,'workflow_runs':[{'id':1}]})
    assert api.pages('/actions/runs','workflow_runs',dynamic=True)==[{'id':1}]
    with pytest.raises(ValueError,match='Incomplete'):api.pages('/actions/runs','workflow_runs')


def test_drain_requires_two_empty_observations_and_only_cancels_unstarted_work(monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID','123')
    monkeypatch.setattr(activate.time,'sleep',lambda *a:None)
    api=MagicMock();api.pages.return_value=[]
    activate.drain(api,[{'id':7}])
    assert api.pages.call_count==10
    api.call.assert_not_called()


def test_resume_preserves_aborted_attempt_and_refuses_activation_ambiguity(objects):
    state=activate.State(objects)
    state.save(run_id='1',status='aborted_source_resumed',activation_started=False,r2_activated=False)
    resumed=activate.State(objects);resumed.resume_aborted('1',[])
    assert resumed.value['previous_attempt'] and resumed.value['receipt'] is None
    resumed.save(status='requires_reconciliation',activation_started=True)
    with pytest.raises(ValueError,match='cannot be resumed'):activate.State(objects).resume_aborted('1',[])


@pytest.mark.parametrize('bad_request',[{},dict(mode='execute',production_activation=False)])
def test_no_mutations_without_explicit_request(monkeypatch,bad_request):
    api=MagicMock();storage=MagicMock()
    with pytest.raises(ValueError,match='Explicit'):
        activate.execute(api,storage,'host=localhost dbname=project_r2_verify','dbname=postgres',bad_request)
    api.assert_not_called();api.workflow.assert_not_called();storage.client.put_object.assert_not_called()


@pytest.mark.parametrize('failure',[None,'capture','export','switch'])
def test_cutover_orders_freeze_verified_checkpoint_and_activation_without_split_brain(monkeypatch,failure):
    monkeypatch.setenv('GITHUB_REF','refs/heads/main');monkeypatch.setenv('GITHUB_SHA','main-sha')
    monkeypatch.setenv('GITHUB_RUN_ID','123')
    events=[];config=dict(backend='supabase',namespace='project/v1',checkpoint_reference=None,max_project_bytes=1000000)
    api=MagicMock();api.current_main.return_value='main-sha'
    current=[config]
    api.config.side_effect=lambda:(current[0],'blob')
    def switch(blob,value):
        events.append('activate')
        if failure=='switch':raise RuntimeError('publish failed')
        current[0]=value
    api.switch.side_effect=switch
    api.workflow.side_effect=lambda identity,action:events.append(action+str(identity))
    plan=[dict(id=1,path='production',resume_on_r2=True),dict(id=2,path='legacy',resume_on_r2=False)]
    monkeypatch.setattr(activate,'workflow_plan',lambda *a:plan)
    monkeypatch.setattr(activate,'drain',lambda *a:events.append('drained'))
    monkeypatch.setattr(activate,'State',lambda *a:SimpleNamespace(save=lambda **kw:events.append(kw.get('status','state'))))
    monkeypatch.setattr(activate,'inventory',lambda *a:[])
    monkeypatch.setattr(activate,'usage',lambda *a,**kw:dict(status='within_limit'))
    monkeypatch.setattr(activate,'absent',lambda *a:None)
    monkeypatch.setattr(activate,'R2Store',lambda *a:None)
    journal=SimpleNamespace(initialize=lambda *a:events.append('initialize'))
    monkeypatch.setattr(activate,'Journal',lambda *a:journal)
    monkeypatch.setattr(activate,'coordinated',lambda *a:nullcontext())
    ref={'_backtest_object':{'sha256':'a'*64}}
    def capture(*a):
        events.append('capture')
        if failure=='capture':raise ValueError('capture failed')
        return ref
    monkeypatch.setattr(activate,'capture',capture)
    monkeypatch.setattr(activate,'recover',lambda *a:dict(manifest=ref))
    monkeypatch.setattr(activate,'discard',lambda *a:events.append('discard'))
    source=MagicMock();source.cursor.return_value.__enter__.return_value.fetchone.return_value=('owned guard',)
    monkeypatch.setattr(activate.psycopg2,'connect',lambda *a,**kw:source)
    monkeypatch.setattr(activate,'freeze',lambda *a,**kw:events.append('freeze') or dict(token='receipt'))
    monkeypatch.setattr(activate,'unfreeze',lambda *a,**kw:events.append('unfreeze'))
    def export(*a,**kw):
        events.append('export')
        if failure=='export':raise ValueError('export failed')
        return dict(manifest=ref,tables={'items':{'rows':7}})
    monkeypatch.setattr(activate,'export_and_verify',export)
    worker=MagicMock();worker.cursor.return_value.__enter__.return_value.fetchone.return_value=(7,)
    monkeypatch.setattr(activate,'prepared',lambda *a:nullcontext(SimpleNamespace(connect=lambda:worker)))
    args=(api,MagicMock(),'host=localhost dbname=project_r2_verify','dbname=postgres',
          dict(mode='execute',production_activation=True))
    if failure:
        with pytest.raises((ValueError,RuntimeError)):activate.execute(*args)
        if failure=='capture':assert 'freeze' not in events
        if failure=='export':assert 'unfreeze' in events and 'activate' not in events
        if failure=='switch':assert 'unfreeze' not in events and 'enable1' not in events
    else:
        result=activate.execute(*args)
        assert result['status']=='r2_production_activated'
        assert events.index('drained')<events.index('capture')<events.index('freeze')<events.index('export')
        assert events.index('checkpoint_verified')<events.index('initialize')<events.index('activate')<events.index('enable1')
        assert 'enable2' not in events and 'unfreeze' not in events
        assert current[0]['backend']=='r2' and current[0]['production_activation']=='approved'


def test_production_workflow_is_main_only_explicit_and_never_uploads_private_state():
    path=Path(__file__).resolve().parents[1]/'.github/workflows/project_r2_activate.yml'
    value=yaml.load(path.read_text(),Loader=yaml.BaseLoader)
    assert value['permissions']=={'contents':'read'}
    assert value['jobs']['activate']['permissions']=={'contents':'write','actions':'write'}
    job=value['jobs']['activate'];assert job['if'].startswith("github.ref == 'refs/heads/main'")
    assert job['concurrency']['group']=='project-r2-writer'
    artifact=next(s for s in job['steps'] if s.get('uses','').startswith('actions/upload-artifact'))
    assert artifact['with']['path']=='results/project_r2_activation.json'
