"""Verify references and apply only a freshly proven, bounded retention plan."""
import argparse
import json
import os
import signal
from threading import Event
import tempfile
import time
from datetime import datetime
from pathlib import Path

from common.backtest_storage import store, R2Store
from common.project_read_cache import ReadCache
from common.project_storage_usage import inventory, usage
from common.project_cleanup import apply, digest
from common.project_registry_repair import repair
from common.project_cleanup_batch import select
from common.project_lease import LeaseBusy, LeaseLost
from maintenance.project_r2_storage_report import report


def repair_when_available(objects, *, grace_days, notify, wait_seconds=960, recovery_days=None):
    deadline = time.monotonic()+wait_seconds
    while True:
        try:
            return repair(objects, grace_days=grace_days, recovery_days=recovery_days)
        except LeaseBusy:
            remaining = deadline-time.monotonic()
            if remaining <= 0:
                raise
            notify('waiting_for_writer_lease')
            time.sleep(min(30, remaining))


def drain(objects, build_plan, *, max_batches=3, max_objects=10000,
          max_bytes=4*1024**3, progress=None, stop_requested=None):
    """Finish small orphans in bounded batches; re-prove each under its lock."""
    if type(max_batches) is not int or not 1 <= max_batches <= 3:
        raise ValueError('Invalid cleanup batch count')
    batches, deleted, reviewed_bytes, remaining = [], 0, 0, None
    deadline = time.monotonic() + 120*60
    for _ in range(max_batches):
        if stop_requested is not None and stop_requested():
            break
        if reviewed_bytes == max_bytes:
            break
        plan = build_plan()
        entries = inventory(objects)
        batch = select(plan, entries, max_objects=max_objects,
                       max_bytes=max_bytes-reviewed_bytes)
        def revalidate_batch():
            return select(build_plan(), inventory(objects), max_objects=max_objects,
                          max_bytes=max_bytes-reviewed_bytes)
        outcome = apply(objects, revalidate_batch, digest(batch),
                        max_objects=max_objects, max_bytes=max_bytes-reviewed_bytes,
                        stop_requested=lambda: time.monotonic() >= deadline or (stop_requested is not None and stop_requested()))
        deleted += outcome['objects_deleted']
        sizes = {row['Key']: row['Size'] for row in entries}
        completed_bytes = sum(sizes[key] for key in batch['candidates'][:outcome['objects_deleted']])
        reviewed_bytes += completed_bytes
        remaining = len(plan['candidates']) - outcome['objects_deleted']
        batches.append(dict(objects_deleted=outcome['objects_deleted'],
                            candidate_bytes=completed_bytes,
                            remaining_candidates=remaining, plan_digest=digest(batch)))
        if progress:
            progress(deleted, batches, remaining)
        if not remaining or outcome['objects_deleted'] < len(batch['candidates']):
            break
    return dict(status='cleanup_completed', objects_deleted=deleted, batches=batches,
                remaining_candidates=remaining)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--grace-days', type=int, default=7)
    parser.add_argument('--recovery-days', type=int)
    args = parser.parse_args()
    if os.getenv('GITHUB_REF') != 'refs/heads/main':
        raise ValueError('Production cleanup requires main')
    target = Path('results/project_r2_cleanup.json')
    target.parent.mkdir(exist_ok=True)
    result = dict(status='started', objects_deleted=0)
    temporary = tempfile.TemporaryDirectory(prefix='project-cleanup-cache-')
    def phase(name):
        result['phase'] = name
        target.write_text(json.dumps(result, indent=2)+'\n')
        print('Project cleanup phase: '+name, flush=True)
    def accounting(objects):
        config = json.loads(Path('config/project_runtime.json').read_text())
        return usage(inventory(objects), max_bytes=config['max_project_bytes'])
    stopping = Event()
    previous_signals = {}
    def request_stop(signum, frame):
        stopping.set()
    for signum in (signal.SIGINT, signal.SIGTERM):
        previous_signals[signum] = signal.signal(signum, request_stop)
    try:
        base = store()
        client = ReadCache(base.client, temporary.name)
        objects = R2Store(client, base.bucket, base.prefix)
        phase('verify_registry')
        result['repair'] = repair_when_available(objects, grace_days=args.grace_days,
            notify=phase, recovery_days=args.recovery_days)
        if result['repair']['status'] != 'registry_verified':
            result['status'] = 'blocked'
            raise RuntimeError('Reference proof blocks cleanup')
        proof_time = datetime.fromisoformat(result['repair']['planned_at'])
        # Rebuild under the cleanup lock; reject any change to the reviewed plan.
        phase('inventory_before_cleanup')
        before = dict(storage=accounting(objects), retention=result['repair']['proof'])
        result['before'] = before
        plan = before['retention']
        if plan['status'] != 'planned':
            result['status'] = 'blocked'
            raise RuntimeError('Reference proof blocks cleanup')
        phase('revalidate_and_delete')
        def completed_batch(deleted, batches, remaining):
            result.update(objects_deleted=deleted, completed_batches=list(batches),
                          remaining_reviewed_candidates=remaining)
            target.write_text(json.dumps(result, indent=2)+'\n')
            print(json.dumps(dict(status='cleanup_batch_completed', objects_deleted=deleted,
                                  batches=len(batches), remaining_candidates=remaining)), flush=True)
        result['cleanup'] = drain(objects,
            lambda: report(objects, grace_days=args.grace_days, now=proof_time)['retention'],
            progress=completed_batch, stop_requested=stopping.is_set)
        result['objects_deleted'] = result['cleanup']['objects_deleted']
        result['remaining_reviewed_candidates'] = result['cleanup']['remaining_candidates']
        phase('inventory_after_cleanup')
        result['after'] = dict(storage=accounting(objects))
        result['net_bytes_freed'] = before['storage']['project_bytes']-result['after']['storage']['project_bytes']
        result['local_cache'] = dict(downloads=client.downloads, hits=client.hits, bytes=client.bytes)
        result['status'] = 'completed'
        result['all_reviewed_candidates_deleted'] = result['remaining_reviewed_candidates'] == 0
    except (Exception, LeaseLost) as error:
        result.update(status='failed', failure_type=type(error).__name__)
        raise
    finally:
        target.write_text(json.dumps(result, indent=2)+'\n')
        print(json.dumps({key:result[key] for key in (
            'status', 'objects_deleted', 'net_bytes_freed', 'remaining_reviewed_candidates',
            'all_reviewed_candidates_deleted') if key in result}), flush=True)
        temporary.cleanup()
        for signum, handler in previous_signals.items():
            signal.signal(signum, handler)


if __name__ == '__main__':
    main()
