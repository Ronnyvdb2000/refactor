"""Explicit source-completion handoff; no database or provider access.

A source requests a new controller run from its final job. The controller
waits for the entire originating run to finish before inspecting the queue.
This avoids both workflow_run delivery dependence and the final-job race.
"""
import argparse
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import quote
from urllib.request import Request, urlopen
from maintenance.github_status import read_json, StatusReadUnavailable


def identity(repository, run_id, attempt):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise ValueError('Invalid source repository')
    if any(not re.fullmatch(r'[1-9][0-9]{0,19}', str(value)) for value in (run_id, attempt)):
        raise ValueError('Invalid source run identity')
    return str(run_id), str(attempt)


def request_next(repository, token, run_id, attempt):
    run_id, attempt = identity(repository, run_id, attempt)
    if not token:
        raise ValueError('Follow-up token ontbreekt')
    body = dict(ref='main', inputs=dict(action='next',
                completed_source_run_id=run_id, completed_source_attempt=attempt))
    request = Request('https://api.github.com/repos/'+quote(repository, safe='/')+
                      '/actions/workflows/pipeline_control.yml/dispatches',
                      data=json.dumps(body).encode(), method='POST',
                      headers={'Authorization': 'Bearer '+token, 'Accept': 'application/vnd.github+json'})
    # Do not retry an uncertain POST. The controller's cron is the fallback.
    with urlopen(request, timeout=30) as response:
        if response.status != 204:
            raise RuntimeError('Start centrale opvolging niet bevestigd')
    return dict(status='requested', source_run_id=run_id, source_run_attempt=attempt,
                model_execution_verified=False)


def wait_for_source(repository, token, run_id, attempt, allowed, *,
                    clock=time.monotonic, pause=time.sleep):
    run_id, attempt = identity(repository, run_id, attempt)
    deadline = clock()+240
    while True:
        request = Request('https://api.github.com/repos/'+quote(repository, safe='/')+
                          '/actions/runs/'+run_id,
                          headers={'Authorization': 'Bearer '+token, 'Accept': 'application/vnd.github+json'})
        run = read_json(request, opener=urlopen)
        path = run.get('path', '')
        if (str(run.get('id')) != run_id
                or path not in {'.github/workflows/'+name for name in allowed}
                or run.get('head_branch') != 'main'
                or run.get('head_repository', {}).get('full_name') != repository
                or run.get('event') != 'workflow_dispatch'
                or not (run.get('display_title', '').startswith(('Pipeline source | ', 'Pipeline recovery | '))
                    or (path == '.github/workflows/run_01beurssign.yml'
                        and run.get('display_title', '').startswith('Pipeline resume | ')))):
            raise ValueError('Onvertrouwde of gewijzigde bronafronding; geen vervolgstap')
        actual_attempt = run.get('run_attempt')
        if type(actual_attempt) is not int or actual_attempt < int(attempt):
            raise ValueError('Onvertrouwde of gewijzigde bronafronding; geen vervolgstap')
        # A queued completion signal may be overtaken by a newer retry. Wait
        # for that latest attempt too; never turn the old signal into success.
        if run['status'] == 'completed':
            if not run.get('conclusion'):
                raise ValueError('Bronafronding zonder resultaat')
            # Failure/cancellation remains in the real snapshot. This is only
            # a completion fence, never a successful-source replacement.
            return dict(status='source_completed', source_run_id=run_id,
                        source_run_attempt=str(actual_attempt), requested_source_attempt=attempt,
                        superseded=actual_attempt > int(attempt), conclusion=run['conclusion'],
                        release_verified=False)
        remaining = deadline-clock()
        if remaining <= 0:
            raise RuntimeError('Bronrun nog niet volledig afgerond; geen vervolgstap')
        pause(min(10, remaining))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wait', action='store_true')
    args = parser.parse_args()
    path = Path('results/pipeline_followup.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    result = dict(status='failed_or_uncertain', release_verified=False)
    try:
        if os.environ.get('GITHUB_REF') != 'refs/heads/main':
            raise ValueError('Bronopvolging vereist main')
        repository, token = os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN']
        if args.wait:
            run_id, attempt = os.getenv('PIPELINE_SOURCE_RUN_ID', ''), os.getenv('PIPELINE_SOURCE_ATTEMPT', '')
            if not run_id and not attempt:
                result = dict(status='not_requested')
            else:
                if os.getenv('PIPELINE_ACTION') != 'next' or os.getenv('PIPELINE_DATE', ''):
                    raise ValueError('Bronopvolging vereist next zonder historische selectiedag')
                allowed = json.loads((Path(__file__).resolve().parents[1]/'config/pipeline_sources.json').read_text())
                result = wait_for_source(repository, token, run_id, attempt, allowed)
        else:
            result = request_next(repository, token, os.environ['GITHUB_RUN_ID'], os.environ['GITHUB_RUN_ATTEMPT'])
        print(json.dumps(result), flush=True)
    except Exception as error:
        # Every --wait failure precedes all dispatch commands, including a
        # rejected identity or completion timeout. A source's POST is never
        # declared safe or retried after an uncertain response.
        if args.wait:
            result.update(status='status_read_failed' if isinstance(error, StatusReadUnavailable)
                          else 'source_fence_failed', submitted=[], pending_dispatch=None)
            if os.getenv('GITHUB_OUTPUT'):
                with open(os.environ['GITHUB_OUTPUT'],'a') as output:
                    output.write('read_only_failure=true\n')
        raise
    finally:
        path.write_text(json.dumps(result, indent=2)+'\n')


if __name__ == '__main__':
    main()
