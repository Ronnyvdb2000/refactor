"""Gate periodic model work before writer admission; pin the accepted feature run.

Workflow-level concurrency serializes this history check and the model jobs.
Only a successful training job satisfies the period, never a skipped workflow.
Manual and code-push invocations deliberately bypass the period completion gate.
The original weekly environment names remain compatible with existing workflows.
"""
from datetime import datetime, timedelta, timezone
import argparse
import json
import os
from pathlib import Path
from urllib.parse import quote

import requests

from maintenance.resolve_feature_manifest import request_with_retry


def weekly_slot(now, hour):
    return model_slot(now, 'weekly', hour, 15)


def model_slot(now, cadence, hour, minute):
    """Keep the existing UTC frequency; delayed builds catch up the latest slot."""
    now = now.astimezone(timezone.utc)
    slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if cadence == 'weekly':
        return slot - timedelta(days=(now.weekday() + 1) % 7)
    if cadence not in ('daily', 'weekdays'):
        raise ValueError('Unknown model cadence')
    if now < slot:
        slot -= timedelta(days=1)
    while cadence == 'weekdays' and slot.weekday() >= 5:
        slot -= timedelta(days=1)
    return slot


def completed_week(session, repository, workflow, job_names, slot, current_run):
    base = f'https://api.github.com/repos/{repository}'
    def get(path):
        return request_with_retry(session, base + path, consume=lambda response: response.json())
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


def skipped(reason):
    # A green preflight only means the decision succeeded, not that training ran.
    print('Modelwerk overgeslagen: '+reason, flush=True)
    summary = os.getenv('GITHUB_STEP_SUMMARY')
    if summary:
        try:
            with Path(summary).open('a', encoding='utf-8') as output:
                output.write('\nModelwerk: **overgeslagen** — '+reason+
                             '. Geen training of nieuw modelrapport uitgevoerd.\n')
        except OSError:
            print('::warning::Reden voor overslaan kon niet aan de jobsummary worden toegevoegd', flush=True)
    return dict(due='false')


def prepare(session, env, now):
    cadence = env.get('MODEL_CADENCE', 'weekly')
    hour = int(env.get('MODEL_HOUR', env.get('WEEKLY_HOUR', '0')))
    minute = int(env.get('MODEL_MINUTE', '15'))
    slot = model_slot(now, cadence, hour, minute)
    explicit = env.get('GITHUB_EVENT_NAME') in ('workflow_dispatch', 'push')
    if not explicit and now < slot:
        return skipped('gepland uitvoermoment nog niet bereikt')
    if not explicit and completed_week(
            session, env['GITHUB_REPOSITORY'], env['WEEKLY_WORKFLOW'],
            env['WEEKLY_JOB_NAMES'].split(','), slot, env['GITHUB_RUN_ID']):
        return skipped('modelwerk voor deze periode is al voltooid')
    if not explicit and cadence in ('daily', 'weekdays') and now.date() <= slot.date():
        # Production features only publish closed UTC days. At the evening
        # model boundary this day's input cannot exist yet; completion of the
        # next feature build will retry the same unconsumed model period.
        return skipped('wachten op afgesloten UTC-modeldag '+slot.date().isoformat()
                       +'; model niet gestart; passende featureafronding probeert opnieuw')
    # Same provenance/content guards as the durable consumer, without SQL/R2.
    from maintenance.resolve_feature_manifest import resolve, FeatureBuildUnavailable
    from common.feature_pipeline import validate_feature_context
    try:
        payload, expected = resolve(session, env['GITHUB_REPOSITORY'], env.get('FEATURE_EXPECTED_RUN_ID'))
    except FeatureBuildUnavailable as error:
        if env.get('GITHUB_EVENT_NAME') != 'push':
            raise
        return skipped(f'wachten op geslaagde featurebouw; bronrun {error.run_id} '
                       f'heeft resultaat {error.conclusion}; geen training uitgevoerd')
    context = validate_feature_context(json.loads(payload), now=now)
    if not explicit and cadence in ('daily', 'weekdays'):
        from datetime import date
        source_day = date.fromisoformat(context['selection_cutoff'])
        if source_day < slot.date():
            raise ValueError(
                'Featurebouw is ouder dan de geplande modeldag: '
                f'verwacht={slot.date().isoformat()}, cutoff={source_day.isoformat()}, '
                f'gegenereerd={context["generated_at"]}, '
                f'bronrun={expected["source_run_id"]}, '
                f'poging={expected["source_run_attempt"]}. '
                'Model niet gestart; passende featureafronding probeert opnieuw. '
                'Controleer de gesloten broncyclus en featurebouw in de centrale sturing.')
        if source_day > slot.date():
            # Never consume tomorrow's data as catch-up for a missed older slot.
            return skipped('feature-invoer hoort bij een latere modeldag')
    return dict(due='true', **expected)


def consumer_ready(session, env):
    """A model no-op must not launch another database evaluation."""
    if env.get('GITHUB_EVENT_NAME') != 'workflow_run':
        return True
    event = json.loads(Path(env['GITHUB_EVENT_PATH']).read_text())['workflow_run']
    names = {'XLightGBM V2 Trading Model': {'LightGBM V2 Training'},
             'CatBoost V1 - wekelijkse kandidaat-evaluatie': {'evaluate', 'evaluate-r2'},
             'A Meta-labeling Classifier': {'classifier', 'classifier-r2'}}
    if event['name'] not in names:
        return True
    if (event['conclusion'] != 'success' or event['head_branch'] != 'main'
            or event['head_repository']['full_name'] != env['GITHUB_REPOSITORY']):
        raise ValueError('Untrusted model completion')
    jobs = request_with_retry(session, f"https://api.github.com/repos/{env['GITHUB_REPOSITORY']}"
                              f"/actions/runs/{int(event['id'])}/jobs?per_page=100",
                              consume=lambda response: response.json())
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
