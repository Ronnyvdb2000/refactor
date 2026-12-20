from datetime import datetime, timedelta, timezone
import json
from io import BytesIO
from unittest.mock import Mock
import pytest
from maintenance import source_recovery as recovery
from maintenance import pipeline_control as control
from maintenance import pipeline_alerts

WORKFLOW='run_01volatieledipscan.yml'
NOW=datetime(2026,12,20,19,tzinfo=timezone.utc)
RULES=dict(source_recovery=dict(workflows=[WORKFLOW],max_restarts=2,
    retry_delay_minutes=15,window_hours=48,authorized_cancelled_runs=[41]))
CONFIG={WORKFLOW:['10 23 * * 5']}


def row(ident=41, **changes):
    value=dict(id=ident,path='.github/workflows/'+WORKFLOW,head_branch='main',
        head_repository=dict(full_name='owner/repo'),created_at=(NOW-timedelta(hours=30)).isoformat(),
        updated_at=(NOW-timedelta(hours=28)).isoformat(),status='completed',conclusion='failure',
        head_sha='old-code',run_attempt=1,display_title='Original scan')
    value.update(changes)
    return value


def child(ident=42, attempt=1, **changes):
    return row(ident,created_at=(NOW-timedelta(hours=2)).isoformat(),
               updated_at=(NOW-timedelta(hours=1)).isoformat(),
               display_title=f'Pipeline recovery | 41:{attempt} | Dip-Scan',**changes)


def plan(rows):
    return recovery.plan(CONFIG,rows,NOW,RULES,'owner/repo')


def test_old_code_and_expired_slot_get_fresh_bounded_recovery():
    value=plan([row(conclusion='cancelled')])
    assert value['status']=='ready' and value['attempt']==1
    assert value['origin_run_id']==41 and value['historical_coverage_repaired'] is False


@pytest.mark.parametrize('status', ['queued','pending','in_progress','waiting'])
def test_active_source_prevents_duplicate_recovery(status):
    assert plan([row(),child(status=status,conclusion=None)])['status']=='active'


def test_two_restarts_then_stop_even_for_multiple_new_run_ids():
    assert plan([row(),child()])['attempt']==2
    assert plan([row(),child(),child(ident=43,attempt=2)])['status']=='exhausted'


def test_manual_reruns_consume_the_same_budget():
    assert plan([row(run_attempt=3)])['status']=='exhausted'
    assert plan([row(),child(run_attempt=2)])['status']=='exhausted'


def test_wait_after_last_completion_not_original_creation():
    assert plan([row(updated_at=(NOW-timedelta(minutes=2)).isoformat())])['status']=='waiting'


def test_successful_recovery_does_not_restart_the_old_failure():
    assert plan([row(),child(conclusion='success')])['status']=='recovered'


def test_manual_cancel_is_a_stop_unless_specific_original_authorized():
    assert plan([row(ident=99,conclusion='cancelled')]) is None
    assert plan([row(),child(conclusion='cancelled')])['status']=='stopped'


@pytest.mark.parametrize('changes', [dict(head_branch='other'),dict(head_repository=dict(full_name='foreign/repo')),
    dict(created_at=(NOW-timedelta(hours=49)).isoformat()),dict(conclusion='success')])
def test_untrusted_successful_or_stale_originals_are_not_restarted(changes):
    assert plan([row(**changes)]) is None


def test_newer_regular_success_supersedes_old_failure():
    assert plan([row(),row(ident=44,created_at=(NOW-timedelta(hours=1)).isoformat(),conclusion='success')]) is None


def test_dispatch_is_new_main_run_without_historical_slot(monkeypatch):
    monkeypatch.setattr(control,'policy',lambda:RULES)
    seen=[]
    class Response(BytesIO):
        status=204
    def send(request,timeout):seen.append(request);return Response()
    monkeypatch.setattr(control,'urlopen',send)
    control.dispatch('owner/repo','unused',WORKFLOW,{WORKFLOW},recovery=dict(origin_run_id=41,attempt=1))
    body=json.loads(seen[0].data)
    assert body==dict(ref='main',inputs=dict(pipeline_recovery='41:1'))
    assert seen[0].full_url.endswith('/dispatches')
    with pytest.raises(ValueError):
        control.dispatch('owner/repo','unused',WORKFLOW,{WORKFLOW},slot='old',recovery=dict(origin_run_id=41,attempt=1))


def test_recovery_does_not_satisfy_historical_source_coverage():
    from maintenance.refresh_sel_par import readiness
    report=readiness(CONFIG,[row(conclusion='cancelled'),child(conclusion='success')],NOW.date()-timedelta(days=1))
    assert report['failed_sources']
    assert plan([row(),child(conclusion='success')])['release_verified'] is False


def test_automatic_control_recovers_before_regular_source_planning(monkeypatch):
    rules=control.policy();rules['source_recovery']=RULES['source_recovery']
    monkeypatch.setattr(control,'policy',lambda:rules)
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo')
    value=control.automatic_plan(CONFIG,[row(conclusion='cancelled')],NOW)
    assert value['dispatch']==[WORKFLOW] and value['retry'] is None
    assert value['dispatch_slot'] is None and value['recovery_command']['attempt']==1
    busy=row(ident=45,status='queued',conclusion=None)
    assert not control.automatic_plan(CONFIG,[row(),busy],NOW)['dispatch']


def test_recovery_notifications_only_confirm_submitted_starts_and_deduplicate(monkeypatch):
    report=dict(source_recovery=plan([row()]),submitted=[])
    assert not pipeline_alerts.alerts(report,'success')
    report['submitted']=[WORKFLOW]
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GITHUB_RUN_ID','7')
    ledger={};sender=Mock(return_value=(True,'delivered'))
    assert pipeline_alerts.notify(report,'success',ledger,sender)['sent']==1
    assert pipeline_alerts.notify(report,'success',ledger,sender)['sent']==0
    sender.assert_called_once()


def test_controller_rechecks_queue_immediately_before_new_recovery(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    rules=control.policy();rules['source_recovery']=RULES['source_recovery']
    monkeypatch.setattr(control,'policy',lambda:rules)
    monkeypatch.setattr(control,'sources',lambda:CONFIG)
    monkeypatch.setattr(control,'restart_intent',lambda *a:None)
    from maintenance import source_recovery
    # Use the real planner, fixing only its clock to the synthetic fixture.
    original=source_recovery.plan
    monkeypatch.setattr(source_recovery,'plan',lambda config,rows,now,rules,repo:original(config,rows,NOW,rules,repo))
    for key,value in dict(GITHUB_REF='refs/heads/main',GITHUB_REPOSITORY='owner/repo',GH_TOKEN='unused',
                          PIPELINE_ACTION='auto',PIPELINE_DATE='',GITHUB_STEP_SUMMARY=str(tmp_path/'summary')).items():
        monkeypatch.setenv(key,value)
    rows=iter([[row()], [row(),child(status='queued',conclusion=None)]])
    monkeypatch.setattr(control,'snapshot',lambda *a:next(rows))
    dispatch=Mock();monkeypatch.setattr(control,'dispatch',dispatch)
    control.main()
    dispatch.assert_not_called()
    value=json.loads((tmp_path/'results/pipeline_control.json').read_text())
    assert value['submitted']==[] and value['recovery_command'] is None


def test_recovery_feature_handoff_waits_for_actual_closed_collection_day(monkeypatch):
    rules=control.policy();rules['source_recovery']=RULES['source_recovery']
    monkeypatch.setattr(control,'policy',lambda:rules)
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo')
    rows=[row(conclusion='cancelled'),child(conclusion='success')]
    assert not control.automatic_plan(CONFIG,rows,NOW)['dispatch']
    # Monday's feature attempt can read Sunday's actual collection, never Saturday's.
    later=NOW.replace(hour=0)+timedelta(days=1)
    value=control.automatic_plan(CONFIG,rows,later)
    assert value['dispatch']==[control.FEATURE] and value['release_verified'] is False


def test_real_workflow_accepts_recovery_identity_without_rewriting_source_slot():
    from pathlib import Path
    import yaml
    workflow=yaml.load(Path('.github/workflows',WORKFLOW).read_text(),Loader=yaml.BaseLoader)
    assert workflow['on']['workflow_dispatch']['inputs']['pipeline_recovery']['required']=='false'
    assert 'Pipeline recovery | {0}' in workflow['run-name']
    assert 'inputs.pipeline_slot' in workflow['run-name']
    assert workflow['jobs']['bot-01volhunter-r2']['timeout-minutes']=='240'
