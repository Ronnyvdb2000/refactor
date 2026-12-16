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
