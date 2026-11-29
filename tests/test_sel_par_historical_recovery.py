from datetime import date,datetime,timezone
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from maintenance import refresh_sel_par as refresh
from maintenance import recover_sel_par as recovery


def test_old_cutoff_cannot_publish_live_or_include_unclosed_day():
    now=datetime(2026,11,29,tzinfo=timezone.utc)
    assert refresh.selection_cutoff(now)==date(2026,11,28)
    assert refresh.selection_cutoff(now,date(2026,11,26),True)==date(2026,11,26)
    with pytest.raises(ValueError,match='stage-only'):
        refresh.selection_cutoff(now,date(2026,11,26))
    with pytest.raises(ValueError,match='afgesloten'):
        refresh.selection_cutoff(now,date(2026,11,29),True)


def test_early_source_error_still_produces_artifact(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    def fail():
        refresh.write_report(dict(selecties_tot='2026-11-27',bronruns={'missing':['scan']}))
        raise RuntimeError('Bronruns ontbreken')
    monkeypatch.setattr(refresh,'_run',fail)
    with pytest.raises(RuntimeError):refresh.main()
    report=json.loads(Path('results/sel_par_refresh.json').read_text())
    assert report['status']=='failed'
    assert report['bronruns']['missing']==['scan']
    assert report['selecties_tot']=='2026-11-27'


def test_seed_only_never_calls_provider_or_release(monkeypatch,tmp_path):
    import psycopg2
    import maintenance.sel_par_direct as direct
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr('sys.argv',['refresh','--cutoff','2026-11-26','--stage-only','--seed-only','--wait-minutes','0'])
    for key,value in dict(SUPABASE_DB_URL='offline',GITHUB_REPOSITORY='repo',GH_TOKEN='unused',REFRESH_STARTED_AT='2026-11-29T05:00:00Z').items():
        monkeypatch.setenv(key,value)
    conn=MagicMock();conn.__enter__.return_value=conn
    cur=conn.cursor.return_value.__enter__.return_value
    def execute(sql,params=None):
        if 'SELECT resultaat' in sql:cur.fetchone.return_value=({'scoring':{}},)
        elif 'zaai_sel_par' in sql:cur.fetchone.return_value=({'status':'seeded'},)
        elif 'pg_try_advisory' in sql:cur.fetchone.return_value=(True,)
    cur.execute.side_effect=execute
    monkeypatch.setattr(psycopg2,'connect',lambda *a,**k:conn)
    monkeypatch.setattr(refresh,'completed_refresh',lambda *a:None)
    monkeypatch.setattr(refresh,'wait_for_sources',lambda *a:dict(missing=['scan'],active=[],failed_sources=[]))
    enrich=MagicMock();release=MagicMock()
    monkeypatch.setattr(direct,'enrich',enrich);monkeypatch.setattr(refresh,'release_input',release)
    refresh.main()
    enrich.assert_not_called();release.assert_not_called()
    report=json.loads(Path('results/sel_par_refresh.json').read_text())
    assert report['input_released'] is False and report['data_ready'] is False
    assert report['bronruns']['missing']==['scan']


def test_all_days_are_seeded_before_one_provider_attempt(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    commands=[]
    def run(command,check):
        commands.append(command)
        Path('results').mkdir(exist_ok=True)
        Path('results/sel_par_refresh.json').write_text('{}')
        if '--seed-only' not in command:
            raise RuntimeError('providerstop')
    with pytest.raises(RuntimeError,match='providerstop'):
        recovery.recover(dict(request_id='test',mode='historical_stage_only',cutoffs=['2026-11-27','2026-11-26']),date(2026,11,29),runner=run)
    assert len(commands)==3
    assert all('--stage-only' in command for command in commands)
    assert all('--seed-only' in command for command in commands[:2])
    report=json.loads(Path('results/sel_par_recovery/report.json').read_text())
    assert report['seeded']==['2026-11-26','2026-11-27']
    assert report['status']=='partial_or_blocked' and report['live_release_requested'] is False


def test_recovery_workflow_never_publishes_a_scoring_manifest():
    import yaml
    path=Path(__file__).resolve().parents[1]/'.github/workflows/sel_par_recovery.yml'
    data=yaml.load(path.read_text(),Loader=yaml.BaseLoader)
    assert data['permissions']=={'contents':'read','actions':'read'}
    assert data['on']['push']['paths']==['config/sel_par_recovery_request.json']
    assert 'feature-build-manifest' not in path.read_text()


def test_strategy_snapshot_update_does_not_rewrite_identical_json():
    root=Path(__file__).resolve().parents[1]
    sql=(root/'maintenance/sql/20261122_sel_par_selection_snapshots.sql').read_text()
    assert 'p.strategie_details IS DISTINCT FROM x.details' in sql
