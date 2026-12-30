"""Conservative accounting for feature attempts that stopped before any producer."""
from urllib.parse import quote
from urllib.request import Request, urlopen

from maintenance.github_status import read_json


def preflight_only(run, repository, token):
    """Prove the latest attempt never started a feature or preparation job."""
    ident, attempt = run.get('id'), run.get('run_attempt')
    if (not repository or not token or type(ident) is not int or ident <= 0
            or type(attempt) is not int or attempt <= 0
            or run.get('path') != '.github/workflows/refresh_sel_par.yml'
            or run.get('head_branch') != 'main'
            or run.get('head_repository', {}).get('full_name') != repository
            or not run.get('head_sha')
            or run.get('status') != 'completed'
            or run.get('conclusion') != 'failure'):
        return False
    request = Request('https://api.github.com/repos/' + quote(repository, safe='/')
                      + f'/actions/runs/{ident}/attempts/{attempt}/jobs?per_page=100',
                      headers={'Authorization': 'Bearer ' + token,
                               'Accept': 'application/vnd.github+json'})
    data = read_json(request, opener=urlopen)
    jobs = data.get('jobs', [])
    expected = {'backend': 'success', 'source-preflight': 'failure',
                'refresh': 'skipped', 'prepare-r2': 'skipped', 'refresh-r2': 'skipped'}
    if data.get('total_count') != len(expected) or len(jobs) != len(expected):
        return False
    if {j.get('name') for j in jobs} != set(expected):
        return False
    for job in jobs:
        if (job.get('run_id') != ident or job.get('run_attempt') != attempt
                or job.get('head_sha') != run['head_sha']
                or job.get('status') != 'completed'
                or job.get('conclusion') != expected[job['name']]):
            return False
    preflight = next(j for j in jobs if j['name'] == 'source-preflight')
    failed = [s.get('name') for s in preflight.get('steps', [])
              if s.get('conclusion') == 'failure']
    return failed == ['Wait for GitHub source runs without taking the R2 writer']


def producer_attempts(runs, repository=None, token=None):
    """Discount only the latest proven preflight stop; older attempts still count."""
    return sum(max(0, int(r.get('run_attempt', 1)) -
                   int(preflight_only(r, repository, token))) for r in runs)
