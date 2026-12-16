from datetime import datetime, timezone

import pytest

from maintenance.project_r2_workflow_acceptance import collect

NOW = datetime(2026, 12, 2, 20, tzinfo=timezone.utc)
INVENTORY = {'jobs': [{'workflow': 'paper_trial.yml', 'job': 'paper',
                        'status': 'guarded_supabase_fallback_route'}]}


def evidence(job_conclusion='success', **overrides):
    run = dict(id=1, head_repository={'full_name': 'owner/repo'}, head_branch='main',
               head_sha='current', status='completed', conclusion='success',
               created_at='2026-12-02T18:00:00Z', html_url='https://github.com/owner/repo/actions/runs/1')
    run.update(overrides)
    def get(path, params):
        if path.endswith('/jobs'):
            return {'jobs': [dict(name='paper', status='completed', conclusion='success'),
                             dict(name='paper-r2', status='completed', conclusion=job_conclusion)]}
        return {'workflow_runs': [run]}
    return collect(get, INVENTORY, repository='owner/repo', sha='current', now=NOW)


@pytest.mark.parametrize('status', ['skipped', 'failure', 'cancelled'])
def test_green_supabase_workflow_is_not_r2_execution_evidence(status):
    report = evidence(status)
    assert report['all_routes_executed'] is False
    assert report['routes'][0]['status'] == 'r2_job_' + status


def test_r2_execution_does_not_claim_production_or_investment_acceptance():
    report = evidence()
    assert report['all_routes_executed'] is True
    assert report['production_acceptance'] is False


@pytest.mark.parametrize('values, reason', [
    ({'head_sha': 'old'}, 'different_revision'),
    ({'head_repository': {'full_name': 'fork/repo'}}, 'untrusted_run'),
    ({'head_branch': 'other'}, 'untrusted_run'),
    ({'status': 'in_progress'}, 'run_incomplete'),
    ({'conclusion': 'failure'}, 'workflow_failed'),
    ({'created_at': '2026-11-29T18:00:00Z'}, 'stale_run'),
    ({'created_at': '2026-12-03T18:00:00Z'}, 'stale_run'),
])
def test_rejects_untrusted_stale_failed_or_other_revision(values, reason):
    assert evidence(**values)['routes'][0]['status'] == reason


def test_missing_runs_and_empty_inventory_never_pass():
    get = lambda *args: {'workflow_runs': []}
    report = collect(get, INVENTORY, repository='owner/repo', sha='current', now=NOW)
    assert report['routes'][0]['status'] == 'missing_run'
    assert not report['all_routes_executed']
    assert not collect(get, {'jobs': []}, repository='owner/repo', sha='current', now=NOW)['all_routes_executed']


def test_uses_latest_run_without_falling_back_to_an_older_success():
    def get(path, params):
        assert path.endswith('/runs')
        assert params == {'branch': 'main', 'per_page': 1}
        return {'workflow_runs': [dict(id=2, head_repository={'full_name': 'owner/repo'},
            head_branch='main', head_sha='current', status='completed', conclusion='failure',
            created_at='2026-12-02T18:00:00Z')]}
    report = collect(get, INVENTORY, repository='owner/repo', sha='current', now=NOW)
    assert report['routes'][0]['status'] == 'workflow_failed'


def test_reads_later_job_pages_instead_of_missing_the_r2_job():
    calls = []
    def get(path, params):
        if path.endswith('/runs'):
            return {'workflow_runs': [dict(id=1, head_repository={'full_name': 'owner/repo'},
                head_branch='main', head_sha='current', status='completed', conclusion='success',
                created_at='2026-12-02T18:00:00Z')]}
        calls.append(params['page'])
        return {'jobs': ([dict(name='other', status='completed', conclusion='success')]*100
                         if params['page'] == 1 else
                         [dict(name='paper-r2', status='completed', conclusion='success')])}
    assert collect(get, INVENTORY, repository='owner/repo', sha='current', now=NOW)['all_routes_executed']
    assert calls == [1, 2]


def test_excessive_job_pages_stop_instead_of_claiming_complete_evidence():
    calls = []
    def get(path, params):
        if path.endswith('/runs'):
            return {'workflow_runs': [dict(id=1, head_repository={'full_name': 'owner/repo'},
                head_branch='main', head_sha='current', status='completed', conclusion='success',
                created_at='2026-12-02T18:00:00Z')]}
        calls.append(params['page'])
        return {'jobs': [dict(name='other')]*100}
    with pytest.raises(RuntimeError, match='tien pagina'):
        collect(get, INVENTORY, repository='owner/repo', sha='current', now=NOW)
    assert calls == list(range(1, 11))
