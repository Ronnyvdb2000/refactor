import json
from pathlib import Path
import sys
import subprocess
import pytest
import yaml
from common.project_configuration import backend


def test_backend_and_activation_are_explicit_and_probes_remain_isolated():
    assert backend(dict(backend='supabase'))=='supabase'
    assert backend(dict(backend='r2',namespace='project/v1/probes/123'))=='r2'
    with pytest.raises(RuntimeError,match='production project namespace'):
        backend(dict(backend='r2',namespace='project/v1/probes/123'),production=True)
    with pytest.raises(RuntimeError,match='activation is blocked'):
        backend(dict(backend='r2',namespace='project/v1'))
    assert backend(dict(backend='r2',namespace='project/v1',production_activation='approved'))=='r2'
    for config in ({},dict(backend='typo'),dict(backend='r2',namespace='backtests/v1')):
        with pytest.raises(ValueError):backend(config)


def test_blocked_production_runner_cannot_access_r2(monkeypatch,tmp_path):
    from maintenance import project_r2_run as runner
    path=tmp_path/'config.json'
    path.write_text(json.dumps(dict(backend='r2',namespace='project/v1')))
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setattr(sys,'argv',['runner','--config',str(path),'--module','maintenance.worker'])
    monkeypatch.setattr(runner,'store',lambda:pytest.fail('No storage contact before activation'))
    with pytest.raises(RuntimeError,match='activation is blocked'):runner.main()


def test_paper_workflow_selects_backend_and_r2_never_receives_source_credentials(monkeypatch,tmp_path):
    workflow=yaml.load(Path('.github/workflows/paper_trial.yml').read_text(),Loader=yaml.BaseLoader)
    jobs=workflow['jobs']
    script=next(step['run'] for step in jobs['backend']['steps'] if step.get('id')=='select')
    path=tmp_path/'github-output'
    monkeypatch.setenv('GITHUB_OUTPUT',str(path))
    result=subprocess.run(['bash','-e'],input=script,text=True,capture_output=True)
    assert result.returncode==0,result.stderr
    assert path.read_text()=='backend=supabase\n'
    r2=jobs['paper-r2']
    assert r2['concurrency']['group']=='project-r2-writer'
    assert 'SUPABASE_DB_URL' not in json.dumps(r2)
    assert r2['env']['PROJECT_DB_BACKEND']=='r2'
    assert all('paper_trial_v2.sql' not in step.get('run','') for step in r2['steps'])
