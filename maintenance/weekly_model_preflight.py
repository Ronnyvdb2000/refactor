"""Gate weekly model work before writer admission; pin the accepted feature run.

Workflow-level concurrency serializes this history check and the model jobs.
Only a successful training job satisfies the week, never a skipped workflow.
Manual invocations deliberately bypass the weekly completion gate.
"""
from datetime import datetime, timedelta, timezone
import argparse
import json
import os
from pathlib import Path
from urllib.parse import quote

import requests


def weekly_slot(now, hour):
    now = now.astimezone(timezone.utc)
    sunday = now.date() - timedelta(days=(now.weekday() + 1) % 7)
    slot = datetime.combine(sunday, datetime.min.time(), timezone.utc).replace(hour=hour, minute=15)
    return slot


def completed_week(session, repository, workflow, job_names, slot, current_run):
    base = f'https://api.github.com/repos/{repository}'
    def get(path):
        response = session.get(base + path, timeout=30)
        response.raise_for_status()
        return response.json()
    # Use created-time filtering so old reruns cannot satisfy the current week.
    since = quote(slot.isoformat(), safe='')
    for page in range(1, 6):
        runs = get(f'/actions/workflows/{quote(workflow, safe="")}/runs?branch=main&status=success'
                   f'&created=%3E%3D{since}&per_page=100&page={page}')['workflow_runs']
        for run in runs:
            if run.get('event') == 'workflow_dispatch':
                # A manual partial-horizon experiment cannot consume the automatic week.
                continue
            if str(run['id']) == str(current_run):
                continue
            if (run['head_branch'] != 'main' or run['head_repository']['full_name'] != repository
                    or run['status'] != 'completed' or run['conclusion'] != 'success'):
                raise ValueError('Untrusted weekly workflow history')
            if datetime.fromisoformat(run['created_at'].replace('Z', '+00:00')) < slot:
                continue
            jobs = get(f'/actions/runs/{int(run["id"])}/jobs?per_page=100')
            if jobs['total_count'] > 100:
                raise ValueError('Weekly job history exceeds bounded check')
            if any(j['name'] in job_names and j['conclusion'] == 'success' for j in jobs['jobs']):
                return True
        if len(runs) < 100:
            return False
    raise ValueError('Weekly run history exceeds bounded check')


def prepare(session, env, now):
    slot = weekly_slot(now, int(env['WEEKLY_HOUR']))
    if env.get('GITHUB_EVENT_NAME') != 'workflow_dispatch' and now < slot:
        return dict(due='false')
    if env.get('GITHUB_EVENT_NAME') != 'workflow_dispatch' and completed_week(
            session, env['GITHUB_REPOSITORY'], env['WEEKLY_WORKFLOW'],
            env['WEEKLY_JOB_NAMES'].split(','), slot, env['GITHUB_RUN_ID']):
        return dict(due='false')
    # Same provenance/content guards as the durable consumer, without SQL/R2.
    from maintenance.resolve_feature_manifest import resolve
    from common.feature_pipeline import validate_feature_context
    payload, expected = resolve(session, env['GITHUB_REPOSITORY'], env.get('FEATURE_EXPECTED_RUN_ID'))
    validate_feature_context(json.loads(payload), now=now)
    return dict(due='true', **expected)


def consumer_ready(session, env):
    """A weekly no-op must not launch another database evaluation."""
    if env.get('GITHUB_EVENT_NAME') != 'workflow_run':
        return True
    event = json.loads(Path(env['GITHUB_EVENT_PATH']).read_text())['workflow_run']
    names = {'XLightGBM V2 Trading Model': {'LightGBM V2 Training'},
             'CatBoost V1 - wekelijkse kandidaat-evaluatie': {'evaluate', 'evaluate-r2'}}
    if event['name'] not in names:
        return True
    if (event['conclusion'] != 'success' or event['head_branch'] != 'main'
            or event['head_repository']['full_name'] != env['GITHUB_REPOSITORY']):
        raise ValueError('Untrusted model completion')
    response = session.get(f"https://api.github.com/repos/{env['GITHUB_REPOSITORY']}"
                           f"/actions/runs/{int(event['id'])}/jobs?per_page=100", timeout=30)
    response.raise_for_status()
    jobs = response.json()
    if jobs['total_count'] > 100:
        raise ValueError('Model jobs exceed bounded check')
    return any(j['name'] in names[event['name']] and j['conclusion'] == 'success'
               for j in jobs['jobs'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--consumer", action="store_true")
    args = parser.parse_args()
    with requests.Session() as session:
        session.headers.update(Authorization=f"Bearer {os.environ['GITHUB_TOKEN']}",
                               Accept='application/vnd.github+json')
        outputs = (dict(admitted=str(consumer_ready(session, os.environ)).lower()) if args.consumer
                   else prepare(session, os.environ, datetime.now(timezone.utc)))
    if os.getenv('GITHUB_OUTPUT'):
        with Path(os.environ['GITHUB_OUTPUT']).open('a') as output:
            for key, value in outputs.items():
                output.write(f'{key}={value}\n')
    print(json.dumps(outputs), flush=True)


if __name__ == '__main__':
    main()
