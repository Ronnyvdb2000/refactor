"""Wait for GitHub source runs before joining the exclusive R2 writer queue.

This is an advisory GitHub-only check, never a data-release proof. The worker
must still check durable source manifests and current source runs after restore.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time

from maintenance.refresh_sel_par import get_runs, readiness, selection_cutoff, sources


def wait(repository, token, cutoff, minutes, *, clock=time.monotonic, pause=time.sleep):
    if type(minutes) is not int or not 0 <= minutes <= 240:
        raise ValueError('Source preflight wait must be 0..240 minutes')
    deadline=clock()+minutes*60
    config=sources()
    while True:
        report=readiness(config,get_runs(repository,token,cutoff),cutoff)
        print(json.dumps(dict(status='waiting_for_sources' if report['missing'] or report['active'] else 'ready',
                              selection_cutoff=str(cutoff),
                              remaining_seconds=max(0,round(deadline-clock())),
                              r2_writer_requested=False, **report)),flush=True)
        if not report['missing'] and not report['active']:
            return report
        remaining=deadline-clock()
        if remaining <= 0:
            if report['active']:
                raise RuntimeError('Bronruns nog actief; R2-schrijfplek niet aangevraagd')
            # Missing/failed scans are still assessed and reported by the real
            # worker. Preflight cannot validate registered durable snapshots.
            return report
        pause(min(30,remaining))


def main():
    started=datetime.now(timezone.utc)
    cutoff=selection_cutoff(started)
    path=Path('results/project_r2_source_preflight.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    report=dict(status='running',started_at=started.isoformat(),selection_cutoff=str(cutoff),
                github_only=True,release_verified=False)
    try:
        minutes=int(os.getenv('SOURCE_WAIT') or '0')
        report['sources']=wait(os.environ['GITHUB_REPOSITORY'],os.environ['GH_TOKEN'],cutoff,minutes)
        report['status']='ready_for_durable_source_check'
        with open(os.environ['GITHUB_OUTPUT'],'a') as output:
            output.write('started_at='+started.isoformat()+'\n')
    except BaseException as error:
        report.update(status='blocked',error_type=type(error).__name__)
        raise
    finally:
        path.write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
