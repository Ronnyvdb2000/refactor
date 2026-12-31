from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import yaml
from maintenance import pipeline_control as control
from maintenance import project_r2_source_preflight as preflight
from test_sel_par_refresh import run

DAY=date(2026,12,4)
NOW=datetime(2026,12,5,7,tzinfo=timezone.utc)
CONFIG={'a.yml':['0 20 * * *'],'b.yml':['0 20 * * *'],'c.yml':['0 20 * * *']}


def test_control_limits_starts_and_respects_queued_work():
    p=control.plan(CONFIG,[],DAY,NOW)
    assert p['dispatch']==['a.yml']
    rows=[run('a.yml','2026-12-04T20:01:00Z',status='pending',conclusion=None)]
    assert control.plan(CONFIG,rows,DAY,NOW)['dispatch']==[]
    rows.append(run('b.yml','2026-12-04T20:02:00Z',status='in_progress',conclusion=None))
    assert control.plan(CONFIG,rows,DAY,NOW)['dispatch']==[]


def test_control_does_not_start_before_source_time_or_repeat_failed_run():
    early=datetime(2026,12,4,19,15,tzinfo=timezone.utc)
    assert control.plan(CONFIG,[],DAY,early)['dispatch']==[]
    failed=[run('a.yml','2026-12-04T20:01:00Z',conclusion='failure')]
    assert control.plan(CONFIG,failed,DAY,NOW)['dispatch']==[]


def test_feature_requires_closed_day_and_no_existing_feature_run():
    rows=[run(k,'2026-12-04T20:01:00Z') for k in CONFIG]
    assert control.plan(CONFIG,rows,DAY,datetime(2026,12,4,23,tzinfo=timezone.utc))['dispatch']==[]
    assert control.plan(CONFIG,rows,DAY,NOW)['dispatch']==[control.FEATURE]
    rows.append(run(control.FEATURE,'2026-12-05T02:45:00Z',status='pending',conclusion=None))
    assert control.plan(CONFIG,rows,DAY,NOW)['dispatch']==[]


def test_closed_sources_automatically_handoff_to_features():
    rows=[run(k,'2026-12-04T20:01:00Z',ident=i+1) for i,k in enumerate(CONFIG)]
    assert control.automatic_plan(CONFIG,rows,NOW)['dispatch']==[control.FEATURE]
    intent=dict(day=DAY,started='2026-12-05T06:00:00Z',request_id=99)
    assert control.restart_plan(CONFIG,rows,NOW,intent)['dispatch']==[control.FEATURE]
    assert control.feature_handoff(CONFIG,rows,DAY,NOW.replace(day=4,hour=23)) is None


@pytest.mark.parametrize('status,conclusion',[
    ('pending',None),('in_progress',None),('completed','success'),('completed','cancelled')])
def test_feature_handoff_does_not_duplicate_or_restart_manual_stop(status,conclusion):
    rows=[run(k,'2026-12-04T20:01:00Z') for k in CONFIG]
    rows.append(run(control.FEATURE,'2026-12-05T02:45:00Z',status=status,conclusion=conclusion))
    assert control.feature_handoff(CONFIG,rows,DAY,NOW) is None


def test_feature_handoff_retry_limit_and_backoff(monkeypatch):
    rules=control.policy();rules['retry_delay_minutes']=5
    monkeypatch.setattr(control,'policy',lambda:rules)
    rows=[run(k,'2026-12-04T20:01:00Z') for k in CONFIG]
    failed=run(control.FEATURE,'2026-12-05T02:45:00Z',conclusion='failure')
    rows.append(failed)
    assert control.feature_handoff(CONFIG,rows,DAY,NOW)['dispatch']==[control.FEATURE]
    failed['updated_at']=NOW.isoformat()
    assert control.feature_handoff(CONFIG,rows,DAY,NOW) is None
    failed['updated_at']='2026-12-05T03:00:00Z'
    failed['run_attempt']=3
    assert control.feature_handoff(CONFIG,rows,DAY,NOW) is None


def test_feature_handoff_keeps_source_guards():
    rows=[run(k,'2026-12-04T20:01:00Z') for k in CONFIG]
    assert control.feature_handoff(CONFIG,rows[:-1],DAY,NOW) is None
    rows[-1]['conclusion']='failure'
    assert control.feature_handoff(CONFIG,rows,DAY,NOW) is None
    rows[-1]['conclusion']='success'
    rows.append(run('a.yml','2026-12-05T06:00:00Z',status='pending',conclusion=None))
    assert control.feature_handoff(CONFIG,rows,DAY,NOW) is None


def test_scheduled_status_cannot_dispatch(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REF='refs/heads/main',GITHUB_REPOSITORY='owner/repo',GH_TOKEN='unused',
                          PIPELINE_ACTION='status',GITHUB_STEP_SUMMARY=str(tmp_path/'summary.md')).items():
        monkeypatch.setenv(key,value)
    monkeypatch.setattr(control,'sources',lambda:CONFIG)
    monkeypatch.setattr(control,'get_runs',lambda *a:[])
    dispatch=MagicMock();monkeypatch.setattr(control,'dispatch',dispatch)
    control.main();dispatch.assert_not_called()
    assert json.loads(Path('results/pipeline_control.json').read_text())['submitted']==[]


def test_next_rechecks_queue_immediately_before_dispatch(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REF='refs/heads/main',GITHUB_REPOSITORY='owner/repo',GH_TOKEN='unused',
                          PIPELINE_ACTION='next',GITHUB_STEP_SUMMARY=str(tmp_path/'summary.md')).items():
        monkeypatch.setenv(key,value)
    monkeypatch.setattr(control,'sources',lambda:CONFIG)
    snapshots=iter([[],[run(k,NOW.isoformat(),status='pending',conclusion=None) for k in CONFIG]])
    monkeypatch.setattr(control,'snapshot',lambda *a:next(snapshots))
    # Fix the cycle so this test does not depend on execution date.
    monkeypatch.setattr(control,'cycle_date',lambda now:DAY)
    dispatch=MagicMock();monkeypatch.setattr(control,'dispatch',dispatch)
    control.main();dispatch.assert_not_called()


def test_dispatch_rejects_non_pipeline_workflow():
    with pytest.raises(ValueError):control.dispatch('owner/repo','unused','unreviewed.yml',{'a.yml'})


def test_preflight_waits_without_database_and_fails_while_sources_active(monkeypatch):
    monkeypatch.setattr(preflight,'sources',lambda:{'a.yml':['0 20 * * *']})
    monkeypatch.setattr(preflight,'get_runs',lambda *a:[run('a.yml','2026-12-04T20:01:00Z',status='pending',conclusion=None)])
    with pytest.raises(RuntimeError,match='niet aangevraagd'):
        preflight.wait('repo','unused',DAY,0)


def test_preflight_polling_allows_sources_to_progress_before_writer(monkeypatch):
    monkeypatch.setattr(preflight,'sources',lambda:{'a.yml':['0 20 * * *']})
    snapshots=iter([[run('a.yml','2026-12-04T20:01:00Z',status='pending',conclusion=None)],
                    [run('a.yml','2026-12-04T20:01:00Z')]])
    monkeypatch.setattr(preflight,'get_runs',lambda *a:next(snapshots))
    waits=[]
    assert not preflight.wait('repo','unused',DAY,120,clock=lambda:0,pause=waits.append)['active']
    assert waits==[30]


def test_workflow_waits_before_writer_and_rechecks_durable_sources():
    text=Path('.github/workflows/refresh_sel_par.yml').read_text()
    d=yaml.load(text,Loader=yaml.BaseLoader)
    p=d['jobs']['source-preflight'];worker=d['jobs']['refresh-r2']
    assert 'concurrency' not in p and 'R2_' not in json.dumps(p) and 'SUPABASE_DB_URL' not in json.dumps(p)
    assert worker['needs']==['backend','source-preflight','prepare-r2']
    assert worker['env']['SOURCE_WAIT']=='0'
    assert worker['env']['REFRESH_STARTED_AT']=='${{ needs.source-preflight.outputs.started_at }}'
    assert not any('export REFRESH_STARTED_AT=' in s.get('run','') for s in worker['steps'])
    assert worker['concurrency']['group']=='project-r2-writer'
    from maintenance.project_r2_daily_step import plan
    assert plan('refresh',{'SOURCE_WAIT':'0'})==[('maintenance.refresh_sel_par',['--wait-minutes','0','--require-sources'])]


def test_control_has_safe_schedule_and_no_database_credentials():
    d=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    assert d['on']['schedule']==[{'cron':'7,22,37,52 * * * *'}]
    assert d['on']['workflow_dispatch']['inputs']['action']['default']=='status'
    assert 'SUPABASE_DB_URL' not in json.dumps(d) and 'R2_SECRET' not in json.dumps(d)
    assert "|| 'auto'" in d['jobs']['control']['env']['PIPELINE_ACTION']


def test_preflight_failure_cannot_publish_start_output(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REPOSITORY='owner/repo',GH_TOKEN='unused',SOURCE_WAIT='120',
                          GITHUB_OUTPUT=str(tmp_path/'output')).items():monkeypatch.setenv(key,value)
    def fail(*args,**kwargs):raise RuntimeError('source still active')
    monkeypatch.setattr(preflight,'wait',fail)
    with pytest.raises(RuntimeError):preflight.main()
    assert not (tmp_path/'output').exists()
    result=json.loads(Path('results/project_r2_source_preflight.json').read_text())
    assert result['status']=='blocked' and result['release_verified'] is False


@pytest.mark.parametrize('event,partial,require_all', [('workflow_dispatch','false',True),('schedule','false',True),('workflow_dispatch','true',False)])
def test_preflight_passes_fixed_start_time_and_cutoff_to_worker(monkeypatch,tmp_path,event,partial,require_all):
    # Only an explicit manual partial repair may drain incomplete sources.
    monkeypatch.setattr(preflight, 'sources', lambda: {})
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REPOSITORY='owner/repo',GH_TOKEN='unused',SOURCE_WAIT='120',
                          GITHUB_OUTPUT=str(tmp_path/'output')).items():monkeypatch.setenv(key,value)
    captured=[]
    monkeypatch.setenv('GITHUB_EVENT_NAME',event)
    monkeypatch.setenv('ALLOW_PARTIAL_SOURCE_REPAIR',partial)
    def wait(repo,token,cutoff,minutes,**kwargs):
        captured.append((cutoff,minutes,kwargs['require_all']));return dict(missing=[],active=[],failed_sources=[])
    monkeypatch.setattr(preflight,'wait',wait)
    preflight.main()
    started=datetime.fromisoformat((tmp_path/'output').read_text().strip().split('=',1)[1])
    assert captured==[(started.date()-timedelta(days=1),120,require_all)]


def test_automatic_schedule_preserves_morning_and_evening_slots():
    cfg={'scan.yml':['0 6 * * *','0 20 * * *']}
    morning=datetime(2026,12,4,6,7,tzinfo=timezone.utc)
    assert control.automatic_plan(cfg,[],morning)['dispatch']==['scan.yml']
    rows=[run('scan.yml','2026-12-04T06:07:00Z')]
    assert control.automatic_plan(cfg,rows,morning)['dispatch']==[]
    evening=datetime(2026,12,4,20,7,tzinfo=timezone.utc)
    assert control.automatic_plan(cfg,rows,evening)['dispatch']==['scan.yml']


def test_automatic_global_capacity_and_failure_isolation():
    now=datetime(2026,12,4,20,7,tzinfo=timezone.utc)
    failed=[run('a.yml','2026-12-04T20:01:00Z',conclusion='failure')]
    assert control.automatic_plan(CONFIG,failed,now)['dispatch']==['b.yml']
    old=[run(k,'2026-12-02T20:01:00Z',status='pending',conclusion=None) for k in ('a.yml','b.yml')]
    assert control.automatic_plan(CONFIG,old,now)['dispatch']==[]


def test_managed_crons_removed_and_registry_preserved():
    cfg=json.loads(Path('config/pipeline_sources.json').read_text())
    assert len(cfg)==29
    from maintenance.refresh_sel_par import sources
    for name,crons in cfg.items():
        data=yaml.load(Path('.github/workflows',name).read_text(),Loader=yaml.BaseLoader)
        assert 'schedule' not in data['on']
        assert 'workflow_dispatch' in data['on']
        active = sources()
        if name in {row['workflow'] for row in active.suspended_sources}:
            assert name not in active
        else:
            assert active[name] == crons
    superbot=yaml.load(Path('.github/workflows/run_00supervar.yml').read_text(),Loader=yaml.BaseLoader)
    assert superbot['on']['workflow_dispatch']['inputs']['region']['default']=='both'
    assert "inputs.region == 'europa'" in superbot['jobs']['bot-00super-eu-r2']['if']
    assert "inputs.region == 'namerika'" in superbot['jobs']['bot-00super-na-r2']['if']


def test_failed_controller_pauses_automatic_starts_until_review():
    now=datetime(2026,12,4,20,7,tzinfo=timezone.utc)
    rows=[run('pipeline_control.yml','2026-12-04T20:01:00Z',conclusion='failure')]
    result=control.automatic_plan(CONFIG,rows,now)
    assert result['blocked'] and result['dispatch']==[]
    rows.append(run('pipeline_control.yml','2026-12-04T20:05:00Z'))
    assert control.automatic_plan(CONFIG,rows,now)['dispatch']==['a.yml']


def test_snapshot_includes_queue_older_than_date_window(monkeypatch):
    monkeypatch.setattr(control,'get_runs',lambda *args:[])
    old=run('a.yml','2026-11-20T20:01:00Z',status='queued',conclusion=None)
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self):return json.dumps({'workflow_runs':[old]}).encode()
    monkeypatch.setattr(control,'urlopen',lambda *a,**kw:Response())
    assert control.snapshot('owner/repo','unused',DAY,True)==[old]


def test_completion_advances_exactly_one_source_without_waiting_for_cron():
    now=datetime(2026,12,4,20,7,tzinfo=timezone.utc)
    running=[run('a.yml','2026-12-04T20:01:00Z',status='in_progress',conclusion=None)]
    assert control.automatic_plan(CONFIG,running,now)['dispatch']==[]
    running[0].update(status='completed',conclusion='success')
    assert control.automatic_plan(CONFIG,running,now)['dispatch']==['b.yml']
    running.append(run('b.yml','2026-12-04T20:06:00Z',status='queued',conclusion=None))
    assert control.automatic_plan(CONFIG,running,now)['dispatch']==[]


def test_completion_trigger_covers_exact_managed_sources():
    workflow=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    cfg=json.loads(Path('config/pipeline_sources.json').read_text())
    expected={yaml.load(Path('.github/workflows',n).read_text(),Loader=yaml.BaseLoader)['name'] for n in cfg}
    trigger=workflow['on']['workflow_run']
    assert set(trigger['workflows'])==expected|{
        'sel_par - dagelijkse onderzoekstabel', 'XGBoostV3 Model Retraining',
        'A Meta-model walk-forward', 'XLightGBM V2 Trading Model',
        'CatBoost V1 - wekelijkse kandidaat-evaluatie', 'XGBoostV4 training',
        'A Meta-labeling Classifier'}
    assert trigger['types']==['completed'] and trigger['branches']==['main']
    assert workflow['concurrency']['cancel-in-progress']=='false'


def test_evening_pipeline_order_does_not_wait_for_individual_bot_times():
    cfg={'run_01hoogl.yml':['55 19 * * *'],'run_00cs.yml':['0 19 * * *']}
    now=datetime(2026,12,4,19,30,tzinfo=timezone.utc)
    result=control.automatic_plan(cfg,[],now)
    assert result['dispatch']==['run_01hoogl.yml']
    assert result['dispatch_slot']=='2026-12-04T19:55:00+00:00'


def test_two_retries_then_next_source(monkeypatch):
    monkeypatch.setenv('GITHUB_SHA','reviewed')
    now=datetime(2026,12,4,20,10,tzinfo=timezone.utc)
    row=run('a.yml','2026-12-04T20:01:00Z',conclusion='failure')
    row.update(head_sha='reviewed',updated_at='2026-12-04T20:02:00Z',run_attempt=1)
    for attempt in (1,2):
        row['run_attempt']=attempt
        result=control.automatic_plan(CONFIG,[row],now)
        assert result['retry']['attempt']==attempt+1 and not result['dispatch']
    row['run_attempt']=3
    result=control.automatic_plan(CONFIG,[row],now)
    assert result['retry'] is None and result['dispatch']==['b.yml']
    assert result['skipped'][0]['attempts']==3


def test_retry_backoff_timeout_and_old_code(monkeypatch):
    rules=control.policy();rules['retry_delay_minutes']=5
    monkeypatch.setattr(control,'policy',lambda:rules)
    monkeypatch.setenv('GITHUB_SHA','reviewed')
    now=datetime(2026,12,4,20,10,tzinfo=timezone.utc)
    row=run('a.yml','2026-12-04T20:01:00Z',conclusion='timed_out')
    row.update(head_sha='reviewed',updated_at='2026-12-04T20:09:00Z',run_attempt=1)
    result=control.automatic_plan(CONFIG,[row],now)
    assert result['waiting_for']=='a.yml' and not result['dispatch'] and not result['retry']
    row['updated_at']='2026-12-04T20:02:00Z'
    assert control.automatic_plan(CONFIG,[row],now)['retry']['attempt']==2
    row['head_sha']='old'
    assert control.automatic_plan(CONFIG,[row],now)['dispatch']==['b.yml']


def test_policy_covers_all_sources_and_bounds_r2_jobs():
    cfg=json.loads(Path('config/pipeline_sources.json').read_text())
    rules=control.policy()
    assert len(set(rules['order']))==len(rules['order'])==len(cfg)
    assert set(rules['order'])==set(cfg)
    for name in cfg:
        data=yaml.load(Path('.github/workflows',name).read_text(),Loader=yaml.BaseLoader)
        for job_name,job in data['jobs'].items():
            if job.get('env',{}).get('PROJECT_DB_BACKEND')=='r2':
                expected='240' if name=='run_01volatieledipscan.yml' else '90'
                if name in control.PREPARED_SOURCE_WORKFLOWS:
                    expected='10' if job_name=='report-source-r2' else ('90' if job_name=='prepare-source-r2' else '30')
                assert job['timeout-minutes']==expected


def test_retry_api_targets_failed_jobs_and_requires_confirmation(monkeypatch):
    seen=[]
    class Response:
        status=201
        def __enter__(self):return self
        def __exit__(self,*args):pass
    def send(request,timeout):
        seen.append((request.full_url,request.method));return Response()
    monkeypatch.setattr(control,'urlopen',send)
    control.retry_failed('owner/repo','unused',dict(run_id=123))
    assert seen==[('https://api.github.com/repos/owner/repo/actions/runs/123/rerun-failed-jobs','POST')]
    Response.status=500
    with pytest.raises(RuntimeError):control.retry_failed('owner/repo','unused',dict(run_id=123))


def test_restart_preserves_success_and_rearms_cancelled_slot():
    intent=dict(day=DAY,started='2026-12-05T07:00:00Z',request_id=99)
    rows=[run('a.yml','2026-12-04T20:01:00Z'),run('b.yml','2026-12-04T20:02:00Z',conclusion='cancelled')]
    result=control.restart_plan(CONFIG,rows,NOW,intent)
    assert result['dispatch']==['b.yml'] and result['dispatch_slot']=='2026-12-04T20:00:00+00:00'
    # The next control uses the explicit old slot, even though collection happens today.
    recovered=run('b.yml','2026-12-05T07:01:00Z')
    recovered['display_title']='Pipeline source | 2026-12-04T20:00:00+00:00 | Bot B'
    assert control.restart_plan(CONFIG,rows+[recovered],NOW,intent)['dispatch']==['c.yml']


def test_restart_waits_on_old_active_writer_and_does_not_repeat_failed_original():
    intent=dict(day=DAY,started='2026-12-05T07:00:00Z',request_id=99)
    row=run('a.yml','2026-12-03T20:01:00Z',status='in_progress',conclusion=None)
    assert control.restart_plan(CONFIG,[row],NOW,intent)['dispatch']==[]
    failed=run('a.yml','2026-12-04T20:01:00Z',conclusion='failure')
    result=control.restart_plan(CONFIG,[failed],NOW,intent)
    assert result['dispatch']==['b.yml'] and result['skipped'][0]['workflow']=='a.yml'


def test_restart_intent_is_durable_in_github_run_title():
    request=run('pipeline_control.yml','2026-12-05T06:59:00Z',event='workflow_dispatch')
    request['display_title']='Pipeline control | restart_day | 2026-12-04'
    intent=control.restart_intent([request],NOW)
    assert intent['day']==DAY and intent['request_id']==request['id']
    request['display_title']='Pipeline control | restart_day | nonsense'
    assert control.restart_intent([request],NOW) is None


def test_restart_retries_tagged_slot_at_most_twice(monkeypatch):
    monkeypatch.setenv('GITHUB_SHA','reviewed')
    intent=dict(day=DAY,started='2026-12-05T06:00:00Z',request_id=99)
    row=run('a.yml','2026-12-05T06:01:00Z',conclusion='failure')
    row.update(display_title='Pipeline source | 2026-12-04T20:00:00+00:00 | A',head_sha='reviewed',run_attempt=2)
    assert control.restart_plan(CONFIG,[row],NOW,intent)['retry']['attempt']==3
    row['run_attempt']=3
    assert control.restart_plan(CONFIG,[row],NOW,intent)['dispatch']==['b.yml']


def test_restart_slot_is_supported_in_all_managed_workflows():
    cfg=json.loads(Path('config/pipeline_sources.json').read_text())
    for name in cfg:
        data=yaml.load(Path('.github/workflows',name).read_text(),Loader=yaml.BaseLoader)
        assert data['on']['workflow_dispatch']['inputs']['pipeline_slot']['required']=='false'
        assert 'inputs.pipeline_slot' in data['run-name']
    data=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    assert 'restart_day' in data['on']['workflow_dispatch']['inputs']['action']['options']


def test_source_resume_calls_central_planning_after_releasing_the_r2_job():
    resume=yaml.load(Path('.github/workflows/source_bot_controller.yml').read_text(),Loader=yaml.BaseLoader)
    job=resume['jobs']['advance-pipeline']
    assert job['needs']==['backend','resume-r2']
    assert "github.ref == 'refs/heads/main'" in job['if']
    assert job['uses']=='./.github/workflows/pipeline_control.yml'
    assert 'steps' not in job and 'runs-on' not in job
    central=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    assert 'workflow_call' in central['on']
    assert central['concurrency']['group']=='pipeline-control-main'


def test_daily_result_workflows_preserve_reviewed_notification_settings():
    for filename, names in [('run_00supervar.yml',['bot-00super-eu-r2','bot-00super-na-r2']),
                            ('run_01hoogl.yml',['bot-01hoogl-r2'])]:
        workflow=yaml.load(Path('.github/workflows',filename).read_text(),Loader=yaml.BaseLoader)
        if filename=='run_01hoogl.yml':
            env=workflow['jobs']['report-source-r2']['env']
            assert env['TELEGRAM_TOKEN']=='${{ secrets.TELEGRAM_TOKEN }}'
            assert env['TELEGRAM_CHAT_ID']=='${{ secrets.TELEGRAM_CHAT_ID }}'
            assert 'TELEGRAM_TOKEN' not in workflow['jobs']['bot-01hoogl-r2']['env']
            continue
        for name in names:
            worker=next(s for s in workflow['jobs'][name]['steps'] if s.get('uses')=='./.github/actions/project-r2-module')
            # Owner disabled SuperVAR Telegram in f1b4e0e9; keep that choice.
            assert 'TELEGRAM_TOKEN' not in worker['env']
            assert 'TELEGRAM_CHAT_ID' not in worker['env']


@pytest.mark.parametrize('require_all,expected_waits', [(False,1),(True,2)])
def test_manual_drain_finishes_active_source_without_waiting_for_new_starts(monkeypatch,require_all,expected_waits):
    monkeypatch.setattr(preflight,'sources',lambda:{'a.yml':['0 20 * * *'],'b.yml':['0 20 * * *']})
    done=run('a.yml','2026-12-04T20:01:00Z')
    snapshots=iter([[dict(done,status='in_progress',conclusion=None)], [done],
                    [done,run('b.yml','2026-12-04T20:02:00Z')]])
    monkeypatch.setattr(preflight,'get_runs',lambda *a:next(snapshots))
    waits=[]
    if require_all:
        with pytest.raises(preflight.SourcePreflightBlocked,match='Onvolledige brondekking'):
            preflight.wait('repo','unused',DAY,120,require_all=True,
                           clock=lambda:0,pause=waits.append)
        assert waits==[30]
        return
    report=preflight.wait('repo','unused',DAY,120,require_all=False,
                          clock=lambda:0,pause=waits.append)
    assert waits==[30]
    assert not report['active']
    assert report['missing']


@pytest.mark.parametrize('event,status,branch,deferred', [
    ('workflow_dispatch','pending','main',False),
    ('workflow_dispatch','in_progress','main',False),
    ('workflow_dispatch','completed','main',False),
    ('schedule','in_progress','main',False),
    ('workflow_dispatch','in_progress','other',False),
])
def test_manual_feature_priority_does_not_cancel_sources_or_pause_scheduled_catchup(monkeypatch,tmp_path,event,status,branch,deferred):
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REF='refs/heads/main',GITHUB_REPOSITORY='owner/repo',GH_TOKEN='unused',
                          PIPELINE_ACTION='next',PIPELINE_DATE='',
                          GITHUB_STEP_SUMMARY=str(tmp_path/'summary.md')).items():
        monkeypatch.setenv(key,value)
    monkeypatch.setattr(control,'sources',lambda:CONFIG)
    feature=run(control.FEATURE,NOW.isoformat(),status=status,conclusion=None,event=event,branch=branch,ident=44)
    monkeypatch.setattr(control,'snapshot',lambda *a:[feature])
    intent=dict(day=DAY,started=NOW.isoformat(),request_id=99)
    monkeypatch.setattr(control,'restart_intent',lambda *a:intent)
    dispatch=MagicMock();monkeypatch.setattr(control,'dispatch',dispatch)
    control.main()
    result=json.loads(Path('results/pipeline_control.json').read_text())
    if deferred:
        dispatch.assert_not_called()
        assert result['waiting_for']==44
        assert result['restart_request']==99
    else:
        assert result['submitted']==['a.yml']


@pytest.mark.parametrize('name', ['run_01hoogl.yml','run_01beurssign.yml'])
def test_incomplete_prepared_source_does_not_retry_delivery_or_block_next_day(monkeypatch,name):
    monkeypatch.setenv('GITHUB_SHA','same-code')
    config={name:['0 20 * * *']}
    failed=run(name,'2026-12-04T20:01:00Z',conclusion='failure')
    failed['head_sha']='same-code'
    failed['run_attempt']=1
    same_day=datetime(2026,12,4,21,tzinfo=timezone.utc)
    plan=control.automatic_plan(config,[failed],same_day)
    assert plan['retry'] is None and not plan['dispatch']
    assert plan['skipped'][0]['run_id']==failed['id']
    next_day=same_day+timedelta(days=1)
    plan=control.automatic_plan(config,[failed],next_day)
    assert plan['dispatch']==[name] and plan['retry'] is None
    failed['status']='in_progress';failed['conclusion']=None
    assert control.automatic_plan(config,[failed],next_day)['dispatch']==[]


def test_evening_chain_advances_on_completion_without_waiting_or_duplicate_later():
    cfg={'run_01hoogl.yml':['55 19 * * *'],'run_01beurssign.yml':['5 20 * * *']}
    now=datetime(2026,12,4,19,16,tzinfo=timezone.utc)
    first=control.automatic_plan(cfg,[],now)
    assert first['dispatch']==['run_01hoogl.yml']
    rows=[run('run_01hoogl.yml',now.isoformat(),event='workflow_dispatch',status='in_progress',conclusion=None)]
    rows[0]['display_title']='Pipeline source | '+first['dispatch_slot']+' | Hoogland'
    assert control.automatic_plan(cfg,rows,now)['dispatch']==[]
    rows[0].update(status='completed',conclusion='success')
    now+=timedelta(minutes=6)
    second=control.automatic_plan(cfg,rows,now)
    assert second['dispatch']==['run_01beurssign.yml']
    assert second['dispatch_slot']=='2026-12-04T20:05:00+00:00'
    rows.append(run('run_01beurssign.yml',now.isoformat(),event='workflow_dispatch',ident=2))
    rows[1]['display_title']='Pipeline source | '+second['dispatch_slot']+' | BeursSignalen'
    assert not control.readiness(cfg,rows,DAY)['missing']
    assert control.automatic_plan(cfg,rows,now)['dispatch']==[]
    assert control.automatic_plan(cfg,rows,now.replace(hour=21))['dispatch']==[]
    # Finishing sources early does not bypass the closed-data-day feature gate.
    assert control.feature_handoff(cfg,rows,DAY,now.replace(hour=23)) is None
    assert control.automatic_plan(cfg,rows,now+timedelta(hours=5))['dispatch']==[control.FEATURE]


def test_evening_restart_uses_chain_readiness_not_old_bot_clock():
    cfg={'run_01hoogl.yml':['55 19 * * *']}
    now=datetime(2026,12,4,19,16,tzinfo=timezone.utc)
    intent=dict(day=DAY,started=now.isoformat(),request_id=99)
    result=control.restart_plan(cfg,[],now,intent)
    assert result['dispatch']==['run_01hoogl.yml']
    assert result['dispatch_slot']=='2026-12-04T19:55:00+00:00'


def test_morning_market_scan_still_waits_for_its_data_moment():
    cfg={'run_00supervar.yml':['30 6 * * 1-5','15 13 * * 1-5']}
    now=datetime(2026,12,4,6,0,tzinfo=timezone.utc)
    result=control.automatic_plan(cfg,[],now)
    assert result['dispatch']==[] and result['waiting_for']=='run_00supervar.yml'


def test_rejected_dispatch_exposes_workflow_and_github_validation_reason(monkeypatch):
    from io import BytesIO
    from urllib.error import HTTPError
    def reject(*args, **kwargs):
        raise HTTPError('https://api.github.com/dispatches',422,'Invalid',{},
                        BytesIO(b'{"message":"Unexpected inputs provided"}'))
    monkeypatch.setattr(control, 'urlopen', reject)
    with pytest.raises(RuntimeError, match='Dispatch refresh_sel_par.yml geweigerd.*422.*Unexpected inputs'):
        control.dispatch('owner/repo','unused',control.FEATURE,{control.FEATURE})


@pytest.mark.parametrize('rows', [[], [run('a.yml','2026-12-04T20:01:00Z',conclusion='failure')]])
def test_strict_preflight_rejects_missing_or_failed_sources_before_writer(monkeypatch, rows):
    monkeypatch.setattr(preflight,'sources',lambda:{'a.yml':['0 20 * * *']})
    monkeypatch.setattr(preflight,'get_runs',lambda *a:rows)
    with pytest.raises(RuntimeError,match='Onvolledige brondekking'):
        preflight.wait('repo','unused',DAY,0)
    assert preflight.wait('repo','unused',DAY,0,require_all=False)


def test_expired_missing_slot_stays_visible_without_late_dispatch():
    now=NOW.replace(hour=9)
    result=control.automatic_plan(CONFIG,[],now)
    assert result['dispatch']==[]
    assert len(result['expired_slots'])==3
    assert all(row['status']=='not_started' and row['release_verified'] is False
               for row in result['expired_slots'])
    assert result['closed_cycle_status']['selection_cutoff']==str(DAY)
    assert len(result['closed_cycle_status']['missing'])==3


def test_expired_failed_slot_does_not_hide_behind_next_day_success():
    now=NOW.replace(hour=21)
    rows=[run('a.yml','2026-12-04T20:01:00Z',conclusion='failure',ident=41),
          run('a.yml','2026-12-05T20:01:00Z',ident=42)]
    expired=control.expired_source_slots(CONFIG,rows,now,control.policy())
    old=next(row for row in expired if row['workflow']=='a.yml')
    assert old['status']=='failed' and old['run_id']==41
    assert old['slot'].startswith(str(DAY))


@pytest.mark.parametrize('status,conclusion', [('in_progress',None),('completed','success')])
def test_successful_or_still_active_slots_are_not_reported_as_expired(status,conclusion):
    rows=[run(name,'2026-12-04T20:01:00Z',status=status,conclusion=conclusion) for name in CONFIG]
    assert control.expired_source_slots(CONFIG,rows,NOW.replace(hour=9),control.policy())==[]


def test_expiry_report_does_not_replace_future_source_planning():
    now=NOW.replace(hour=9)
    cfg={**CONFIG,'morning.yml':['30 9 * * *']}
    result=control.automatic_plan(cfg,[],now)
    assert result['dispatch']==[]
    assert result['waiting_for']=='morning.yml'
    assert not any(row['slot'].startswith(str(now.date())) for row in result['expired_slots'])


def test_failure_after_an_earlier_success_remains_an_expired_failure():
    rows=[run('a.yml','2026-12-04T20:01:00Z',ident=41),
          run('a.yml','2026-12-04T21:01:00Z',conclusion='failure',ident=42)]
    expired=control.expired_source_slots(CONFIG,rows,NOW.replace(hour=9),control.policy())
    assert next(row for row in expired if row['workflow']=='a.yml')['run_id']==42


def test_feature_dispatch_obeys_actual_workflow_input_schema(monkeypatch):
    """Regress production 50716354130: numeric JSON 120 caused HTTP 422."""
    workflow=yaml.load(Path('.github/workflows/refresh_sel_par.yml').read_text(),Loader=yaml.BaseLoader)
    declared=workflow['on']['workflow_dispatch']['inputs']
    requests=[]
    class Response:
        status=204
        def __enter__(self):return self
        def __exit__(self,*args):pass
    def api(request,timeout):
        data=json.loads(request.data)
        assert data['ref']=='main'
        assert set(data['inputs'])<=set(declared)
        for name,value in data['inputs'].items():
            kind=declared[name]['type']
            if kind=='number':
                assert type(value) is str, 'GitHub rejects JSON numbers for workflow_dispatch'
                assert int(value)>=0
            elif kind=='boolean':
                assert type(value) is bool
        requests.append(data)
        return Response()
    monkeypatch.setattr(control,'urlopen',api)
    control.dispatch('owner/repo','unused',control.FEATURE,{control.FEATURE})
    assert requests==[dict(ref='main',inputs=dict(force=False,source_wait_minutes='120'))]


def test_hoogland_slot_expires_at_utc_midnight_before_twelve_hour_window():
    config={'run_01hoogl.yml':['55 19 * * 1-5']}
    # Production 50948503408 started Tuesday for Monday's slot and was rejected.
    now=datetime(2026,12,22,1,51,tzinfo=timezone.utc)
    result=control.automatic_plan(config,[],now)
    assert result['dispatch']==[]
    missed=next(x for x in result['expired_slots'] if x['workflow']=='run_01hoogl.yml')
    assert missed['deadline']=='2026-12-22T00:00:00+00:00'
    assert missed['release_verified'] is False


def test_hoogland_can_start_on_same_utc_day_and_does_not_change_other_sources():
    config={'run_01hoogl.yml':['55 19 * * 1-5']}
    now=datetime(2026,12,21,23,59,tzinfo=timezone.utc)
    assert control.automatic_plan(config,[],now)['dispatch']==['run_01hoogl.yml']
    assert control.automatic_plan(config,[],now+timedelta(minutes=1))['dispatch']==[]
    rules=control.policy()
    slot=datetime(2026,12,21,19,55,tzinfo=timezone.utc)
    assert control.source_slot_deadline('run_01hoogl.yml',slot,rules).hour==0
    assert control.source_slot_deadline('other.yml',slot,rules)==slot+timedelta(hours=12)


def test_explicit_restart_cannot_submit_hoogland_for_previous_utc_day():
    day=date(2026,12,21)
    now=datetime(2026,12,22,1,51,tzinfo=timezone.utc)
    result=control.restart_plan({'run_01hoogl.yml':['55 19 * * 1-5']},[],now,
        dict(day=day,started=now.isoformat(),request_id=55))
    assert result['dispatch']==[] and result['retry'] is None
    assert result['unrecoverable_slots'][0]['workflow']=='run_01hoogl.yml'
    assert result['source_status']['missing']


def test_hoogland_queued_before_midnight_still_blocks_duplicate_source_start():
    cfg={'run_01hoogl.yml':['55 19 * * 1-5']}
    queued=run('run_01hoogl.yml','2026-12-21T23:59:00Z',status='queued',conclusion=None)
    queued['display_title']='Pipeline source | 2026-12-21T19:55:00+00:00 | Hoogland'
    now=datetime(2026,12,22,1,51,tzinfo=timezone.utc)
    result=control.automatic_plan(cfg,[queued],now)
    assert result['dispatch']==[] and result['retry'] is None
    assert result['source_status']['active']


def test_other_source_keeps_existing_twelve_hour_boundary_behavior():
    slot=datetime(2026,12,21,20,tzinfo=timezone.utc)
    now=slot+timedelta(hours=12)
    cfg={'a.yml':['0 20 * * *']}
    assert control.automatic_plan(cfg,[],now)['dispatch']==['a.yml']


def test_evening_keeps_recovering_yesterdays_closed_feature_cycle():
    rows=[run(k,'2026-12-04T20:01:00Z',ident=i+1) for i,k in enumerate(CONFIG)]
    rows += [run(k,'2026-12-05T20:01:00Z',ident=i+10) for i,k in enumerate(CONFIG)]
    evening=NOW.replace(hour=21)
    assert control.cycle_date(evening)==evening.date()
    assert control.automatic_plan(CONFIG,rows,evening)['dispatch']==[control.FEATURE]


def test_feature_live_recovery_never_claims_to_repair_historical_day():
    rows=[run(k,'2026-12-04T20:01:00Z') for k in CONFIG]
    assert control.feature_handoff(CONFIG,rows,DAY,NOW+timedelta(days=1)) is None


def test_feature_recovery_exposes_sources_and_exhaustion():
    state=control.feature_recovery_status(CONFIG,[],NOW)
    assert state['state']=='blocked_sources'
    assert state['selection_cutoff']==str(DAY)
    assert len(state['sources']['missing'])==3
    rows=[run(k,'2026-12-04T20:01:00Z') for k in CONFIG]
    failed=run(control.FEATURE,'2026-12-05T02:45:00Z',conclusion='failure')
    failed['run_attempt']=3
    state=control.feature_recovery_status(CONFIG,rows+[failed],NOW)
    assert state['state']=='exhausted' and state['release_verified'] is False
    assert control.feature_handoff(CONFIG,rows+[failed],DAY,NOW) is None
    failed['conclusion']='success'
    assert control.feature_recovery_status(CONFIG,rows+[failed],NOW)['state']=='completed_unverified'


def test_feature_completion_and_model_blockage_wake_controller():
    workflow=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    names=workflow['on']['workflow_run']['workflows']
    assert 'sel_par - dagelijkse onderzoekstabel' in names
    assert 'XGBoostV3 Model Retraining' in names
    assert 'A Meta-model walk-forward' in names


def test_feature_completion_event_cannot_exhaust_retries_immediately(monkeypatch):
    rules=control.policy();rules['retry_delay_minutes']=0
    monkeypatch.setattr(control,'policy',lambda:rules)
    rows=[run(k,'2026-12-04T20:01:00Z') for k in CONFIG]
    failed=run(control.FEATURE,'2026-12-05T05:30:00Z',conclusion='failure')
    failed['updated_at']='2026-12-05T06:00:00Z'
    rows.append(failed)
    assert control.feature_handoff(CONFIG,rows,DAY,NOW.replace(hour=6,minute=14)) is None
    assert control.feature_recovery_status(CONFIG,rows,NOW.replace(hour=6,minute=14))['state']=='retry_wait'
    assert control.feature_handoff(CONFIG,rows,DAY,NOW.replace(hour=6,minute=15))['dispatch']==[control.FEATURE]


def test_a_trade_keeps_its_slot_after_a_long_evening_chain():
    rules = control.policy()
    slot = datetime(2026, 12, 25, 19, 15, tzinfo=timezone.utc)
    for name in ('a_trade.yml', 'a_trade_q.yml'):
        assert control.source_slot_deadline(name, slot, rules) == slot + timedelta(hours=20)
    assert control.source_slot_deadline('run_00kr.yml', slot, rules) == slot + timedelta(hours=12)
