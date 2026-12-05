"""Exercise relocated CLI imports and prepared manual routes without DB access."""
import os
from pathlib import Path
import subprocess
import sys
import yaml
import pytest

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('module',['backfill_technische_features','backfill_rank_kolommen'])
def test_relocated_cli_help_is_safe_and_resolves_from_repo_root(module):
    env=dict(os.environ);env.pop('SUPABASE_DB_URL',None)
    r=subprocess.run([sys.executable,'-m','maintenance.'+module,'--help'],cwd=ROOT,
                     env=env,capture_output=True,text=True,timeout=20)
    assert r.returncode==0,r.stderr
    assert not (ROOT/(module+'.py')).exists()


@pytest.mark.parametrize('apply',['true','false'])
def test_rank_workflow_routes_apply_and_dry_run(monkeypatch,apply):
    from maintenance.project_r2_manual_step import plan
    workflow=yaml.load((ROOT/'.github/workflows/backfill_rank_kolommen.yml').read_text(),Loader=yaml.BaseLoader)
    job=next(iter(workflow['jobs'].values()))
    assert job['env']['INPUT_APPLY']=='${{ inputs.apply }}'
    step=next(s for s in job['steps'] if s.get('uses')=='./.github/actions/project-r2-module')
    assert step['with']['argv-json']=='["rank-backfill"]'
    assert plan('rank-backfill',{'INPUT_APPLY':apply})==('maintenance.backfill_rank_kolommen',['--apply'] if apply=='true' else [])


@pytest.mark.parametrize('status',[0,7])
def test_technical_workflow_uses_module_and_preserves_exit_status(tmp_path,monkeypatch,status):
    from types import SimpleNamespace
    from common.project_db import runtime_session
    from maintenance import project_r2_manual_step as manual
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys,'argv',['manual','technical-backfill'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    def execute(module,arguments,dsn):
        assert (module,arguments,dsn)==('maintenance.backfill_technische_features',[],'local-only')
        print('backfill output')
        if status:raise SystemExit(status)
    monkeypatch.setattr(manual,'execute',execute)
    with runtime_session(SimpleNamespace(dsn='local-only')):
        if status:
            with pytest.raises(SystemExit) as exc:manual.main()
            assert exc.value.code==status
        else:manual.main()
    assert (tmp_path/'results/backfill_log.txt').read_text()=='backfill output\n'


@pytest.mark.parametrize('setting,expected',[(None,'True'),('true','True'),('false','False'),('unclear','True')])
def test_technical_dry_run_defaults_remain_safe(setting,expected):
    env=dict(os.environ);env.pop('SUPABASE_DB_URL',None)
    if setting is None:env.pop('BACKFILL_DRY_RUN',None)
    else:env['BACKFILL_DRY_RUN']=setting
    result=subprocess.run([sys.executable,'-c',
        'from maintenance.backfill_technische_features import DRY_RUN; print(DRY_RUN)'],
        cwd=ROOT,env=env,capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
    assert result.stdout.strip().splitlines()[-1]==expected
