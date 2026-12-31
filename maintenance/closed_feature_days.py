"""Explicit archived partial-day closure; never a new model input or full release."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from common.feature_pipeline import validate_feature_context
from maintenance.github_status import read_json

ROOT = Path(__file__).resolve().parents[1]/'config/closed_feature_days'


def closure(cutoff, runs, now, *, root=ROOT, repository=None, token=None):
    path = root/(cutoff.isoformat()+'.json')
    if not path.exists():
        return None
    entry = json.loads(path.read_text())
    repository = repository or os.environ.get('GITHUB_REPOSITORY')
    if repository != entry.get('repository'):
        return None
    context = entry['manifest']
    encoded = json.dumps(context, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
    if (entry.get('version') != 1 or entry.get('status') != 'closed_partial'
            or entry.get('selection_cutoff') != cutoff.isoformat()
            or cutoff >= now.date() or context.get('selection_cutoff') != cutoff.isoformat()
            or hashlib.sha256(encoded).hexdigest() != entry.get('manifest_canonical_sha256')):
        raise ValueError('Invalid partial-day closure')
    # Validate the archived release at its own observation time. This does not
    # refresh its timestamp or make this old manifest eligible for new scoring.
    generated = datetime.fromisoformat(context['generated_at'])
    if generated > now:
        raise ValueError('Future partial-day evidence')
    validate_feature_context(context, now=generated)
    coverage = context['readiness'].get('source_coverage', {})
    if coverage.get('status') != 'partial':
        raise ValueError('Partial-day closure must preserve source gaps')
    token = token or os.environ.get('GH_TOKEN')
    ident, attempt = int(context['source_run_id']), int(context['source_run_attempt'])
    observed = [r for r in runs if r.get('id') == ident]
    if len(observed) > 1:
        raise ValueError('Ambiguous partial-day source run')
    if not observed:
        if not repository or not token:
            raise ValueError('Partial-day source evidence unavailable')
        request = Request('https://api.github.com/repos/'+quote(repository,safe='/')+
                          '/actions/runs/'+str(ident), headers={
                              'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
        observed = [read_json(request, opener=urlopen)]
    run = observed[0]
    if (not repository or run.get('path') != '.github/workflows/refresh_sel_par.yml'
            or run.get('head_branch') != 'main'
            or run.get('head_repository',{}).get('full_name') != repository
            or run.get('status') != 'completed' or run.get('conclusion') != 'success'
            or run.get('event') != 'workflow_dispatch'
            or run.get('run_attempt') != attempt or run.get('head_sha') != context['source_sha']):
        raise ValueError('Partial-day source provenance differs')
    return dict(status='closed_partial',selection_cutoff=cutoff.isoformat(),
                source_run_id=ident,source_run_attempt=attempt,source_sha=context['source_sha'],
                source_coverage=coverage,rows_written=context['rows_written'],
                release_verified=False,new_feature_build=False)
