"""Verify a failed input-only meta attempt before permitting explicit recovery."""
import os

import requests

from maintenance.resolve_feature_manifest import request_with_retry

LOG_LIMIT = 5_000_000


def read_recovery_log(response):
    chunks = []
    size = 0
    for chunk in response.iter_content(65536):
        size += len(chunk)
        if size > LOG_LIMIT:
            raise RuntimeError('Oorspronkelijk log overschrijdt herstelcontrole')
        chunks.append(chunk)
    return b''.join(chunks).decode('utf-8-sig')


def recovery_contract(model):
    if model == 'a_meta':
        return ('.github/workflows/a__meta_model_production.yml', ('run', 'run-r2'),
                'df, coverage = scoring_inputs(', 'scores opgeslagen in meta_model_scores.',
                'public.meta_model_scores')
    if model == 'xgboost':
        return ('.github/workflows/score_xgboost.yml', ('score-selecties', 'score-selecties-r2'),
                'ready, coverage = scoring_inputs(', 'score(s) werkelijk opgeslagen',
                'public.xgboost_scores')
    raise RuntimeError('Geen gecontroleerd invoerherstel voor dit model')


def verify_input_failure(run, jobs, log, repository, model='a_meta'):
    workflow, _, frame, saved, _ = recovery_contract(model)
    if (run.get('path') != workflow
            or run.get('head_branch') != 'main'
            or run.get('head_repository', {}).get('full_name') != repository
            or run.get('status') != 'completed' or run.get('conclusion') != 'failure'):
        raise RuntimeError('Herstel vereist een afgeronde mislukte meta-run van main')
    if (jobs.get('total_count', 101) > 100
            or any(j.get('status') != 'completed' for j in jobs['jobs'])):
        raise RuntimeError('Oorspronkelijke jobs zijn niet volledig controleerbaar')
    if ('common.model_inputs.InputUnavailable:' not in log
            or frame not in log
            or 'complete snapshots' not in log
            or saved in log):
        raise RuntimeError('Geen bewezen invoerfout vóór scoreopslag; handmatige controle vereist')


def verify_recovery(conn, cutoff, previous, requested_run, env=None, *, model='a_meta'):
    _, job_names, _, _, table = recovery_contract(model)
    env = os.environ if env is None else env
    if (previous.get('status') != 'needs_review'
            or not requested_run.isdecimal()
            or str(previous.get('run_id')) != requested_run):
        raise RuntimeError('Herstel-run komt niet overeen met de onzekere dagregistratie')
    repository = env['GITHUB_REPOSITORY']
    base = f'https://api.github.com/repos/{repository}'
    with requests.Session() as session:
        session.headers.update(Authorization='Bearer '+env['GITHUB_TOKEN'])

        def get(path):
            return request_with_retry(session, base+path, consume=lambda response: response.json())

        run = get(f'/actions/runs/{requested_run}')
        jobs = get(f'/actions/runs/{requested_run}/jobs?per_page=100')
        failed = [j for j in jobs['jobs'] if j['name'] in job_names
                  and j['conclusion'] == 'failure']
        if len(failed) != 1:
            raise RuntimeError('Oorspronkelijke mislukte scoringjob is niet eenduidig')
        log = request_with_retry(session, base+f'/actions/jobs/{int(failed[0]["id"])}/logs',
                                 stream=True, consume=read_recovery_log)
        verify_input_failure(run, jobs, log, repository, model)
    # Hold the existing exclusive scoring lock and shared feature lock throughout.
    # Any stored result, including another model version, requires manual review.
    with conn.cursor() as cur:
        cur.execute(f'SELECT count(*) FROM {table} WHERE datum::date=%s::date', (cutoff,))
        if cur.fetchone()[0] != 0:
            raise RuntimeError(f'Er bestaan al {"meta" if model == "a_meta" else "xgboost"}-scores voor deze datum; herstel geweigerd')
    return dict(previous_run_id=requested_run, previous_status=previous['status'],
                reason='verified_input_failure_before_score_storage')
