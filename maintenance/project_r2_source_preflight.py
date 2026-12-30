"""Wait for GitHub source runs before joining the exclusive R2 writer queue.

This is an advisory GitHub-only check, never a data-release proof. The worker
must still check durable source manifests and current source runs after restore.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time

from maintenance.source_repair_policy import manual_partial_repair
from maintenance.refresh_sel_par import get_runs, readiness, selection_cutoff, sources


class SourcePreflightBlocked(RuntimeError):
    def __init__(self, message, sources):
        super().__init__(message)
        self.sources = sources


def wait(repository, token, cutoff, minutes, *, require_all=True, clock=time.monotonic, pause=time.sleep):
    if type(minutes) is not int or not 0 <= minutes <= 240:
        raise ValueError('Source preflight wait must be 0..240 minutes')
    deadline=clock()+minutes*60
    config=sources()
    while True:
        report=readiness(config,get_runs(repository,token,cutoff),cutoff)
        waiting=bool(report['active'] or (require_all and (report['missing'] or report['failed_sources'])))
        status='waiting_for_sources' if waiting else ('sources_drained' if report['missing'] or report['failed_sources'] else 'ready')
        print(json.dumps(dict(status=status,
                              selection_cutoff=str(cutoff),
                              remaining_seconds=max(0,round(deadline-clock())),
                              r2_writer_requested=False, **report)),flush=True)
        if not report['active'] and (not require_all or not (report['missing'] or report['failed_sources'])):
            return report
        # Missing/failed sources cannot become ready while the controller yields
        # to this feature run. Stop before taking the writer so it can schedule them.
        if require_all and not report['active'] and (report['missing'] or report['failed_sources']):
            raise SourcePreflightBlocked('Onvolledige brondekking; geef centrale bronplanning vrij', report)
        remaining=deadline-clock()
        if remaining <= 0:
            if report['active']:
                raise SourcePreflightBlocked('Bronruns nog actief; R2-schrijfplek niet aangevraagd', report)
            raise SourcePreflightBlocked('Onvolledige brondekking; R2-schrijfplek niet aangevraagd', report)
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
        # A manual repair drains current writers; it must not wait for missing
        # scans which the central planner deliberately defers for that repair.
        require_all=(os.getenv('GITHUB_EVENT_NAME')!='workflow_dispatch'
                     or (bool(getattr(sources(), 'suspended_sources', []))
                         and not manual_partial_repair(os.environ)))
        report['require_all_sources']=require_all
        report['sources']=wait(os.environ['GITHUB_REPOSITORY'],os.environ['GH_TOKEN'],cutoff,minutes,
                               require_all=require_all)
        report['status']='ready_for_durable_source_check'
        with open(os.environ['GITHUB_OUTPUT'],'a') as output:
            output.write('started_at='+started.isoformat()+'\n')
    except BaseException as error:
        report.update(status='blocked',error_type=type(error).__name__)
        if isinstance(error, SourcePreflightBlocked):
            report.update(sources=error.sources, reason=str(error))
        raise
    finally:
        path.write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
