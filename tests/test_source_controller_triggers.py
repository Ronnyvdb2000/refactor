"""Workflow-run subscriptions must match the current producer names exactly."""
from pathlib import Path

import yaml


def test_source_controller_follows_current_source_workflow_names():
    root = Path(__file__).resolve().parents[1]/'.github/workflows'
    def load(name):
        return yaml.load((root/name).read_text(), Loader=yaml.BaseLoader)
    controller = load('source_bot_controller.yml')
    subscribed = controller['on']['workflow_run']
    assert set(subscribed['workflows']) == {
        load('run_01hoogl.yml')['name'], load('run_01beurssign.yml')['name']}
    assert subscribed['types'] == ['completed']
    # Failed or paused trusted runs also need the controller; foreign runs do not.
    condition = controller['jobs']['backend']['if']
    assert "head_branch == 'main'" in condition
    assert 'head_repository.full_name == github.repository' in condition
    assert "conclusion == 'success'" not in condition
    assert controller['on']['schedule']  # polling remains a fallback


def test_all_workflow_run_subscriptions_resolve_to_existing_names():
    root = Path(__file__).resolve().parents[1]/'.github/workflows'
    workflows = {p.name: yaml.load(p.read_text(), Loader=yaml.BaseLoader)
                 for p in root.iterdir() if p.suffix in ('.yml', '.yaml')}
    names = {workflow.get('name', filename) for filename, workflow in workflows.items()}
    missing = []
    for filename, workflow in workflows.items():
        events = workflow.get('on', {})
        if not isinstance(events, dict):
            continue
        for subscribed in events.get('workflow_run', {}).get('workflows', []):
            if subscribed not in names:
                missing.append((filename, subscribed))
    assert missing == [], f'Workflow-run verwijst naar onbekende namen: {missing}'


def test_native_database_checks_use_shared_server_without_docker_hub():
    root = Path(__file__).resolve().parents[1]/'.github/workflows'
    for filename in ['project_r2_tests.yml', 'source_bot_tests.yml']:
        workflow = yaml.load((root/filename).read_text(), Loader=yaml.BaseLoader)
        job = workflow['jobs']['test']
        assert job['runs-on'] == 'ubuntu-24.04'
        assert 'services' not in job
        steps = job['steps']
        start = next(i for i, s in enumerate(steps)
                     if s.get('uses') == './.github/actions/project-postgres')
        tests = next(i for i, s in enumerate(steps) if 'python -m pytest ' in s.get('run', ''))
        assert start < tests
        stop = next(s for s in steps if s.get('uses') == './.github/actions/project-postgres-stop')
        assert stop['if'] == 'always()'
        assert 'PROJECT_PG_CONTAINER' not in (root/filename).read_text()
    source = (root/'source_bot_tests.yml').read_text()
    assert 'SOURCE_BOT_TEST_DB_URL=$LOCAL_PROJECT_VERIFY_DB_URL' in source
    assert 'localhost:5432' not in source
