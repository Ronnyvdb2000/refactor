"""A controller may resume only an unpublished, cooled-down exact source cycle."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from unittest.mock import Mock

import pytest

from maintenance import hoogland_resume_plan as resume
from maintenance import pipeline_control as control
from maintenance import project_r2_source_preflight as preflight

SLOT = datetime(2026, 12, 22, 19, 55, tzinfo=timezone.utc)
NOW = SLOT.replace(hour=21, minute=30)
UNTIL = SLOT + timedelta(days=1)
CONFIG = {resume.WORKFLOW: ['55 19 * * 1-5'], 'next.yml': ['0 20 * * 1-5']}


def row(ident=42, **changes):
    value = dict(id=ident, head_branch='main', head_sha='code',
        head_repository=dict(full_name='owner/repo'),
        path='.github/workflows/'+resume.WORKFLOW, event='workflow_dispatch',
        created_at='2026-12-22T19:16:00Z', updated_at='2026-12-22T20:20:00Z',
        status='completed', conclusion='failure', run_attempt=1,
        display_title='Pipeline source | '+SLOT.isoformat()+' | Hoogland')
    value.update(changes)
    return value


def response(data):
    return BytesIO(json.dumps(data).encode())


def api(*, published=False, expired=False, artifact=True, truncated=False):
    jobs = [dict(name=name, status='completed', conclusion=conclusion)
        for name, conclusion in [('prepare-source-r2', 'failure'),
            ('bot-01hoogl-r2', 'success' if published else 'skipped'),
            ('report-source-r2', 'skipped'), ('bot-01hoogl', 'skipped')]]
    artifacts = [dict(name='source-hoogl-resume-42-1', expired=expired)] if artifact else []
    return Mock(side_effect=[response(row()),response(dict(total_count=4,jobs=jobs)),
        response(dict(total_count=len(artifacts)+int(truncated),artifacts=artifacts))])


@pytest.fixture(autouse=True)
def identity(monkeypatch):
    for key, value in dict(GITHUB_REPOSITORY='owner/repo', GH_TOKEN='offline-token',
            GITHUB_SHA='code', GITHUB_RUN_ID='99', GITHUB_RUN_ATTEMPT='1').items():
        monkeypatch.setenv(key, value)


def plan(rows=None, *, source=None, now=NOW, opener=None):
    source = source or row()
    return resume.plan(rows or [source], source, SLOT, UNTIL, now, control.policy(),
                       'owner/repo','offline-token','code',opener=opener or api())


def test_verified_checkpoint_gets_a_new_bounded_dispatch():
    opener = api()
    result = plan(opener=opener)
    assert result['status']=='ready' and result['resume_run_id']=='42'
    assert result['attempt']==2 and result['release_verified'] is False
    assert opener.call_count==3
    assert all(call.args[0].get_method()=='GET' for call in opener.call_args_list)


@pytest.mark.parametrize('changes', [dict(head_sha='old'),dict(head_branch='other'),
    dict(head_repository=dict(full_name='foreign/repo')),dict(event='schedule'),
    dict(path='.github/workflows/other.yml'),
    dict(status='in_progress',conclusion=None),dict(conclusion='cancelled'),
    dict(conclusion='timed_out'),dict(run_attempt=2),dict(display_title='Manual run'),
    dict(created_at='2026-12-21T23:59:00Z'),dict(updated_at='2026-12-22T22:00:00Z')])
def test_ineligible_source_never_fetches_checkpoint(changes):
    opener=Mock(side_effect=AssertionError('No API access'))
    result=plan(source=row(**changes),opener=opener)
    assert result['status']=='ineligible'
    opener.assert_not_called()


def test_same_day_is_required_before_any_api_request():
    opener=Mock()
    assert plan(now=NOW+timedelta(days=1),opener=opener)['status']=='ineligible'
    opener.assert_not_called()


def test_cooldown_does_not_consume_a_runner_or_retry_and_independent_source_advances():
    opener=Mock()
    result=plan(now=NOW.replace(hour=20,minute=45),opener=opener)
    assert result['status']=='cooldown' and result['resume_after']=='2026-12-22T21:20:00+00:00'
    opener.assert_not_called()
    result=control.automatic_plan(CONFIG,[row()],NOW.replace(hour=20,minute=45))
    assert result['dispatch']==['next.yml'] and result['retry'] is None
    assert result['checkpoint_recovery']['status']=='cooldown'
    assert result['skipped']==[]


def test_cooldown_cannot_roll_into_a_different_day():
    opener=Mock()
    result=plan(source=row(updated_at='2026-12-22T23:30:00Z'),
                now=NOW.replace(hour=23,minute=45),opener=opener)
    assert result['status']=='day_expired'
    opener.assert_not_called()


def test_repeated_fresh_resumes_cannot_reset_attempt_budget():
    rows=[row(),row(43),row(44)]
    opener=Mock()
    assert plan(rows,source=rows[-1],opener=opener)['status']=='exhausted'
    opener.assert_not_called()
    # Failed-jobs attempts count too; changing a SHA cannot reset this cycle.
    rows=[row(41,head_sha='older',run_attempt=2),row()]
    assert plan(rows,opener=opener)['status']=='exhausted'
    opener.assert_not_called()


def test_attempted_publication_forbids_resume_even_with_checkpoint():
    opener=api(published=True)
    assert plan(opener=opener)['status']=='publication_or_identity_unverified'
    assert opener.call_count==2


@pytest.mark.parametrize('options', [dict(expired=True),dict(artifact=False)])
def test_missing_or_expired_artifact_is_not_retried(options):
    assert plan(opener=api(**options))['status']=='checkpoint_unavailable'


def test_incomplete_artifact_inventory_is_fail_closed():
    with pytest.raises(ValueError,match='Incomplete'):
        plan(opener=api(truncated=True))


def test_uncertain_api_error_propagates_without_dispatch():
    opener=Mock(side_effect=TimeoutError('offline'))
    with pytest.raises(TimeoutError):plan(opener=opener)
    assert opener.call_count==1


def test_controller_uses_new_dispatch_with_exact_cycle_not_failed_jobs(monkeypatch):
    monkeypatch.setattr(control, 'urlopen', Mock(side_effect=AssertionError('No POST in plan')))
    monkeypatch.setattr(resume,'verified_run',lambda *a,**k:dict(artifact_name='source-hoogl-resume-42-1'))
    # plan's default opener is patched explicitly through the module entrypoint.
    original=resume.plan
    opener=Mock(side_effect=lambda *a,**k:response(dict(total_count=1,
        artifacts=[dict(name='source-hoogl-resume-42-1',expired=False)])))
    monkeypatch.setattr(resume,'plan',lambda *a,**k:original(*a,**k,opener=opener))
    result=control.automatic_plan(CONFIG,[row()],NOW)
    assert result['dispatch']==[resume.WORKFLOW] and result['retry'] is None
    assert result['dispatch_slot']==SLOT.isoformat() and result['resume_command']=='42'
    assert result['source_status']['failed_sources']  # failure remains until real success
    assert result['feature_recovery']['state']=='blocked_sources'


def test_dispatch_preserves_slot_and_resume_id_and_never_blindly_repeats(monkeypatch):
    sent=[]
    class Accepted:
        status=204
        def __enter__(self):return self
        def __exit__(self,*a):pass
    def send(request,timeout):sent.append(request);return Accepted()
    monkeypatch.setattr(control,'urlopen',send)
    control.dispatch('owner/repo','offline-token',resume.WORKFLOW,{resume.WORKFLOW},
                     slot=SLOT.isoformat(),resume='42')
    assert len(sent)==1 and json.loads(sent[0].data)==dict(ref='main',inputs=dict(
        pipeline_slot=SLOT.isoformat(),resume_run_id='42'))
    monkeypatch.setattr(control,'urlopen',Mock(side_effect=TimeoutError()))
    with pytest.raises(TimeoutError):
        control.dispatch('owner/repo','offline-token',resume.WORKFLOW,{resume.WORKFLOW},
                         slot=SLOT.isoformat(),resume='42')
    assert control.urlopen.call_count==1


@pytest.mark.parametrize('name,slot,ident', [('other.yml',SLOT.isoformat(),'42'),
    (resume.WORKFLOW,None,'42'),(resume.WORKFLOW,SLOT.isoformat(),'42\n')])
def test_invalid_resume_commands_cannot_dispatch(monkeypatch,name,slot,ident):
    sender=Mock();monkeypatch.setattr(control,'urlopen',sender)
    with pytest.raises(ValueError):
        control.dispatch('owner/repo','unused',name,{name},slot=slot,resume=ident)
    sender.assert_not_called()


def test_blocked_preflight_keeps_exact_source_diagnosis_in_artifact(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('GITHUB_EVENT_NAME','schedule')
    monkeypatch.setenv('SOURCE_WAIT','0')
    monkeypatch.setattr(preflight,'sources',lambda:{'missing.yml':['0 20 * * *']})
    monkeypatch.setattr(preflight,'get_runs',lambda *a:[])
    monkeypatch.setattr(preflight,'selection_cutoff',lambda *a:SLOT.date())
    with pytest.raises(preflight.SourcePreflightBlocked):preflight.main()
    report=json.loads((tmp_path/'results/project_r2_source_preflight.json').read_text())
    assert report['sources']['missing']==['missing.yml@2026-12-22T20:00:00+00:00']
    assert report['status']=='blocked' and report['release_verified'] is False
    assert 'Onvolledige brondekking' in report['reason']
