from pathlib import Path

import pytest
import yaml

from maintenance import check_numerical_environment as guard

ROOT = Path(__file__).resolve().parents[1]


def workflow(name):
    return yaml.load((ROOT/'.github/workflows'/name).read_text(), Loader=yaml.BaseLoader)


def test_complete_suite_has_no_push_or_pr_path_blind_spots():
    data = workflow('model_layout_checks.yml')
    assert data['on']['push']['branches'] == ['main']
    for event in ('push', 'pull_request'):
        config = data['on'][event] or {}
        assert 'paths' not in config and 'paths-ignore' not in config
    commands = [step.get('run', '') for job in data['jobs'].values() for step in job['steps']]
    assert any('python -m pytest tests -q' in command for command in commands)


@pytest.mark.parametrize('name', ['model_layout_checks.yml', 'research_checks.yml'])
def test_ci_installs_shared_profile_and_checks_actual_versions_before_tests(name):
    data = workflow(name)
    for job in data['jobs'].values():
        commands = [step.get('run', '') for step in job['steps']]
        installs = [command for command in commands if 'pip install' in command]
        assert installs == ['python -m pip install -r requirements-ci.txt']
        guard_index = next(i for i, command in enumerate(commands) if 'maintenance.check_numerical_environment' in command)
        assert 'pip check' in commands[guard_index]
        assert all(i > guard_index for i, command in enumerate(commands) if 'python -m pytest' in command)


def test_research_ci_rechecks_dependency_changes():
    data = workflow('research_checks.yml')
    for event in ('push', 'pull_request'):
        assert 'requirements*.txt' in data['on'][event]['paths']


def test_numerical_guard_accepts_exact_installed_versions(tmp_path, monkeypatch):
    contract = tmp_path/'requirements.txt'
    contract.write_text('numpy==1.26.4\npandas==2.2.3\n')
    monkeypatch.setattr(guard, 'version', {'numpy':'1.26.4', 'pandas':'2.2.3'}.__getitem__)
    assert guard.check(contract) == {'numpy':'1.26.4', 'pandas':'2.2.3'}


@pytest.mark.parametrize('installed', ['2.0.0', None])
def test_numerical_guard_rejects_upgraded_or_missing_numpy(tmp_path, monkeypatch, installed):
    contract = tmp_path/'requirements.txt'
    contract.write_text('numpy==1.26.4\n')
    def version(name):
        if installed is None:
            raise guard.PackageNotFoundError(name)
        return installed
    monkeypatch.setattr(guard, 'version', version)
    with pytest.raises(RuntimeError, match='numpy: verwacht 1.26.4'):
        guard.check(contract)


@pytest.mark.parametrize('content', ['', 'numpy>=1.26\n'])
def test_numerical_guard_rejects_missing_or_unpinned_contract(tmp_path, content):
    contract = tmp_path/'requirements.txt'
    contract.write_text(content)
    with pytest.raises(ValueError):
        guard.check(contract)
