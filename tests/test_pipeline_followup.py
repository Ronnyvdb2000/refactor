"""Explicit dispatch and the final-source-job completion race."""
from datetime import date, datetime, timezone
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from maintenance import pipeline_followup as followup
from maintenance import pipeline_control as control


def response(payload=None, status=200):
    value=BytesIO(json.dumps(payload).encode() if payload is not None else b'')
    value.status=status
    return value


def source(status='completed', conclusion='success'):
    return dict(id=42,run_attempt=1,path='.github/workflows/a.yml',head_branch='main',
                head_repository=dict(full_name='owner/repo'),event='workflow_dispatch',
                display_title='Pipeline source | 2026-12-21T20:00:00+00:00 | A',
                created_at='2026-12-21T20:01:00Z',status=status,conclusion=conclusion)


def test_source_requests_controller_with_exact_run_and_attempt(monkeypatch):
    opener=Mock(return_value=response(status=204))
    monkeypatch.setattr(followup,'urlopen',opener)
    result=followup.request_next('owner/repo','private-token',42,1)
    request=opener.call_args.args[0]
    assert request.method=='POST' and request.full_url.endswith('/pipeline_control.yml/dispatches')
    assert json.loads(request.data)==dict(ref='main',inputs=dict(action='next',
            completed_source_run_id='42',completed_source_attempt='1'))
    assert result['status']=='requested' and result['model_execution_verified'] is False
    assert 'private-token' not in json.dumps(result)


def test_uncertain_dispatch_is_not_repeated(monkeypatch):
    opener=Mock(side_effect=TimeoutError('connection interrupted'))
    monkeypatch.setattr(followup,'urlopen',opener)
    with pytest.raises(TimeoutError):followup.request_next('owner/repo','token',42,1)
    assert opener.call_count==1


def test_final_job_race_waits_before_planning_next_source(monkeypatch):
    opener=Mock(side_effect=[response(source('in_progress',None)),response(source())])
    monkeypatch.setattr(followup,'urlopen',opener)
    sleeps=[]
    completion=followup.wait_for_source('owner/repo','token',42,1,{'a.yml'},pause=sleeps.append)
    assert completion['status']=='source_completed' and sleeps==[10]
    config={'a.yml':['0 20 * * *'],'b.yml':['5 20 * * *']}
    now=datetime(2026,12,22,5,tzinfo=timezone.utc)
    active=source('in_progress',None)
    assert control.automatic_plan(config,[active],now)['dispatch']==[]
    # The real completed run is observed, not a synthetic success replacement.
    result=control.automatic_plan(config,[source()],now)
    assert result['dispatch']==['b.yml']
    assert result['dispatch_slot']=='2026-12-21T20:05:00+00:00'


@pytest.mark.parametrize('changes',[
    dict(id=43),dict(head_branch='feature'),
    dict(head_repository=dict(full_name='stranger/repo')),
    dict(path='.github/workflows/unmanaged.yml'),dict(event='pull_request'),
    dict(display_title='Manual experiment')])
def test_untrusted_or_changed_source_cannot_advance(monkeypatch,changes):
    monkeypatch.setattr(followup,'urlopen',Mock(return_value=response(dict(source(),**changes))))
    with pytest.raises(ValueError,match='Onvertrouwde'):
        followup.wait_for_source('owner/repo','token',42,1,{'a.yml'})


def test_wait_has_deadline_and_does_not_consume_active_source(monkeypatch):
    monkeypatch.setattr(followup,'urlopen',lambda *a,**k:response(source('in_progress',None)))
    elapsed=[0]
    def pause(seconds):elapsed[0]+=seconds
    with pytest.raises(RuntimeError,match='nog niet volledig afgerond'):
        followup.wait_for_source('owner/repo','token',42,1,{'a.yml'},clock=lambda:elapsed[0],pause=pause)
    assert elapsed[0]==240


@pytest.mark.parametrize('conclusion',['failure','cancelled','timed_out'])
def test_failure_is_a_completion_not_a_successful_release(monkeypatch,conclusion):
    monkeypatch.setattr(followup,'urlopen',Mock(return_value=response(source(conclusion=conclusion))))
    result=followup.wait_for_source('owner/repo','token',42,1,{'a.yml'})
    assert result['conclusion']==conclusion and result['release_verified'] is False


def test_all_managed_sources_have_one_isolated_followup_after_all_workers():
    config=json.loads(Path('config/pipeline_sources.json').read_text())
    assert len(config)==29
    for name in config:
        doc=yaml.load(Path('.github/workflows',name).read_text(),Loader=yaml.BaseLoader)
        jobs=doc['jobs']; job=jobs['pipeline-followup']
        assert set(job['needs'])==set(jobs)-{'pipeline-followup'}
        assert job['permissions']=={'contents':'read','actions':'write'}
        assert 'concurrency' not in job
        assert 'always()' in job['if'] and '!cancelled()' in job['if']
        assert "refs/heads/main" in job['if'] and "workflow_dispatch" in job['if']
        assert "inputs.pipeline_slot != ''" in job['if'] and "inputs.pipeline_recovery != ''" in job['if']
        text=json.dumps(job)
        assert 'secrets.' not in text and 'R2_' not in text and 'SUPABASE' not in text
        assert sum(s.get('run')=='python3 -m maintenance.pipeline_followup' for s in job['steps'])==1


def test_controller_completion_fence_precedes_planning_and_uses_string_inputs():
    doc=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    schema=doc['on']['workflow_dispatch']['inputs']
    for key in ('completed_source_run_id','completed_source_attempt'):
        assert schema[key]['type']=='string' and schema[key]['required']=='false'
    job=doc['jobs']['control']; steps=job['steps']
    wait=next(i for i,s in enumerate(steps) if s.get('run')=='python -m maintenance.pipeline_followup --wait')
    plan=next(i for i,s in enumerate(steps) if s.get('run')=='python -m maintenance.pipeline_control')
    assert wait<plan
    assert job['env']['PIPELINE_SOURCE_RUN_ID']=='${{ inputs.completed_source_run_id }}'
    assert job['env']['PIPELINE_SOURCE_ATTEMPT']=='${{ inputs.completed_source_attempt }}'


@pytest.mark.parametrize('run_id,attempt',[('',1),('-1',1),('42/evil',1),(42,0),(42,'2\n')])
def test_invalid_identity_never_calls_api(monkeypatch,run_id,attempt):
    opener=Mock();monkeypatch.setattr(followup,'urlopen',opener)
    with pytest.raises(ValueError):followup.request_next('owner/repo','token',run_id,attempt)
    opener.assert_not_called()


def test_failed_source_remains_a_feature_blockage_after_explicit_followup(monkeypatch):
    monkeypatch.delenv('GITHUB_SHA',raising=False)
    row=source(conclusion='failure')
    monkeypatch.setattr(followup,'urlopen',Mock(return_value=response(row)))
    observed=followup.wait_for_source('owner/repo','token',42,1,{'a.yml'})
    assert observed['conclusion']=='failure'
    result=control.automatic_plan({'a.yml':['0 20 * * *']},[row],
                                 datetime(2026,12,22,5,tzinfo=timezone.utc))
    assert control.FEATURE not in result['dispatch']
    assert result['feature_recovery']['state']=='blocked_sources'
    assert result['feature_recovery']['sources']['failed_sources'][0]['id']==42


def test_fence_failure_is_sent_to_the_existing_failure_notifier():
    doc=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    steps=doc['jobs']['control']['steps']
    fence=next(s for s in steps if s.get('id')=='source_fence')
    assert 'continue-on-error' not in fence
    notice=next(s for s in steps if s.get('name')=='Meld blokkades via Telegram')
    assert notice['if']=='always()'
    assert "steps.source_fence.outcome == 'failure'" in notice['env']['PIPELINE_OUTCOME']


@pytest.mark.parametrize('workflow,accepted', [('run_01beurssign.yml', True), ('a.yml', False)])
def test_resume_handoff_is_only_valid_for_checkpoint_source(monkeypatch, workflow, accepted):
    row=dict(source(), path='.github/workflows/'+workflow,
             display_title='Pipeline resume | 41 | BeursSignalen')
    monkeypatch.setattr(followup,'urlopen',Mock(return_value=response(row)))
    if accepted:
        result=followup.wait_for_source('owner/repo','token',42,1,{workflow})
        assert result['status']=='source_completed' and not result['release_verified']
    else:
        with pytest.raises(ValueError):
            followup.wait_for_source('owner/repo','token',42,1,{workflow})


@pytest.mark.parametrize('conclusion',['success','failure','cancelled'])
def test_older_followup_observes_latest_attempt_without_inventing_success(monkeypatch,conclusion):
    row=dict(source(conclusion=conclusion), run_attempt=3)
    monkeypatch.setattr(followup,'urlopen',Mock(return_value=response(row)))
    result=followup.wait_for_source('owner/repo','token',42,2,{'a.yml'})
    assert result['requested_source_attempt']=='2'
    assert result['source_run_attempt']=='3' and result['superseded'] is True
    assert result['conclusion']==conclusion and result['release_verified'] is False


def test_superseded_followup_waits_for_newest_attempt_to_finish(monkeypatch):
    opener=Mock(side_effect=[response(dict(source('in_progress',None),run_attempt=2)),
                            response(dict(source(conclusion='failure'),run_attempt=3))])
    monkeypatch.setattr(followup,'urlopen',opener)
    pauses=[]
    result=followup.wait_for_source('owner/repo','token',42,1,{'a.yml'},pause=pauses.append)
    assert pauses==[10] and result['source_run_attempt']=='3'
    assert result['conclusion']=='failure' and result['release_verified'] is False


@pytest.mark.parametrize('actual',[0,True,'3',None])
def test_malformed_attempt_never_advances(monkeypatch,actual):
    monkeypatch.setattr(followup,'urlopen',Mock(return_value=response(dict(source(),run_attempt=actual))))
    with pytest.raises(ValueError):
        followup.wait_for_source('owner/repo','token',42,1,{'a.yml'})


def test_source_attempt_older_than_requested_is_rejected(monkeypatch):
    monkeypatch.setattr(followup,'urlopen',Mock(return_value=response(source())))
    with pytest.raises(ValueError):
        followup.wait_for_source('owner/repo','token',42,2,{'a.yml'})


@pytest.mark.parametrize('error',[ValueError('untrusted'),RuntimeError('timeout')])
def test_rejected_fence_is_marked_read_only_without_dispatch(monkeypatch,tmp_path,error):
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REF='refs/heads/main',GITHUB_REPOSITORY='owner/repo',
            GH_TOKEN='unused',PIPELINE_ACTION='next',PIPELINE_DATE='',PIPELINE_SOURCE_RUN_ID='42',
            PIPELINE_SOURCE_ATTEMPT='1',GITHUB_OUTPUT=str(tmp_path/'output')).items():
        monkeypatch.setenv(key,value)
    monkeypatch.setattr(followup,'wait_for_source',Mock(side_effect=error))
    post=Mock();monkeypatch.setattr(followup,'request_next',post)
    monkeypatch.setattr('sys.argv',['pipeline_followup','--wait'])
    with pytest.raises(type(error)):
        followup.main()
    post.assert_not_called()
    assert Path('output').read_text()=='read_only_failure=true\n'
    report=json.loads(Path('results/pipeline_followup.json').read_text())
    assert report['status']=='source_fence_failed' and report['submitted']==[]


def test_uncertain_source_post_is_never_marked_read_only(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REF='refs/heads/main',GITHUB_REPOSITORY='owner/repo',
            GH_TOKEN='unused',GITHUB_RUN_ID='42',GITHUB_RUN_ATTEMPT='1',
            GITHUB_OUTPUT=str(tmp_path/'output')).items():monkeypatch.setenv(key,value)
    monkeypatch.setattr(followup,'request_next',Mock(side_effect=TimeoutError('uncertain')))
    monkeypatch.setattr('sys.argv',['pipeline_followup'])
    with pytest.raises(TimeoutError):followup.main()
    assert not Path('output').exists()
