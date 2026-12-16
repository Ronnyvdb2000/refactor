from pathlib import Path

import yaml


def workflow():
    root = Path(__file__).resolve().parents[1]
    return yaml.load((root / '.github/workflows/analyse_parameter_ic.yml').read_text(),
                     Loader=yaml.BaseLoader)


def test_parameter_ic_production_is_restricted_to_main():
    data = workflow()
    assert data['on']['push']['branches'] == ['main']
    assert data['jobs']['backend']['if'] == "github.ref == 'refs/heads/main'"
    for name in ('analyse-ic', 'analyse-ic-r2'):
        assert data['jobs'][name]['needs'] == 'backend'


def test_r2_parameter_ic_does_not_require_a_legacy_secret_before_runtime():
    jobs = workflow()['jobs']
    r2 = jobs['analyse-ic-r2']
    assert r2['if'] == "needs.backend.outputs.backend == 'r2'"
    assert r2['concurrency']['group'] == 'project-r2-writer'
    assert not any('SUPABASE_DB_URL' in step.get('run', '') for step in r2['steps'])
    application = next(step for step in r2['steps']
                       if step.get('uses') == './.github/actions/project-r2-module')
    assert application['with']['module'] == 'analyses.analyse_parameter_ic'
    assert 'R2_SECRET_ACCESS_KEY' in application['env']
    assert any(step.get('name') == 'Check secret' for step in jobs['analyse-ic']['steps'])
