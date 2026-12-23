"""BeursSignalen checkpoint recovery is bounded and verifies skipped publication."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from unittest.mock import Mock

import pytest
from maintenance import hoogland_resume_plan as resume
from maintenance import pipeline_control as control

NOW=datetime(2026,12,23,7,tzinfo=timezone.utc)
SLOT=NOW.replace(hour=0)


def row(ident=42, **changes):
    result=dict(id=ident,head_branch='main',head_sha='code',
        head_repository=dict(full_name='owner/repo'),path='.github/workflows/run_01beurssign.yml',
        event='workflow_dispatch',created_at='2026-12-23T05:05:29Z',
        updated_at='2026-12-23T05:15:42Z',status='completed',conclusion='failure',run_attempt=1,
        display_title='BeursSignalen')
    result.update(changes);return result


def response(value):return BytesIO(json.dumps(value).encode())


def api(published=False):
    jobs=[dict(name=n,status='completed',conclusion=c) for n,c in [
        ('prepare-source-r2','failure'),('bot-01beurssig','skipped'),
        ('bot-01beurssig-r2','success' if published else 'skipped'),('report-source-r2','skipped')]]
    return Mock(side_effect=[response(row()),response(dict(total_count=4,jobs=jobs)),
        response(dict(total_count=1,artifacts=[dict(name='source-beurssign-resume-42-1',expired=False)]))])


@pytest.fixture(autouse=True)
def context(monkeypatch):
    for key,value in dict(GITHUB_REPOSITORY='owner/repo',GH_TOKEN='offline',GITHUB_SHA='code',
                          GITHUB_RUN_ID='99',GITHUB_RUN_ATTEMPT='1').items():
        monkeypatch.setenv(key,value)


def plan(rows=None,now=NOW,opener=None):
    rows=rows or [row()]
    return resume.plan(rows,rows[-1],SLOT,SLOT+timedelta(days=1),now,control.policy(),
        'owner/repo','offline','code',bot='beurssign',manual=True,opener=opener or api())


def test_manual_resume_verifies_bot_specific_jobs_and_artifact():
    result=plan()
    assert result['status']=='ready' and result['workflow']=='run_01beurssign.yml'
    assert result['resume_run_id']=='42' and result['attempt']==2


def test_attempted_publication_prevents_beurssign_resume():
    assert plan(opener=api(published=True))['status']=='publication_or_identity_unverified'


@pytest.mark.parametrize('change',[dict(head_sha='old'),dict(conclusion='cancelled'),
    dict(run_attempt=2),dict(created_at='2026-12-22T23:59:00Z')])
def test_ineligible_beurssign_never_requests_checkpoint(change):
    opener=Mock(side_effect=AssertionError('No API'))
    assert plan([row(**change)],opener=opener)['status']=='ineligible'
    opener.assert_not_called()


def test_manual_budget_and_cooldown_are_enforced():
    assert plan([row(40),row(41),row(42)])['status']=='exhausted'
    assert plan(now=NOW.replace(hour=6,minute=0))['status']=='cooldown'


@pytest.mark.parametrize('title',['BeursSignalen','Pipeline resume | 41 | BeursSignalen'])
def test_controller_automatically_resumes_manual_checkpoint(monkeypatch,title):
    original=resume.plan
    monkeypatch.setattr(resume,'plan',lambda *a,**k:original(*a,**k,opener=api()))
    result=control.automatic_plan({'run_01beurssign.yml':['5 20 * * *']},[row(display_title=title)],NOW)
    assert result['dispatch']==['run_01beurssign.yml']
    assert result['dispatch_slot'] is None and result['resume_command']=='42'
    opener=Mock(return_value=Mock(status=204,__enter__=lambda s:s,__exit__=lambda *a:None))
    monkeypatch.setattr(control,'urlopen',opener)
    control.dispatch('owner/repo','offline','run_01beurssign.yml',result['dispatch'],resume='42')
    request=opener.call_args.args[0]
    assert json.loads(request.data)==dict(ref='main',inputs=dict(resume_run_id='42'))


def test_beurssign_evening_cycle_uses_checkpoint_dispatch(monkeypatch):
    evening=NOW.replace(hour=22,minute=15)
    slot=NOW.replace(hour=20,minute=5)
    source=row(created_at='2026-12-23T20:05:29Z',updated_at='2026-12-23T20:15:42Z',
               display_title='Pipeline source | '+slot.isoformat()+' | BeursSignalen')
    monkeypatch.setattr(resume,'verified_run',lambda *a,**k:dict(artifact_name='source-beurssign-resume-42-1'))
    original=resume.plan
    opener=Mock(return_value=response(dict(total_count=1,
        artifacts=[dict(name='source-beurssign-resume-42-1',expired=False)])))
    monkeypatch.setattr(resume,'plan',lambda *a,**k:original(*a,**k,opener=opener))
    result=control.automatic_plan({'run_01beurssign.yml':['5 20 * * *']},[source],evening)
    assert result['dispatch']==['run_01beurssign.yml'] and result['resume_command']=='42'
    assert result['dispatch_slot']==slot.isoformat()


def test_beurssign_workflow_requires_provenance_before_download_and_retains_pause():
    from pathlib import Path
    import yaml
    workflow=yaml.load(Path('.github/workflows/run_01beurssign.yml').read_text(),Loader=yaml.BaseLoader)
    job=workflow['jobs']['prepare-source-r2'];steps=job['steps']
    assert job['permissions']['actions']=='read'
    verify=next(i for i,s in enumerate(steps) if s.get('id')=='resume')
    download=next(i for i,s in enumerate(steps) if 'download-artifact@' in s.get('uses',''))
    scan=next(i for i,s in enumerate(steps) if s.get('run')=='python -m maintenance.project_r2_source_live prepare beurssign')
    assert verify<download<scan
    assert '--bot beurssign' in steps[verify]['run']
    preserve=next(s for s in steps if s.get('with',{}).get('path')=='prepared-source/beurssign_checkpoint.json')
    assert 'always()' in preserve['if'] and preserve['with']['if-no-files-found']=='error'
    assert 'resume_run_id' in workflow['on']['workflow_dispatch']['inputs']
