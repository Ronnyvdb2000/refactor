from copy import deepcopy
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path

import pytest
import yaml
from maintenance import closed_feature_days as closed
from maintenance import pipeline_control as control

DAY=date(2026,12,30)
NOW=datetime(2026,12,31,18,tzinfo=timezone.utc)
EVIDENCE=Path(__file__).resolve().parents[1]/'config/closed_feature_days/2026-12-30.json'


def publish(root, entry):
    value=deepcopy(entry)
    raw=json.dumps(value['manifest'],sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
    value['manifest_canonical_sha256']=hashlib.sha256(raw).hexdigest()
    (root/'2026-12-30.json').write_text(json.dumps(value))
    return value


@pytest.fixture
def evidence(tmp_path):
    entry=json.loads(EVIDENCE.read_text());entry['repository']='owner/repo'
    entry=publish(tmp_path,entry);c=entry['manifest']
    run=dict(id=int(c['source_run_id']),run_attempt=int(c['source_run_attempt']),
             head_sha=c['source_sha'],path='.github/workflows/refresh_sel_par.yml',
             head_branch='main',head_repository={'full_name':'owner/repo'},
             event='workflow_dispatch',status='completed',conclusion='success',
             created_at='2026-12-31T09:27:07Z')
    return tmp_path,entry,run


def check(evidence, **kwargs):
    root,entry,run=evidence
    return closed.closure(DAY,[run],NOW,root=root,repository='owner/repo',**kwargs)


def test_original_gaps_are_preserved_without_new_release(evidence):
    result=check(evidence)
    assert result['status']=='closed_partial' and result['rows_written']==3570
    assert {r['workflow'] for r in result['source_coverage']['failed_sources']}=={'run_00mrEOD.yml','run_01hoogl.yml'}
    assert result['source_coverage']['suspended_sources']
    assert result['source_coverage']['pending_full_cycles']
    assert result['new_feature_build'] is False and result['release_verified'] is False


@pytest.mark.parametrize('change',[
    {'conclusion':'failure'},{'run_attempt':3},{'head_sha':'a'*40},
    {'head_repository':{'full_name':'foreign/repo'}},{'head_branch':'feature'},
    {'path':'.github/workflows/other.yml'},{'status':'in_progress'}, {'event':'schedule'}])
def test_wrong_source_cannot_close_a_day(evidence,change):
    evidence[2].update(change)
    with pytest.raises(ValueError,match='provenance'):check(evidence)


def test_tampered_manifest_is_rejected(evidence):
    root,entry,run=evidence
    entry['manifest']['rows_written']+=1
    (root/'2026-12-30.json').write_text(json.dumps(entry))
    with pytest.raises(ValueError):check(evidence)


def test_next_day_and_other_repository_are_not_closed(evidence):
    root,entry,run=evidence
    assert closed.closure(date(2026,12,31),[run],NOW,root=root,repository='owner/repo') is None
    assert closed.closure(DAY,[run],NOW,root=root,repository='other/repo') is None


def test_missing_source_evidence_fails_closed(evidence,monkeypatch):
    monkeypatch.delenv('GH_TOKEN',raising=False)
    root,entry,run=evidence
    with pytest.raises(ValueError,match='unavailable'):
        closed.closure(DAY,[],NOW,root=root,repository='owner/repo')


def test_controller_does_not_restart_closed_day_but_new_day_remains_strict(evidence,monkeypatch):
    root,entry,run=evidence
    monkeypatch.setattr(control,'day_closure',lambda day,runs,now:closed.closure(
        day,runs,now,root=root,repository='owner/repo'))
    config={'scan.yml':['0 20 * * *']}
    result=control.plan(config,[run],DAY,NOW)
    assert result['closed_partial']['status']=='closed_partial' and not result['dispatch']
    assert result['source_status']['missing']  # Never rewrite source readiness.
    assert result['feature_recovery']['state']=='closed_partial'
    assert control.feature_handoff(config,[run],DAY,NOW) is None
    restart=control.restart_plan(config,[run],NOW,dict(day=DAY,started=NOW.isoformat(),request_id=99))
    assert restart['restart_complete'] and restart['dispatch']==[]
    next_day=control.plan(config,[],date(2026,12,31),datetime(2027,1,1,7,tzinfo=timezone.utc))
    assert 'closed_partial' not in next_day
    assert next_day['source_status']['missing']
    assert control.FEATURE not in next_day['dispatch']


def test_feature_build_has_one_automatic_scheduler_and_keeps_manual_repair():
    workflow=yaml.load(Path('.github/workflows/refresh_sel_par.yml').read_text(),Loader=yaml.BaseLoader)
    assert 'schedule' not in workflow['on']
    assert 'workflow_dispatch' in workflow['on']
    assert workflow['on']['workflow_dispatch']['inputs']['allow_partial_sources']['default']=='false'
    central=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    assert central['on']['schedule']
    assert 'config/closed_feature_days/**' in central['on']['push']['paths']
