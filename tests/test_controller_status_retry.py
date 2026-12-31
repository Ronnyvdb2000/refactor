"""Interrupted status bodies must neither duplicate commands nor latch planning."""
from datetime import date, datetime, timezone
from http.client import IncompleteRead
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import Request

import pytest
import yaml

from maintenance import github_status as status
from maintenance import pipeline_control as control
from maintenance import refresh_sel_par as refresh
from maintenance import pipeline_followup as followup


def response(payload):
    return BytesIO(json.dumps(payload).encode())


class Interrupted(BytesIO):
    def read(self, *args):
        raise IncompleteRead(b'{"workflow_runs": [', 54440)


def test_complete_body_is_retried_and_closed():
    partial=Interrupted()
    opener=Mock(side_effect=[partial,response({'workflow_runs':[{'id':42}]})])
    sleeps=[]
    result=status.read_json(Request('https://api.github.com/test'),opener=opener,pause=sleeps.append)
    assert result=={'workflow_runs':[{'id':42}]}
    assert partial.closed and opener.call_count==2 and sleeps==[1]


@pytest.mark.parametrize('error',[TimeoutError('secret'),IncompleteRead(b'secret',1)])
def test_exhaustion_is_bounded_and_does_not_expose_exception(error):
    opener=Mock(side_effect=error);sleeps=[]
    with pytest.raises(status.StatusReadUnavailable,match='drie pogingen') as raised:
        status.read_json(Request('https://api.github.com/test'),opener=opener,pause=sleeps.append)
    assert opener.call_count==3 and sleeps==[1,2]
    assert 'secret' not in str(raised.value)


@pytest.mark.parametrize('code',[429,500,502,503,504])
def test_transient_http_error_retries(code):
    error=HTTPError('https://api.github.com/test',code,'temporary',{},BytesIO())
    opener=Mock(side_effect=[error,response({'ok':True})])
    assert status.read_json(Request(error.url),opener=opener,pause=lambda _:None)=={'ok':True}
    assert error.fp.closed


def test_authentication_error_is_not_retried():
    opener=Mock(side_effect=HTTPError('https://api.github.com/test',403,'forbidden',{},BytesIO()))
    with pytest.raises(HTTPError):
        status.read_json(Request('https://api.github.com/test'),opener=opener,pause=lambda _:None)
    assert opener.call_count==1


def test_retry_helper_cannot_repeat_a_post():
    opener=Mock()
    with pytest.raises(ValueError,match='GET'):
        status.read_json(Request('https://api.github.com/test',data=b'{}'),opener=opener)
    opener.assert_not_called()


def test_failed_second_page_does_not_duplicate_first_page(monkeypatch):
    first=[{'id':i} for i in range(100)]
    requests=[];second=0
    def open_page(request,**kwargs):
        nonlocal second
        requests.append(request.full_url)
        if request.full_url.endswith('&page=1'):return response({'workflow_runs':first})
        second+=1
        return Interrupted() if second==1 else response({'workflow_runs':[{'id':100}]})
    monkeypatch.setattr(refresh,'urlopen',open_page)
    monkeypatch.setattr(status.time,'sleep',lambda _:None)
    rows=refresh.get_runs('owner/repo','unused',date(2026,12,28))
    assert [r['id'] for r in rows]==list(range(101))
    assert len(requests)==3 and requests[1]==requests[2]


def test_old_queue_body_uses_the_same_retry(monkeypatch):
    monkeypatch.setattr(control,'get_runs',lambda *args:[])
    old={'id':42,'path':'.github/workflows/a.yml','status':'queued'}
    opener=Mock(side_effect=[Interrupted(),response({'workflow_runs':[old]}),
                            *[response({'workflow_runs':[]}) for _ in range(4)]])
    monkeypatch.setattr(control,'urlopen',opener)
    monkeypatch.setattr(status.time,'sleep',lambda _:None)
    assert control.snapshot('owner/repo','unused',date(2026,12,28),True)==[old]
    assert opener.call_count==6


def controller_run(ident=42,created='2026-12-29T02:58:49Z'):
    return dict(id=ident,run_attempt=1,path='.github/workflows/pipeline_control.yml',
                head_branch='main',head_repository={'full_name':'owner/repo'},head_sha='a'*40,
                status='completed',conclusion='failure',created_at=created)


def job_proof():
    return dict(total_count=1,jobs=[dict(name='control',run_id=42,run_attempt=1,head_sha='a'*40,
        status='completed',conclusion='failure',steps=[
            dict(name=control.CONTROL_STEP,conclusion='failure'),
            dict(name=control.READ_FAILURE_STEP,conclusion='failure')])])


@pytest.mark.parametrize('failed_step',[control.CONTROL_STEP,control.SOURCE_FENCE_STEP])
def test_only_trusted_exact_attempt_can_authorize_recovery(monkeypatch,failed_step):
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GH_TOKEN','unused')
    proof=job_proof();proof['jobs'][0]['steps'][0]['name']=failed_step
    opener=Mock(return_value=response(proof));monkeypatch.setattr(control,'urlopen',opener)
    assert control.read_only_controller_failure(controller_run()) is True
    assert '/runs/42/attempts/1/jobs?' in opener.call_args.args[0].full_url


@pytest.mark.parametrize('change',['attempt','sha','missing_marker','extra_failure','incomplete_jobs','foreign_repo'])
def test_missing_or_conflicting_proof_keeps_failure_blocked(monkeypatch,change):
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GH_TOKEN','unused')
    proof=job_proof();row=controller_run();job=proof['jobs'][0]
    if change=='attempt':job['run_attempt']=2
    if change=='sha':job['head_sha']='b'*40
    if change=='missing_marker':job['steps'].pop()
    if change=='extra_failure':job['steps'].append(dict(name='Upload evidence',conclusion='failure'))
    if change=='incomplete_jobs':proof['total_count']=2
    if change=='foreign_repo':row['head_repository']['full_name']='stranger/repo'
    monkeypatch.setattr(control,'urlopen',Mock(return_value=response(proof)))
    assert control.read_only_controller_failure(row) is False


def test_proven_read_failure_recovers_but_cannot_hide_older_uncertain_command(monkeypatch):
    now=datetime(2026,12,29,6,tzinfo=timezone.utc)
    newer=controller_run()
    monkeypatch.setattr(control,'read_only_controller_failure',lambda row:row['id']==42)
    result=control.automatic_plan({'a.yml':['0 6 * * *']},[newer],now)
    assert result['dispatch']==['a.yml'] and result['recovered_status_reads']==[42]
    older=controller_run(41,'2026-12-29T02:00:00Z')
    result=control.automatic_plan({'a.yml':['0 6 * * *']},[newer,older],now)
    assert result['blocked'] and result['dispatch']==[]
    older['conclusion']='success'
    assert not control.controller_barrier([newer,older],now)[0]


def test_restart_uses_same_read_failure_proof(monkeypatch):
    now=datetime(2026,12,29,6,tzinfo=timezone.utc)
    monkeypatch.setattr(control,'read_only_controller_failure',lambda row:True)
    intent=dict(day=now.date(),started='2026-12-29T01:00:00Z',request_id=40)
    result=control.restart_plan({'a.yml':['0 6 * * *']},[controller_run()],now,intent)
    assert result['dispatch']==['a.yml'] and result['recovered_status_reads']==[42]


@pytest.mark.parametrize('stage',['initial_read','queue_recheck','post'])
def test_marker_is_written_only_before_any_command(monkeypatch,tmp_path,stage):
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REF='refs/heads/main',GITHUB_REPOSITORY='owner/repo',
            GH_TOKEN='unused',PIPELINE_ACTION='next',GITHUB_OUTPUT=str(tmp_path/'output'),
            GITHUB_STEP_SUMMARY=str(tmp_path/'summary')).items():monkeypatch.setenv(key,value)
    monkeypatch.setattr(control,'sources',lambda:{})
    snapshots=Mock(side_effect=[status.StatusReadUnavailable()] if stage=='initial_read' else
                   [[],status.StatusReadUnavailable()] if stage=='queue_recheck' else [[],[]])
    monkeypatch.setattr(control,'snapshot',snapshots)
    monkeypatch.setattr(control,'automatic_plan',lambda *a:dict(
        source_status={'missing':[],'active':[],'failed_sources':[]},source_workflows=[],
        dispatch=['a.yml'],reason='test',release_verified=False))
    command=Mock(side_effect=status.StatusReadUnavailable())
    monkeypatch.setattr(control,'dispatch',command)
    with pytest.raises(status.StatusReadUnavailable):control.main()
    report=json.loads(Path('results/pipeline_control.json').read_text())
    if stage=='post':
        assert report['status']=='failed_or_uncertain' and report['pending_dispatch']=='a.yml'
        assert not Path('output').exists()
        assert command.call_count==1
    else:
        assert report['status']=='status_read_failed' and report['submitted']==[]
        assert Path('output').read_text()=='read_only_failure=true\n'
        command.assert_not_called()


def test_workflow_marker_requires_actual_read_only_output():
    doc=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    marker=next(step for step in doc['jobs']['control']['steps'] if step.get('name')==control.READ_FAILURE_STEP)
    assert marker['run']=='exit 1'
    assert "steps.pipeline.outcome == 'failure'" in marker['if']
    assert "steps.pipeline.outputs.read_only_failure == 'true'" in marker['if']
    assert "steps.source_fence.outcome == 'failure'" in marker['if']
    assert "steps.source_fence.outputs.read_only_failure == 'true'" in marker['if']


def test_source_fence_read_exhaustion_can_be_proven_safe(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REF='refs/heads/main',GITHUB_REPOSITORY='owner/repo',
            GH_TOKEN='unused',PIPELINE_ACTION='next',PIPELINE_SOURCE_RUN_ID='42',
            PIPELINE_SOURCE_ATTEMPT='1',GITHUB_OUTPUT=str(tmp_path/'output')).items():
        monkeypatch.setenv(key,value)
    monkeypatch.setattr(followup,'wait_for_source',Mock(side_effect=status.StatusReadUnavailable()))
    monkeypatch.setattr('sys.argv',['pipeline_followup','--wait'])
    with pytest.raises(status.StatusReadUnavailable):followup.main()
    assert Path('output').read_text()=='read_only_failure=true\n'
    assert json.loads(Path('results/pipeline_followup.json').read_text())['status']=='status_read_failed'


@pytest.mark.parametrize('planning',['skipped','success','failure',None])
def test_legacy_fence_failure_is_safe_only_when_planning_was_skipped(monkeypatch,planning):
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GH_TOKEN','unused')
    proof=job_proof();proof['jobs'][0]['id']=77
    monkeypatch.setattr(control,'reviewed_controller_failures',lambda:[dict(
        run_id=42,run_attempt=1,head_sha='a'*40,job_id=77,reason='reviewed_fence_before_planning')])
    proof['jobs'][0]['steps']=[dict(name=control.SOURCE_FENCE_STEP,conclusion='failure')]
    if planning is not None:
        proof['jobs'][0]['steps'].append(dict(name=control.CONTROL_STEP,conclusion=planning))
    monkeypatch.setattr(control,'urlopen',Mock(return_value=response(proof)))
    assert control.read_only_controller_failure(controller_run()) is (planning=='skipped')


@pytest.mark.parametrize('change',[None,'run','attempt','sha','job','extra_failure'])
def test_review_receipt_only_recovers_exact_precommand_failure(monkeypatch,change):
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GH_TOKEN','unused')
    proof=job_proof();proof['jobs'][0]['id']=77;proof['jobs'][0]['steps'].pop()
    receipt=dict(run_id=42,run_attempt=1,head_sha='a'*40,job_id=77,
                 reason='reviewed_blocked_before_dispatch')
    if change=='run':receipt['run_id']=43
    if change=='attempt':receipt['run_attempt']=2
    if change=='sha':receipt['head_sha']='b'*40
    if change=='job':receipt['job_id']=78
    if change=='extra_failure':proof['jobs'][0]['steps'].append(dict(name='Upload evidence',conclusion='failure'))
    monkeypatch.setattr(control,'reviewed_controller_failures',lambda:[receipt])
    monkeypatch.setattr(control,'urlopen',Mock(return_value=response(proof)))
    assert control.read_only_controller_failure(controller_run()) is (change is None)


def test_unreviewed_legacy_fence_does_not_clear_barrier(monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GH_TOKEN','unused')
    proof=job_proof()
    proof['jobs'][0]['steps']=[dict(name=control.SOURCE_FENCE_STEP,conclusion='failure'),
                              dict(name=control.CONTROL_STEP,conclusion='skipped')]
    monkeypatch.setattr(control,'urlopen',Mock(return_value=response(proof)))
    assert control.read_only_controller_failure(controller_run()) is False
