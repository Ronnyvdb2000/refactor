"""Once-per-day is not proof of scoring the currently released input generation."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
import json

import pytest
from maintenance import score_once
from common.run_manifest import manifest_hash
from test_run_manifest import context, released


@pytest.fixture
def setup(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    current=context()
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.rowcount=1
    value=released(current)
    monkeypatch.setattr(score_once,'load_feature_context',lambda:current)
    cur.fetchone.side_effect=[(True,),(True,),(value,)]
    output=tmp_path/'output';output.write_text('existing=value\n')
    monkeypatch.setenv('GITHUB_OUTPUT',str(output))
    runner=MagicMock(return_value=SimpleNamespace(returncode=0))
    return conn,cur,current,value,runner,output


def diagnostic(model):
    return json.loads(Path(f'results/project_r2_daily_scoring_{model}.json').read_text())


@pytest.mark.parametrize('model',sorted(score_once.MODELS))
@pytest.mark.parametrize('change',['new_run','new_attempt','changed_coverage','unverified_legacy'])
def test_completed_different_or_unknown_input_never_scores_or_overwrites_or_signals_skip(setup,model,change):
    conn,cur,current,value,runner,output=setup
    prior=deepcopy(current)
    if change=='new_run':prior['source_run_id']='99'
    elif change=='new_attempt':prior['source_run_attempt']='1'
    elif change=='changed_coverage':
        prior['readiness']['coverage_by_selection_date'][prior['selection_cutoff']].update(expected_tickers=8,excluded_tickers=0)
    marker=dict(status='completed',run_id='original-run')
    if change!='unverified_legacy':marker['feature_input']=score_once.feature_input(prior)
    value['scoring']={model:marker}
    saved=deepcopy(marker)
    with pytest.raises(RuntimeError,match='geen automatische herscoring'):
        score_once.score(conn,current['selection_cutoff'],model,['cmd'],runner)
    runner.assert_not_called()
    assert value['scoring'][model]==saved
    assert not any(c.args[0].startswith(('UPDATE','DELETE','INSERT')) for c in cur.execute.call_args_list)
    assert 'pg_advisory_unlock' in cur.execute.call_args.args[0]
    assert output.read_text()=='existing=value\n'
    report=diagnostic(model)
    assert report['status']==('blocked_input_unverified' if change=='unverified_legacy' else 'blocked_input_changed')
    assert report['previous_run_id']=='original-run'
    assert report['feature_input']['manifest_hash']==manifest_hash(current)


@pytest.mark.parametrize('model',sorted(score_once.MODELS))
def test_same_exact_input_skips_without_child_or_db_writes(setup,model):
    conn,cur,current,value,runner,output=setup
    value['scoring']={model:dict(status='completed',run_id='first',feature_input=score_once.feature_input(current))}
    assert score_once.score(conn,current['selection_cutoff'],model,['cmd'],runner)==0
    runner.assert_not_called()
    assert not any(c.args[0].startswith('UPDATE') for c in cur.execute.call_args_list)
    assert output.read_text()==f'existing=value\n{model}_already_scored=true\n'
    assert diagnostic(model)['status']=='skipped_same_input'


@pytest.mark.parametrize('exit_code',[0,2])
def test_new_running_and_finished_markers_freeze_same_release_identity(setup,exit_code):
    conn,cur,current,value,runner,output=setup
    runner.return_value.returncode=exit_code
    assert score_once.score(conn,current['selection_cutoff'],'a_par',['cmd'],runner)==exit_code
    markers=[c.args[1][0].adapted['a_par'] for c in cur.execute.call_args_list if c.args[0].startswith('UPDATE')]
    assert [m['status'] for m in markers]==['running','completed' if exit_code==0 else 'needs_review']
    for marker in markers:
        proof=marker['feature_input']
        assert proof['manifest_hash']==manifest_hash(current)
        assert proof['source_run_id']==current['source_run_id']
        assert proof['source_run_attempt']==current['source_run_attempt']
        assert proof['source_sha']==current['source_sha']
    assert diagnostic('a_par')['status']==markers[-1]['status']
    assert output.read_text()=='existing=value\n'


def test_archived_december_generations_with_equal_valid_counts_are_not_assumed_identical(setup):
    conn,cur,current,value,runner,output=setup
    root=Path(__file__).resolve().parents[1]
    evidence=json.loads((root/'docs/stability_evidence_20261217.json').read_text())['feature_lineage']
    original=evidence['original_scoring_manifest']; latest=evidence['latest_manifest']
    assert original['rows_written']==latest['rows_written']==176
    assert original['source_run_id']!=latest['source_run_id']
    current.clear();current.update(latest)
    value.clear();value.update(released(current))
    value['bronruns']=dict(latest['readiness']['source_coverage'],source_manifests=latest['readiness']['source_manifests'])
    value['scoring']={'a_par':dict(status='completed',run_id='50018942163',feature_input=score_once.feature_input(original))}
    with pytest.raises(RuntimeError,match='andere featurevrijgave'):
        score_once.score(conn,'2026-12-16','a_par',['cmd'],runner)
    runner.assert_not_called()
    assert diagnostic('a_par')['previous_feature_input']['source_run_id']=='50014549218'
    assert diagnostic('a_par')['feature_input']['source_run_id']=='50084248198'
