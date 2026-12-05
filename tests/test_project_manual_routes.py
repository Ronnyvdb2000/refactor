from pathlib import Path
from types import SimpleNamespace
import json
import pytest
import yaml
from common.project_db import runtime_session
from maintenance import project_r2_manual_step as manual


@pytest.mark.parametrize('name', ['a_voorl', 'backfill_rank_kolommen', 'run_top_dist_sma50', 'backfill'])
def test_manual_workflow_prepares_r2_without_supabase_secret(name):
    data = yaml.load((Path('.github/workflows') / (name + '.yml')).read_text(), Loader=yaml.BaseLoader)
    assert list(data['on']) == ['workflow_dispatch']
    assert 'SUPABASE_DB_URL' not in json.dumps(data)
    job = next(iter(data['jobs'].values()))
    assert job['concurrency']['group'] == 'project-r2-writer'
    assert job['env']['PROJECT_DB_BACKEND'] == 'r2'
    step = next(s for s in job['steps'] if s.get('uses') == './.github/actions/project-r2-module')
    assert step['with']['module'] == 'maintenance.project_r2_manual_step'
    assert 'R2_SECRET_ACCESS_KEY' in step['env']
    if name == 'backfill':
        assert data['on']['workflow_dispatch']['inputs']['dry_run']['default'] == 'true'
    if name == 'backfill_rank_kolommen':
        assert data['on']['workflow_dispatch']['inputs']['apply']['default'] == 'false'


def test_rank_backfill_requires_explicit_apply():
    assert manual.plan('rank-backfill', {})[1] == []
    assert manual.plan('rank-backfill', {'INPUT_APPLY': 'false'})[1] == []
    assert manual.plan('rank-backfill', {'INPUT_APPLY': 'true'})[1] == ['--apply']


def test_top_inputs_remain_arguments_not_shell(monkeypatch):
    value = '10; echo unsafe'
    assert manual.plan('top-dist-sma50', {'INPUT_TOP': value})[1][3] == value


def test_manual_task_requires_prepared_runtime(monkeypatch):
    monkeypatch.setattr('sys.argv', ['manual', 'rank-backfill'])
    monkeypatch.setenv('PROJECT_DB_BACKEND', 'r2')
    with pytest.raises(RuntimeError, match='prepared R2'):
        manual.main()


def test_manual_task_uses_bound_runtime_and_preserves_dry_run(monkeypatch):
    monkeypatch.setattr('sys.argv', ['manual', 'rank-backfill'])
    monkeypatch.setenv('PROJECT_DB_BACKEND', 'r2')
    monkeypatch.delenv('INPUT_APPLY', raising=False)
    calls = []
    monkeypatch.setattr(manual, 'execute', lambda *args: calls.append(args))
    with runtime_session(SimpleNamespace(dsn='local-only')):
        manual.main()
    assert calls == [('maintenance.backfill_rank_kolommen', [], 'local-only')]
