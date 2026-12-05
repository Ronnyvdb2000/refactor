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
    assert p['dispatch']==['a.yml','b.yml']
    rows=[run('a.yml','2026-12-04T20:01:00Z',status='pending',conclusion=None)]
    assert control.plan(CONFIG,rows,DAY,NOW)['dispatch']==['b.yml']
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
    monkeypatch.setattr(control,'get_runs',lambda *a:next(snapshots))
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
    assert worker['needs']==['backend','source-preflight']
    assert worker['env']['SOURCE_WAIT']=='0'
    assert worker['env']['REFRESH_STARTED_AT']=='${{ needs.source-preflight.outputs.started_at }}'
    assert not any('export REFRESH_STARTED_AT=' in s.get('run','') for s in worker['steps'])
    assert worker['concurrency']['group']=='project-r2-writer'
    from maintenance.project_r2_daily_step import plan
    assert plan('refresh',{'SOURCE_WAIT':'0'})==[('maintenance.refresh_sel_par',['--wait-minutes','0'])]


def test_control_has_safe_schedule_and_no_database_credentials():
    d=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    assert d['on']['schedule']==[{'cron':'15 19 * * 1-5'}]
    assert d['on']['workflow_dispatch']['inputs']['action']['default']=='status'
    assert 'SUPABASE_DB_URL' not in json.dumps(d) and 'R2_SECRET' not in json.dumps(d)
    assert "|| 'status'" in d['jobs']['control']['env']['PIPELINE_ACTION']


def test_preflight_failure_cannot_publish_start_output(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REPOSITORY='owner/repo',GH_TOKEN='unused',SOURCE_WAIT='120',
                          GITHUB_OUTPUT=str(tmp_path/'output')).items():monkeypatch.setenv(key,value)
    def fail(*args):raise RuntimeError('source still active')
    monkeypatch.setattr(preflight,'wait',fail)
    with pytest.raises(RuntimeError):preflight.main()
    assert not (tmp_path/'output').exists()
    result=json.loads(Path('results/project_r2_source_preflight.json').read_text())
    assert result['status']=='blocked' and result['release_verified'] is False


def test_preflight_passes_fixed_start_time_and_cutoff_to_worker(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    for key,value in dict(GITHUB_REPOSITORY='owner/repo',GH_TOKEN='unused',SOURCE_WAIT='120',
                          GITHUB_OUTPUT=str(tmp_path/'output')).items():monkeypatch.setenv(key,value)
    captured=[]
    def wait(repo,token,cutoff,minutes):
        captured.append((cutoff,minutes));return dict(missing=[],active=[],failed_sources=[])
    monkeypatch.setattr(preflight,'wait',wait)
    preflight.main()
    started=datetime.fromisoformat((tmp_path/'output').read_text().strip().split('=',1)[1])
    assert captured==[(started.date()-timedelta(days=1),120)]
