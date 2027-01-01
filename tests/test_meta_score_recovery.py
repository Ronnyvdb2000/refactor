from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from maintenance import score_once
from maintenance.meta_score_recovery import verify_input_failure, verify_recovery


def evidence():
    run = dict(path='.github/workflows/a__meta_model_production.yml', head_branch='main',
               head_repository={'full_name': 'owner/repo'}, status='completed', conclusion='failure')
    jobs = dict(total_count=1, jobs=[dict(status='completed')])
    log = ('df, coverage = scoring_inputs(\n'
           'common.model_inputs.InputUnavailable: 0/0 complete snapshots')
    return run, jobs, log


def test_original_input_failure_is_distinguished_from_uncertain_storage():
    run, jobs, log = evidence()
    verify_input_failure(run, jobs, log, 'owner/repo')
    for changed in [log+'\n12 scores opgeslagen in meta_model_scores.',
                    'RuntimeError: Telegram-rapport niet verzonden', '']:
        with pytest.raises(RuntimeError):
            verify_input_failure(run, jobs, changed, 'owner/repo')
    for key, value in [('head_branch', 'feature'), ('status', 'in_progress'), ('conclusion', 'success')]:
        changed = deepcopy(run)
        changed[key] = value
        with pytest.raises(RuntimeError):
            verify_input_failure(changed, jobs, log, 'owner/repo')


def scoring_db(monkeypatch, previous=None):
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [(True,), (True,)]
    cur.rowcount = 1
    monkeypatch.setattr(score_once, 'load_feature_context', lambda: {'selection_cutoff': '2026-12-15', 'source_run_id':'123',
                                                               'source_run_attempt':'1', 'source_sha':'a'*40})
    released = {'scoring': {'a_meta': previous}} if previous else {}
    monkeypatch.setattr(score_once, 'assert_ready', lambda *args: released)
    return conn, cur


def test_input_failure_does_not_create_running_or_uncertain_marker(monkeypatch):
    conn, cur = scoring_db(monkeypatch)
    runner = MagicMock(return_value=SimpleNamespace(returncode=1))
    with pytest.raises(RuntimeError, match='dagregistratie behouden'):
        score_once.score(conn, '2026-12-15', 'a_meta', ['cmd'], runner)
    runner.assert_called_once_with(['cmd', '--check-only'], check=False)
    assert not any(c.args[0].startswith('UPDATE') for c in cur.execute.call_args_list)


def test_successful_preflight_precedes_marker_and_real_scoring(monkeypatch):
    conn, cur = scoring_db(monkeypatch)
    runner = MagicMock(return_value=SimpleNamespace(returncode=0))
    assert score_once.score(conn, '2026-12-15', 'a_meta', ['cmd'], runner) == 0
    assert [c.args[0] for c in runner.call_args_list] == [['cmd', '--check-only'], ['cmd']]
    updates = [c.args[1][0].adapted['a_meta']['status'] for c in cur.execute.call_args_list
               if c.args[0].startswith('UPDATE')]
    assert updates == ['running', 'completed']


def test_verified_recovery_preserves_original_attempt_in_audit(monkeypatch):
    conn, cur = scoring_db(monkeypatch, {'status': 'needs_review', 'run_id': '42'})
    audit = {'previous_run_id': '42', 'reason': 'verified_input_failure_before_score_storage'}
    monkeypatch.setattr('maintenance.meta_score_recovery.verify_recovery', lambda *args: audit)
    runner = MagicMock(return_value=SimpleNamespace(returncode=0))
    score_once.score(conn, '2026-12-15', 'a_meta', ['cmd'], runner, recovery_run='42')
    updates = [c.args[1][0].adapted['a_meta'] for c in cur.execute.call_args_list
               if c.args[0].startswith('UPDATE')]
    assert all(u['recovery'] == audit for u in updates)


def test_uncertain_previous_attempt_still_requires_explicit_recovery(monkeypatch):
    conn, _ = scoring_db(monkeypatch, {'status': 'needs_review', 'run_id': '42'})
    runner = MagicMock()
    with pytest.raises(RuntimeError, match='handmatig herstel'):
        score_once.score(conn, '2026-12-15', 'a_meta', ['cmd'], runner)
    runner.assert_not_called()


def test_existing_scores_and_mismatched_run_block_recovery(monkeypatch):
    run, jobs, log = evidence()
    jobs['jobs'][0].update(id=7, name='run-r2', conclusion='failure')
    responses = [MagicMock(), MagicMock(), MagicMock()]
    responses[0].json.return_value = run
    responses[1].json.return_value = jobs
    responses[2].content = log.encode()
    responses[2].text = log
    responses[2].iter_content.return_value = [log.encode()]
    session = MagicMock()
    session.get.side_effect = responses
    manager = MagicMock()
    manager.__enter__.return_value = session
    monkeypatch.setattr('maintenance.meta_score_recovery.requests.Session', lambda: manager)
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value = (1,)
    env = dict(GITHUB_REPOSITORY='owner/repo', GITHUB_TOKEN='test')
    previous = dict(status='needs_review', run_id='42')
    with pytest.raises(RuntimeError, match='komen|overeen'):
        verify_recovery(conn, '2026-12-15', previous, '43', env)
    session.get.assert_not_called()
    with pytest.raises(RuntimeError, match='al meta-scores'):
        verify_recovery(conn, '2026-12-15', previous, '42', env)


@pytest.mark.parametrize('valid', [True, False])
def test_model_check_only_never_stores_scores_or_sends_messages(monkeypatch, valid):
    import pandas as pd
    import numpy as np
    from meta_models import a_meta_model_score as meta
    from common.model_inputs import InputUnavailable
    conn = MagicMock()
    telegram = MagicMock()
    frame = pd.DataFrame([dict(ticker='SAFE', strategie='source', koers=12)])
    monkeypatch.setattr(meta, 'SUPABASE_DB_URL', 'offline')
    monkeypatch.setattr(meta, 'project_connect', lambda *args: conn)
    monkeypatch.setattr(meta, 'haal_laatste_model', lambda *args: {'versie': 'test', 'horizon_dagen': 20})
    monkeypatch.setattr(meta, 'model_parameters', lambda *args: ([], [], [], []))
    monkeypatch.setattr(meta, 'haal_selecties', lambda *args: (frame, '2026-12-15'))
    def checked(*args, **kwargs):
        if not valid:
            raise InputUnavailable('0/0 complete snapshots')
        return frame, []
    monkeypatch.setattr(meta, 'scoring_inputs', checked)
    monkeypatch.setattr(meta, 'predict_scores', lambda *args: np.array([1.0]))
    monkeypatch.setattr(meta, 'send_telegram', telegram)
    monkeypatch.setattr('sys.argv', ['meta', '--check-only'])
    if valid:
        assert meta.main() == 0
    else:
        with pytest.raises(SystemExit) as exc:
            meta.main()
        assert exc.value.code == 1
    conn.cursor.assert_not_called()
    conn.commit.assert_not_called()
    telegram.assert_not_called()


def test_xgboost_recovery_requires_its_own_workflow_and_input_trace():
    run, jobs, log = evidence()
    run['path'] = '.github/workflows/score_xgboost.yml'
    log = log.replace('df, coverage', 'ready, coverage')
    verify_input_failure(run, jobs, log, 'owner/repo', model='xgboost')
    for wrong in [log+'\n1 score(s) werkelijk opgeslagen', log.replace('ready, coverage', 'df, coverage')]:
        with pytest.raises(RuntimeError):
            verify_input_failure(run, jobs, wrong, 'owner/repo', model='xgboost')
    with pytest.raises(RuntimeError):
        verify_input_failure(run, jobs, log, 'owner/repo')


@pytest.mark.parametrize('stored', [0, 1])
def test_xgboost_recovery_checks_original_job_and_empty_score_table(monkeypatch, stored):
    run, jobs, log = evidence()
    run['path'] = '.github/workflows/score_xgboost.yml'
    jobs['jobs'][0].update(id=7, name='score-selecties-r2', conclusion='failure')
    log = log.replace('df, coverage', 'ready, coverage')
    session = MagicMock()
    responses = [MagicMock(), MagicMock(), MagicMock()]
    responses[0].json.return_value = run
    responses[1].json.return_value = jobs
    responses[2].iter_content.return_value = [log.encode()]
    session.get.side_effect = responses
    manager = MagicMock(); manager.__enter__.return_value = session
    monkeypatch.setattr('maintenance.meta_score_recovery.requests.Session', lambda: manager)
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (stored,)
    args = (conn, '2026-12-15', dict(status='needs_review', run_id='42'), '42',
            dict(GITHUB_REPOSITORY='owner/repo', GITHUB_TOKEN='test'))
    if stored:
        with pytest.raises(RuntimeError, match='al xgboost-scores'):
            verify_recovery(*args, model='xgboost')
    else:
        audit = verify_recovery(*args, model='xgboost')
        assert audit['previous_run_id'] == '42'
    cur.execute.assert_called_once_with(
        'SELECT count(*) FROM public.xgboost_scores WHERE datum::date=%s::date', ('2026-12-15',))


def test_xgboost_route_forwards_explicit_recovery_only():
    from maintenance.project_r2_daily_step import plan
    # The recovery id remains a separate argv value; it is never shell evaluated.
    operations = plan('xgboost-score', {'RECOVERY_INPUT_RUN':'42'})
    assert operations[-1] == ('maintenance.score_once', ['xgboost', '--recover-input-failure-run', '42'])
