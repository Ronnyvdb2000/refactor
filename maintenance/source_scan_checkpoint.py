"""Same-day source checkpoints; only verified unpublished runs may resume."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from urllib.parse import quote
from urllib.request import Request, urlopen

from common.source_manifest import digest, moment
from maintenance.project_r2_combi import identity

CHECKPOINT = Path('prepared-source/hoogland_checkpoint.json')
RESUME = Path('resume-source/hoogland_checkpoint.json')
CONTEXT = Path('prepared-source/resume_context.json')
COOLDOWN_SECONDS = 3600


class PreparationPaused(RuntimeError):
    """A saved collection is incomplete and must never be published."""


def verified_run(repository, token, run_id, *, now=None, opener=urlopen, bot="hoogl"):
    """Read GitHub before downloading an artifact; never infer unpublished state."""
    if bot not in ("hoogl", "beurssign"):
        raise ValueError("Unsupported checkpoint bot")
    job_bot = "bot-01hoogl" if bot == "hoogl" else "bot-01beurssig"
    now = now or datetime.now(timezone.utc)
    if identity()['GITHUB_RUN_ATTEMPT'] != '1':
        raise ValueError('Resume requires a new workflow dispatch, not a rerun')
    if not re.fullmatch(r'[1-9][0-9]{0,19}', str(run_id)):
        raise ValueError('Invalid source resume run ID')
    base = 'https://api.github.com/repos/' + quote(repository, safe='/') + '/actions/runs/' + str(run_id)
    def read(url):
        request = Request(url, headers={'Authorization': 'Bearer '+token,
                          'Accept': 'application/vnd.github+json'})
        with opener(request, timeout=30) as response:
            return json.load(response)
    run = read(base)
    if (str(run['id']) != str(run_id) or run['head_branch'] != 'main'
            or run['head_sha'] != identity()['GITHUB_SHA']
            or run['path'] != '.github/workflows/run_01' + bot + '.yml'
            or run['event'] != 'workflow_dispatch' or run['status'] != 'completed'
            or run['conclusion'] != 'failure' or run['run_attempt'] != 1
            or moment(run['created_at']).date() != now.date()
            or moment(run['created_at']) > now
            or str(run_id) == identity()['GITHUB_RUN_ID']):
        raise ValueError('Resume requires a failed same-day main run on the same code, without reruns')
    jobs = read(base+'/jobs?filter=latest&per_page=100')
    if jobs['total_count'] != len(jobs['jobs']):
        raise ValueError('Incomplete resume job history')
    by_name = {job['name']: job for job in jobs['jobs']}
    required = {'prepare-source-r2': 'failure', job_bot+'-r2': 'skipped',
                'report-source-r2': 'skipped', job_bot: 'skipped'}
    for name, conclusion in required.items():
        job = by_name.get(name, {})
        if job.get('status') != 'completed' or job.get('conclusion') != conclusion:
            raise ValueError('Resume is forbidden after attempted or uncertain publication/delivery')
    return dict(identity=dict(GITHUB_SHA=run['head_sha'], GITHUB_RUN_ID=str(run_id),
                              GITHUB_RUN_ATTEMPT='1'),
                artifact_name='source-'+bot+'-resume-'+str(run_id)+'-1')


def load_checkpoint(path, *, expected_identity, inputs, now=None, bot="hoogl"):
    if bot not in ("hoogl", "beurssign"):
        raise ValueError("Unsupported checkpoint bot")
    now = now or datetime.now(timezone.utc)
    envelope = json.loads(path.read_text())
    payload = envelope['payload']
    paused = moment(payload['paused_at'])
    after = moment(payload['resume_after'])
    if (envelope['sha256'] != digest(payload) or payload['version'] != 1
            or payload['bot'] != bot or payload['status'] != 'paused'
            or payload['identity'] != expected_identity
            or expected_identity['GITHUB_SHA'] != identity()['GITHUB_SHA']
            or payload['inputs'] != inputs or payload['day'] != str(now.date())
            or paused.date() != now.date() or paused > now
            or after != paused + timedelta(seconds=COOLDOWN_SECONDS)):
        raise ValueError('Checkpoint code, identity, inputs, date or digest changed')
    if now < after:
        raise ValueError('Yahoo cooldown has not elapsed; no requests allowed')
    origin = payload.get('origin_identity')
    if (not isinstance(origin, dict) or set(origin) != set(expected_identity)
            or origin.get('GITHUB_SHA') != expected_identity['GITHUB_SHA']
            or origin.get('GITHUB_RUN_ATTEMPT') != '1'
            or not re.fullmatch(r'[1-9][0-9]{0,19}', origin.get('GITHUB_RUN_ID', ''))
            or not isinstance(payload.get('records'), dict)):
        raise ValueError('Invalid checkpoint origin or observation collection')
    allowed = {t for row in inputs['universe'] for t in row['tickers']}
    if bot == 'beurssign':
        from strats.bot_01beurssign import is_us_beurs
        allowed = {json.dumps([t, is_us_beurs(row['file'])])
                   for row in inputs['universe'] for t in row['tickers']}
    for ticker, row in payload['records'].items():
        if not isinstance(row, dict) or set(row) != {'signal', 'observed_at'}:
            raise ValueError('Invalid checkpoint record')
        observed = moment(row['observed_at'])
        if ticker not in allowed or observed.date() != now.date() or observed > paused:
            raise ValueError('Invalid checkpoint observation')
    return payload


def save_checkpoint(*, records, inputs, origin, now=None, bot="hoogl", path=None):
    if bot not in ("hoogl", "beurssign"):
        raise ValueError("Unsupported checkpoint bot")
    path = path or CHECKPOINT
    now = now or datetime.now(timezone.utc)
    payload = dict(version=1, bot=bot, status='paused', day=str(now.date()),
                   identity=identity(), origin_identity=origin, inputs=inputs, records=records,
                   paused_at=now.isoformat(),
                   resume_after=(now+timedelta(seconds=COOLDOWN_SECONDS)).isoformat())
    envelope = dict(payload=payload, sha256=digest(payload))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(envelope, allow_nan=False)+'\n')
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--bot', choices=('hoogl', 'beurssign'), default='hoogl')
    args = parser.parse_args()
    if os.getenv('GITHUB_REF') != 'refs/heads/main':
        raise ValueError('Source resume requires main')
    context = verified_run(os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'], args.run_id, bot=args.bot)
    CONTEXT.parent.mkdir(parents=True, exist_ok=True)
    CONTEXT.write_text(json.dumps(context)+'\n')
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        output.write('artifact_name='+context['artifact_name']+'\n')


if __name__ == '__main__':
    main()
