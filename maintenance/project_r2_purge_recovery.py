"""Recover a cancelled collector only after quiescence and fresh reachability proof."""
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

from common.backtest_storage import R2Store, canonical, store
from common.project_lease import Heartbeat, Lease, LeaseLost
from common.project_maintenance import FENCE, read_fence
from common.project_read_cache import ReadCache
from maintenance.project_r2_storage_report import report


def github(path):
    request = Request('https://api.github.com/repos/Ronnyvdb2000/refactor/'+path,
                      headers={'Authorization': 'Bearer '+os.environ['GH_TOKEN'],
                               'Accept': 'application/vnd.github+json'})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def verify_stopped(run_id, fetch=github, now=None):
    now = now or datetime.now(timezone.utc)
    run = fetch('actions/runs/'+str(run_id))
    if (run['path'] != '.github/workflows/project_r2_cleanup.yml'
            or run['head_branch'] != 'main' or run['status'] != 'completed'
            or run['conclusion'] != 'cancelled'):
        raise ValueError('Recovery requires the cancelled main cleanup run')
    jobs = fetch('actions/runs/'+str(run_id)+'/jobs?per_page=100')['jobs']
    if not jobs or any(j['status'] != 'completed' or not j['completed_at'] for j in jobs):
        raise ValueError('Collector runner has not finished')
    finished = max(datetime.fromisoformat(j['completed_at'].replace('Z','+00:00')) for j in jobs)
    # Exceed the configured 10s connection / 60s read timeout and retry window.
    if (now-finished).total_seconds() < 900:
        raise ValueError('Collector must be stopped for at least 15 minutes')
    for status in ('in_progress','queued','pending','waiting','requested'):
        active = fetch('actions/workflows/project_r2_cleanup.yml/runs?status='+status+'&per_page=1')
        if active['total_count']:
            raise ValueError('A cleanup run is still active or queued')
    return dict(run_id=run_id, completed_at=finished.isoformat())


def recover(objects, verify, prove):
    evidence = verify()
    fence, etag = read_fence(objects)
    if not fence or not fence['active']:
        return dict(status='already_clear', evidence=evidence)
    lease = Lease(R2Store(objects.client, objects.bucket, 'project/v1/transactions'), purpose='maintenance')
    lease.acquire()  # Never take over an unexpired collector lease.
    try:
        with Heartbeat(lease):
            if read_fence(objects) != (fence, etag):
                raise LeaseLost('Purge barrier changed before recovery')
            proof = prove()
            if proof['retention']['status'] != 'planned':
                raise ValueError('Retained object verification failed; barrier stays active')
            verify()  # Recheck runner quiescence after the potentially long proof.
            lease.require()
            if read_fence(objects) != (fence, etag):
                raise LeaseLost('Purge barrier changed during recovery')
            objects.client.put_object(Bucket=objects.bucket, Key=FENCE,
                Body=canonical({**fence, 'active':False}), IfMatch=etag)
            actual, _ = read_fence(objects)
            if actual != {**fence, 'active':False}:
                raise LeaseLost('Purge barrier release was not confirmed')
            return dict(status='recovered', evidence=evidence,
                        retained_objects=proof['retention']['retained_objects'],
                        objects_deleted=0)
    finally:
        lease.release()


def main():
    if os.getenv('GITHUB_REF') != 'refs/heads/main':
        raise ValueError('Production recovery requires main')
    run_id = int(os.environ.get('CANCELLED_CLEANUP_RUN') or '52939599339')
    with tempfile.TemporaryDirectory(prefix='purge-recovery-') as folder:
        base = store()
        objects = R2Store(ReadCache(base.client, folder), base.bucket, base.prefix)
        result = recover(objects, lambda: verify_stopped(run_id), lambda: report(objects))
    target = Path('results/project_r2_purge_recovery.json')
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
