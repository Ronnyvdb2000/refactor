"""Remove only the explicitly approved 77 failed runs of one deleted workflow."""
import json
import os
from pathlib import Path
import time
import urllib.request

WORKFLOW=384865258
PATH='.github/workflows/tradingagents_workflow_addition.yml'
REQUEST=Path('config/retired_workflow_cleanup_request.json')
REPORT=Path('results/retired_workflow_cleanup.json')


def validate(request,runs,root=Path('.')):
    if (request.get('workflow_id')!=WORKFLOW or request.get('delete_failed_runs') is not True
            or request.get('expected_runs')!=77 or root.joinpath(PATH).exists()):
        raise ValueError('Exact retired-workflow deletion authorization required')
    if len(runs)!=77 or len({r['id'] for r in runs})!=77:
        raise ValueError('Retired run inventory changed')
    if any(r['workflow_id']!=WORKFLOW or r['status']!='completed' or r['conclusion']!='failure' for r in runs):
        raise ValueError('Only the approved completed failed runs may be removed')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def main():
    if os.environ.get('GITHUB_REPOSITORY')!='Ronnyvdb2000/refactor':raise ValueError('Wrong repository')
    if os.environ.get('GITHUB_REF')!='refs/heads/main':raise ValueError('Main-only cleanup')
    root='https://api.github.com/repos/Ronnyvdb2000/refactor'
    opener=urllib.request.build_opener(NoRedirect())
    def call(method,path):
        headers={'Authorization':'Bearer '+os.environ['GH_TOKEN'],'Accept':'application/vnd.github+json',
                 'Cache-Control':'no-cache','X-GitHub-Api-Version':'2022-11-28'}
        with opener.open(urllib.request.Request(root+path,headers=headers,method=method),timeout=30) as response:
            raw=response.read()
            return json.loads(raw) if raw else None
    request=json.loads(REQUEST.read_text())
    result=call('GET','/actions/workflows/'+str(WORKFLOW)+'/runs?per_page=100')
    runs=result['workflow_runs']
    if result['total_count']!=len(runs):raise ValueError('Incomplete retired run inventory')
    validate(request,runs)
    report=dict(workflow_id=WORKFLOW,removed_file=PATH,status='approved',deleted=[],
        original_runs=[{k:r[k] for k in ('id','workflow_id','head_sha','status','conclusion','created_at','html_url')}
                       for r in runs])
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(report,indent=2)+'\n')
    for row in runs:
        call('DELETE','/actions/runs/'+str(row['id']))
        report['deleted'].append(row['id'])
        REPORT.write_text(json.dumps(report,indent=2)+'\n')
        time.sleep(1.05)
    # A deleted registration can return 404 after its last run disappears.
    try:
        remaining=call('GET','/actions/workflows/'+str(WORKFLOW)+'/runs?per_page=100')
        if remaining['total_count']!=0:raise ValueError('Retired runs remain')
    except urllib.error.HTTPError as error:
        if error.code!=404:raise
    report['status']='removed_77_obsolete_failed_runs'
    REPORT.write_text(json.dumps(report,indent=2)+'\n')
    print('Removed all 77 approved obsolete failed runs',flush=True)


if __name__=='__main__':main()
