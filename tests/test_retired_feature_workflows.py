"""Retired feature routes explain the active chain without provider or DB work."""
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('name', ['run_forward_returns.yml', 'run_generieke_technicals.yml',
                                 'run_generieke_fundamentals.yml'])
def test_retired_workflow_is_a_short_explicit_stop(name):
    source = (ROOT/'.github/workflows'/name).read_text()
    workflow = yaml.load(source, Loader=yaml.BaseLoader)
    assert workflow['name'].startswith('Uitgefaseerd:')
    assert set(workflow['on']) == {'workflow_dispatch'}
    job = workflow['jobs']['retired']
    assert job['timeout-minutes'] == '5'
    commands = [s['run'] for s in job['steps'] if 'run' in s]
    assert commands == ['python -m maintenance.retired_feature_builder']
    assert 'pip install' not in source and 'refactor-yahoo-' not in source
    assert 'secrets.' not in source and 'upload-artifact' not in source


def test_retirement_message_fails_and_points_to_current_chain():
    result = subprocess.run([sys.executable, '-m', 'maintenance.retired_feature_builder'],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode != 0
    assert 'refresh_sel_par.yml' in result.stderr


def test_active_chain_still_imports_shared_calculations():
    for path in ['maintenance/prepare_sel_par.py', 'maintenance/sel_par_direct.py']:
        source = (ROOT/path).read_text()
        assert 'from scripts.bouw_generieke_technicals import bereken_indicatoren' in source
        assert 'from scripts.bouw_generieke_fundamentals import haal_fundamentals_op' in source
    assert 'def labels(' in (ROOT/'maintenance/sel_par_direct.py').read_text()
