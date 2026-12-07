from pathlib import Path

import pytest
import yaml

import maintenance.feature_preflight as preflight

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {'source_run_id': '9', 'source_run_attempt': '1', 'source_sha': 'a' * 40}


def environment(monkeypatch):
    monkeypatch.setenv('GITHUB_TOKEN', 'x')
    monkeypatch.setenv('GITHUB_REPOSITORY', 'o/r')
    monkeypatch.delenv('FEATURE_EXPECTED_RUN_ID', raising=False)


def test_preflight_reports_trusted_build_without_side_effects(monkeypatch, capsys, tmp_path):
    environment(monkeypatch)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(preflight, 'resolve', lambda session, repo, run_id: (b'{}', EXPECTED))
    preflight.main()
    assert 'run 9 poging 1 sha aaaaaaa' in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []  # geen manifest of ander bestand geschreven


def test_preflight_fails_like_the_real_check(monkeypatch):
    environment(monkeypatch)
    def refuse(session, repo, run_id):
        raise ValueError('Featurebouw niet geslaagd of niet uit vertrouwde main')
    monkeypatch.setattr(preflight, 'resolve', refuse)
    with pytest.raises(ValueError, match='Featurebouw niet geslaagd'):
        preflight.main()


def test_parameter_r2_job_checks_the_build_before_the_slow_restore():
    workflow = yaml.load((ROOT / '.github/workflows/a__parameter_model_production.yml').read_text(),
                         Loader=yaml.BaseLoader)
    steps = workflow['jobs']['run-par-model-r2']['steps']
    early = [i for i, s in enumerate(steps) if 'maintenance.feature_preflight' in s.get('run', '')]
    restore = [i for i, s in enumerate(steps) if 'maintenance.project_r2_run' in s.get('run', '')]
    assert len(early) == 1 and len(restore) == 1 and early[0] < restore[0]
    assert steps[early[0]]['env']['GITHUB_TOKEN'] == '${{ github.token }}'
