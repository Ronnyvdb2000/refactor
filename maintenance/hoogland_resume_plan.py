"""Bounded same-day checkpoint resumes; never repeat publication or delivery."""
from datetime import timedelta
import json
from urllib.parse import quote
from urllib.request import Request, urlopen

from common.pipeline_cycle import PREFIX, matches
from common.source_manifest import moment
from maintenance.source_scan_checkpoint import COOLDOWN_SECONDS, verified_run

WORKFLOW = 'run_01hoogl.yml'


def plan(runs, row, slot, until, now, rules, repository, token, sha, *, opener=urlopen, bot="hoogl", manual=False):
    workflow = "run_01" + bot + ".yml"
    if bot not in ("hoogl", "beurssign") or (manual and bot != "beurssign"):
        raise ValueError("Unsupported checkpoint resume policy")
    result = dict(workflow=workflow, run_id=row['id'], status='ineligible',
                  release_verified=False)
    # Central cycles and explicitly supported manual BeursSignalen scans qualify.
    # Old code, cancellation, reruns and old UTC days remain ineligible.
    if (not repository or not token or not sha or slot.date() != now.date()
            or row.get('head_branch') != 'main'
            or row.get('path') != '.github/workflows/' + workflow
            or row.get('head_sha') != sha
            or row.get('head_repository', {}).get('full_name') != repository
            or row.get('event') != 'workflow_dispatch'
            or row.get('status') != 'completed' or row.get('conclusion') != 'failure'
            or row.get('run_attempt') != 1
            or (not manual and not row.get('display_title', '').startswith(PREFIX + slot.isoformat() + ' | '))
            or (manual and row.get('display_title', '').startswith('Pipeline ')
                and not row.get('display_title', '').startswith('Pipeline resume | '))
            or moment(row['created_at']).date() != now.date()
            or moment(row['created_at']) > now):
        return result
    cycle = [r for r in runs if r.get('head_branch') == 'main'
             and r.get('path', '').split('/')[-1] == workflow
             and (matches(r, slot, until) if not manual else moment(r['created_at']).date() == now.date())]
    spent = sum(int(r.get('run_attempt', 1)) for r in cycle)
    if spent >= rules['max_attempts']:
        return dict(result, status='exhausted', attempts=spent)
    # Wait a full hour after completion and artifact upload, beyond the
    # checkpoint's own one-hour cooldown measured from the provider pause.
    ended = moment(row['updated_at'])
    if not moment(row['created_at']) <= ended <= now:
        return result
    after = ended + timedelta(seconds=COOLDOWN_SECONDS)
    if after.date() != now.date():
        return dict(result, status='day_expired')
    if now < after:
        return dict(result, status='cooldown', resume_after=after.isoformat())
    try:
        options = dict(now=now, opener=opener)
        if bot != 'hoogl':
            options['bot'] = bot
        context = verified_run(repository, token, row['id'], **options)
    except ValueError:
        return dict(result, status='publication_or_identity_unverified')
    request = Request('https://api.github.com/repos/' + quote(repository, safe='/')
                      + '/actions/runs/' + str(row['id']) + '/artifacts?per_page=100',
                      headers={'Authorization': 'Bearer ' + token,
                               'Accept': 'application/vnd.github+json'})
    with opener(request, timeout=30) as response:
        artifacts = json.load(response)
    if artifacts['total_count'] != len(artifacts['artifacts']):
        raise ValueError('Incomplete source checkpoint artifact inventory')
    found = [a for a in artifacts['artifacts'] if a['name'] == context['artifact_name']]
    if len(found) != 1 or found[0].get('expired') is not False:
        return dict(result, status='checkpoint_unavailable')
    # The worker re-verifies provenance, downloads the exact artifact and checks
    # its identity, inputs, observations and actual resume_after before provider IO.
    return dict(result, status='ready', attempt=spent+1,
                resume_run_id=str(row['id']))
