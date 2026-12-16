"""Read-only execution evidence for every paired production R2 workflow.

A successful workflow with a skipped R2 job is never R2 execution evidence.
This report does not qualify investment performance or authorize cutover.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

import requests

from maintenance.audit_project_r2_workflows import ROOT, audit
from maintenance.resolve_feature_manifest import request_with_retry


def routes(inventory):
    rows = inventory['jobs']
    return sorted({(row['workflow'], row['job'] + '-r2') for row in rows
                   if row['status'] == 'guarded_supabase_fallback_route'})


def inspect_run(run, *, repository, sha, now, max_age_hours):
    if run is None:
        return 'missing_run'
    if (run.get('head_repository') or {}).get('full_name') != repository or run.get('head_branch') != 'main':
        return 'untrusted_run'
    if run.get('head_sha') != sha:
        return 'different_revision'
    if run.get('status') != 'completed':
        return 'run_incomplete'
    stamp = datetime.fromisoformat(run['created_at'].replace('Z', '+00:00'))
    if stamp > now or now - stamp > timedelta(hours=max_age_hours):
        return 'stale_run'
    if run.get('conclusion') != 'success':
        return 'workflow_failed'
    return None


def collect(get, inventory, *, repository, sha, now, max_age_hours=48):
    evidence = []
    cache = {}
    for workflow, job in routes(inventory):
        if workflow not in cache:
            payload = get(f'/actions/workflows/{workflow}/runs', {'branch': 'main', 'per_page': 1})
            runs = payload['workflow_runs']
            run = runs[0] if runs else None
            reason = inspect_run(run, repository=repository, sha=sha, now=now,
                                 max_age_hours=max_age_hours)
            jobs = []
            if reason is None:
                # GitHub's unqualified jobs endpoint returns the latest attempt.
                for page in range(1, 11):
                    batch = get(f"/actions/runs/{run['id']}/jobs", {'per_page': 100, 'page': page})['jobs']
                    jobs.extend(batch)
                    if len(batch) < 100:
                        break
                else:
                    raise RuntimeError('Joboverzicht overschrijdt de limiet van tien pagina’s')
            cache[workflow] = run, reason, jobs
        run, reason, jobs = cache[workflow]
        if reason is None:
            matches = [item for item in jobs if item['name'] == job]
            if len(matches) != 1:
                reason = 'missing_or_ambiguous_r2_job'
            elif matches[0]['status'] != 'completed' or matches[0]['conclusion'] != 'success':
                reason = 'r2_job_' + str(matches[0].get('conclusion') or matches[0]['status'])
        evidence.append(dict(workflow=workflow, job=job,
                             status=reason or 'r2_execution_verified',
                             run_id=run['id'] if run else None,
                             url=run.get('html_url') if run else None))
    return dict(inspected_at=now.isoformat(), revision=sha,
                configured_scope='paired_production_routes', routes=evidence,
                all_routes_executed=bool(evidence) and all(
                    row['status'] == 'r2_execution_verified' for row in evidence),
                production_acceptance=False,
                limitations=['Job success requires separate result, input-release, recovery and delivery verification.',
                             'WAIT_DATA does not qualify candidate model quality or investment performance.'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='results/project_r2_workflow_acceptance.json')
    parser.add_argument('--max-age-hours', type=int, default=48)
    args = parser.parse_args()
    if not 1 <= args.max_age_hours <= 168:
        parser.error('Evidence age must be 1..168 hours')
    repository = os.environ.get('GITHUB_REPOSITORY', 'Ronnyvdb2000/refactor')
    session = requests.Session()
    session.headers['Accept'] = 'application/vnd.github+json'
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if token:
        session.headers['Authorization'] = 'Bearer ' + token
    def get(path, params=None):
        return request_with_retry(session, 'https://api.github.com/repos/' + repository + path,
                                  params=params, consume=lambda response: response.json())
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    report = dict(status='inspection_failed', all_routes_executed=False, production_acceptance=False)
    try:
        sha = get('/branches/main')['commit']['sha']
        report = collect(get, audit(ROOT), repository=repository, sha=sha,
                         now=datetime.now(timezone.utc), max_age_hours=args.max_age_hours)
        config = json.loads((ROOT/'config/project_runtime.json').read_text())
        report['configured_backend'] = config['backend']
        report['production_activation'] = config['production_activation']
    except Exception as error:
        report['error_type'] = type(error).__name__
        raise
    finally:
        try:
            output.write_text(json.dumps(report, indent=2)+'\n')
        finally:
            session.close()
    print(json.dumps({key: report[key] for key in ('all_routes_executed', 'configured_backend', 'production_acceptance')}))
    return 0 if report['all_routes_executed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
