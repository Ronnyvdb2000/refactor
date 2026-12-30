from copy import deepcopy
from unittest.mock import Mock
import pytest
from maintenance import feature_attempts as budget
from maintenance import pipeline_control as control
from test_sel_par_refresh import run
from test_pipeline_control import CONFIG, DAY, NOW


def evidence(attempt=1):
    row = dict(id=19, run_attempt=attempt, head_sha='trusted',
               head_branch='main', head_repository={'full_name': 'owner/repo'},
               path='.github/workflows/refresh_sel_par.yml',
               status='completed', conclusion='failure')
    outcomes = {'backend': 'success', 'source-preflight': 'failure',
                'refresh': 'skipped', 'prepare-r2': 'skipped', 'refresh-r2': 'skipped'}
    jobs = [dict(name=name, run_id=19, run_attempt=attempt, head_sha='trusted',
                 status='completed', conclusion=outcome, steps=[])
            for name, outcome in outcomes.items()]
    jobs[1]['steps'] = [dict(name='Wait for GitHub source runs without taking the R2 writer',
                             conclusion='failure')]
    return row, dict(total_count=5, jobs=jobs)


def test_only_latest_proven_preflight_attempt_is_discounted(monkeypatch):
    row, data = evidence(3)
    read = Mock(return_value=data)
    monkeypatch.setattr(budget, 'read_json', read)
    assert budget.producer_attempts([row], 'owner/repo', 'token') == 2
    assert '/attempts/3/jobs?' in read.call_args.args[0].full_url


@pytest.mark.parametrize('change', [
    'producer_started', 'wrong_attempt', 'wrong_sha', 'missing_job',
    'extra_job', 'duplicate_job', 'incomplete_page', 'wrong_failed_step',
    'preflight_upload_failure', 'unfinished_job'])
def test_uncertain_or_executed_attempt_still_counts(monkeypatch, change):
    row, data = evidence()
    if change == 'producer_started': data['jobs'][4]['conclusion'] = 'failure'
    if change == 'wrong_attempt': data['jobs'][1]['run_attempt'] = 2
    if change == 'wrong_sha': data['jobs'][1]['head_sha'] = 'other'
    if change == 'missing_job': data['jobs'].pop()
    if change == 'extra_job': data['jobs'].append(deepcopy(data['jobs'][0]))
    if change == 'duplicate_job': data['jobs'][4] = deepcopy(data['jobs'][3])
    if change == 'incomplete_page': data['total_count'] = 101
    if change == 'wrong_failed_step': data['jobs'][1]['steps'][0]['name'] = 'Set up job'
    if change == 'preflight_upload_failure':
        data['jobs'][1]['steps'].append(dict(name='Upload diagnostics', conclusion='failure'))
    if change == 'unfinished_job': data['jobs'][4]['status'] = 'in_progress'
    monkeypatch.setattr(budget, 'read_json', lambda *a, **k: data)
    assert budget.producer_attempts([row], 'owner/repo', 'token') == 1


@pytest.mark.parametrize('change', ['cancelled', 'fork', 'branch', 'workflow', 'no_token'])
def test_untrusted_or_manually_stopped_run_never_discounted(monkeypatch, change):
    row, _ = evidence()
    token = 'token'
    if change == 'cancelled': row['conclusion'] = 'cancelled'
    if change == 'fork': row['head_repository']['full_name'] = 'other/repo'
    if change == 'branch': row['head_branch'] = 'topic'
    if change == 'workflow': row['path'] = '.github/workflows/other.yml'
    if change == 'no_token': token = None
    read = Mock()
    monkeypatch.setattr(budget, 'read_json', read)
    assert budget.producer_attempts([row], 'owner/repo', token) == 1
    read.assert_not_called()


def test_status_read_failure_remains_a_safe_stop(monkeypatch):
    from maintenance.github_status import StatusReadUnavailable
    row, _ = evidence()
    monkeypatch.setattr(budget, 'read_json', Mock(side_effect=StatusReadUnavailable('read failed')))
    with pytest.raises(StatusReadUnavailable):
        budget.producer_attempts([row], 'owner/repo', 'token')


def test_preflight_stops_do_not_exhaust_handoff_or_status(monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY', 'owner/repo')
    monkeypatch.setenv('GH_TOKEN', 'token')
    row, data = evidence()
    proofs = {}
    def read(request, **kwargs):
        ident = int(request.full_url.split('/actions/runs/')[1].split('/')[0])
        return proofs[ident]
    monkeypatch.setattr(budget, 'read_json', read)
    rows = [run(k, '2026-12-04T20:01:00Z', ident=i+1) for i, k in enumerate(CONFIG)]
    for i in range(control.policy()['max_attempts']):
        item = deepcopy(row)
        item['id'] += i
        proofs[item['id']] = deepcopy(data)
        for job in proofs[item['id']]['jobs']:
            job['run_id'] = item['id']
        item.update(created_at='2026-12-05T02:45:00Z', updated_at='2026-12-05T03:00:00Z')
        rows.append(item)
    assert control.feature_handoff(CONFIG, rows, DAY, NOW)['dispatch'] == [control.FEATURE]
    assert control.feature_recovery_status(CONFIG, rows, NOW)['state'] == 'ready'
    for proof in proofs.values():
        proof['jobs'][4]['conclusion'] = 'failure'
    assert control.feature_handoff(CONFIG, rows, DAY, NOW) is None
    assert control.feature_recovery_status(CONFIG, rows, NOW)['state'] == 'exhausted'
