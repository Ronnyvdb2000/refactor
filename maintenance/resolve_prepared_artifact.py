"""Select a successful provider-preparation artifact from trusted main history.

This never treats a failed feature run as a released feature build. The restored
source checks, prepared-input checksums/expiry and final release checks still run.
"""
from datetime import datetime, timezone
import json
import ast
import base64
import os
from pathlib import Path
import re

import requests

from maintenance.resolve_feature_manifest import request_with_retry

CONTRACT_FILES = frozenset((
    'maintenance/sel_par_prepared.py', 'maintenance/sel_par_direct.py',
    'scripts/bouw_generieke_technicals.py', 'scripts/bouw_generieke_fundamentals.py',
    'common/model_definitions.py', 'common/model_inputs.py', 'common/selection_dates.py'))


def same_preparation_contract(before, after):
    """Only the manifest-publishing function body may differ; never input calculations."""
    def normalized(text):
        tree = ast.parse(text)
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name == 'publish_input_manifest']
        if len(functions) != 1:
            raise ValueError('Publication function missing or ambiguous')
        functions[0].body = [ast.Pass()]
        return ast.dump(tree, include_attributes=False)
    try:
        return normalized(before) == normalized(after)
    except (SyntaxError, ValueError, TypeError):
        return False


def contract_source(payload):
    if (not isinstance(payload, dict) or payload.get('encoding') != 'base64'
            or type(payload.get('size')) is not int or not 0 < payload['size'] <= 1024*1024):
        raise ValueError('Preparation contract source is missing or oversized')
    try:
        raw = base64.b64decode(''.join(payload['content'].split()), validate=True)
        if len(raw) != payload['size']:
            raise ValueError('Preparation contract size mismatch')
        return raw.decode('utf-8')
    except (KeyError, ValueError, TypeError, AttributeError, UnicodeError):
        raise ValueError('Preparation contract source is invalid') from None


def resolve(session, repository, run_id, current_sha, *, now=None):
    if (not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository or '')
            or not re.fullmatch(r'[1-9][0-9]{0,19}', str(run_id))
            or not re.fullmatch(r'[0-9a-f]{40}', current_sha or '')):
        raise ValueError('Invalid preparation source identity')
    base = 'https://api.github.com/repos/' + repository
    def get(path):
        return request_with_retry(session, base + path, consume=lambda response: response.json())
    workflow = get('/actions/workflows/refresh_sel_par.yml')
    run = get('/actions/runs/' + str(run_id))
    stamp = datetime.fromisoformat(run['created_at'].replace('Z', '+00:00'))
    age = ((now or datetime.now(timezone.utc)) - stamp).total_seconds()
    if (str(run['id']) != str(run_id) or run['workflow_id'] != workflow['id']
            or run['status'] != 'completed' or run['head_branch'] != 'main'
            or run['head_repository']['full_name'] != repository
            or run['conclusion'] not in ('success', 'failure', 'timed_out')
            or not re.fullmatch(r'[0-9a-f]{40}', run['head_sha']) or not 0 <= age <= 24*3600):
        raise ValueError('Preparation must be recent and from completed trusted main workflow')
    ancestry = get('/compare/' + run['head_sha'] + '...' + current_sha)
    if ancestry.get('status') not in ('ahead', 'identical'):
        raise ValueError('Preparation code is not an ancestor of current main')
    changed = ancestry.get('files')
    if (not isinstance(changed, list) or len(changed) >= 300
            or any(row['filename'] in CONTRACT_FILES - {'maintenance/sel_par_direct.py'}
                   or row['filename'].startswith('requirements') for row in changed)):
        raise ValueError('Provider input contract changed or comparison is incomplete; prepare again')
    if any(row['filename'] == 'maintenance/sel_par_direct.py' for row in changed):
        path = '/contents/maintenance/sel_par_direct.py?ref='
        before = contract_source(get(path + run['head_sha']))
        after = contract_source(get(path + current_sha))
        if not same_preparation_contract(before, after):
            raise ValueError('Provider input calculations changed; prepare again')
    jobs = get('/actions/runs/' + str(run_id) + '/jobs?per_page=100')
    preparation = [job for job in jobs['jobs'] if job['name'] == 'prepare-r2']
    if (jobs['total_count'] > len(jobs['jobs']) or len(preparation) != 1
            or preparation[0]['status'] != 'completed' or preparation[0]['conclusion'] != 'success'):
        raise ValueError('Successful preparation job is missing or ambiguous')
    name = f"sel-par-prepared-{run['id']}-{run['run_attempt']}"
    listing = get('/actions/runs/' + str(run_id) + '/artifacts?per_page=100')
    artifacts = [row for row in listing['artifacts'] if row['name'] == name and not row['expired']]
    if listing['total_count'] > len(listing['artifacts']) or len(artifacts) != 1:
        raise ValueError('Preparation artifact is missing, expired or ambiguous')
    return dict(run_id=str(run['id']), attempt=run['run_attempt'], source_sha=run['head_sha'],
                artifact_name=name, artifact_id=artifacts[0]['id'], feature_release_verified=False)


def main():
    with requests.Session() as session:
        session.headers.update(Authorization='Bearer ' + os.environ['GH_TOKEN'],
                               Accept='application/vnd.github+json')
        result = resolve(session, os.environ['GITHUB_REPOSITORY'],
                         os.environ['PREPARED_SOURCE_RUN'], os.environ['GITHUB_SHA'])
    target = Path('results/sel_par_reuse_source.json')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2)+'\n')
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        output.write('artifact_name=' + result['artifact_name'] + '\n')
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
