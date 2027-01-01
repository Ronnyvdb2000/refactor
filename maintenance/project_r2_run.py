"""Run an application module inside an explicitly configured R2 runner."""
import argparse
import json
import os
from pathlib import Path
import re
import runpy
import sys
import time
from contextlib import contextmanager, ExitStack

from common.project_lease import LeaseBusy

from common.backtest_storage import R2Store,store,MARKER
from common.project_journal import Journal
from common.project_runtime import prepared
from common.project_storage_usage import inventory,usage,require_capacity
from common.project_configuration import backend

DEFAULT_MAX_PROJECT_BYTES = 4 * 1024**3


def storage_report(objects, max_bytes, path):
    report = usage(inventory(objects),max_bytes=max_bytes)
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,indent=2)+'\n')
    print('Project R2 storage: '+str(report['project_bytes'])+' / '+str(max_bytes)+' bytes',flush=True)
    require_capacity(report)
    return report


def checkpoint_reference(config, head):
    # After compaction the head is authoritative. A bootstrap reference in an
    # older workflow config must not strand every subsequent daily runner.
    reference = head.get('checkpoint_reference') or config.get('checkpoint_reference')
    if reference is None or reference[MARKER]['sha256'] != head['checkpoint']:
        raise ValueError('Project head has no matching verified checkpoint reference')
    return {MARKER: dict(reference[MARKER])}


def execute(module, arguments, local_dsn):
    if not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+',module):
        raise ValueError('A qualified application module is required')
    if not isinstance(arguments,list) or any(not isinstance(arg,str) for arg in arguments):
        raise ValueError('Module arguments must be a JSON list of strings')
    previous_url = os.environ.get('SUPABASE_DB_URL')
    previous_argv = sys.argv
    # Even a legacy direct connection can reach only this disposable database.
    # Committed writes bypassing the factory are detected at runtime shutdown.
    os.environ['SUPABASE_DB_URL'] = local_dsn
    sys.argv = [module,*arguments]
    try:
        try:
            runpy.run_module(module,run_name='__main__',alter_sys=True)
        except SystemExit as error:
            if error.code not in (None,0):
                raise
    finally:
        sys.argv = previous_argv
        if previous_url is None:
            os.environ.pop('SUPABASE_DB_URL',None)
        else:
            os.environ['SUPABASE_DB_URL'] = previous_url


def checkpoint_limits(config):
    limits = {}
    for key in ('compact_after_recovery_changes', 'compact_after_recovery_seconds', 'compact_min_transactions_for_time'):
        value = config.get(key, 0)
        if type(value) is not int or value < 0:
            raise ValueError(key + ' must be a nonnegative integer (zero disables)')
        limits[key] = value
    return limits


def checkpoint_reasons(head, metrics, *, threshold, recovery_limits=None, force=False, publication_metrics=None):
    reasons = ['manual'] if force else []
    if threshold and head['sequence'] >= threshold:
        reasons.append('transactions')
    # Metrics belong to this verified bootstrap only, never a previous report on
    # disk or another checkpoint. A zero-length journal cannot benefit.
    if (head['sequence'] and isinstance(metrics, dict) and metrics.get('status') == 'completed'
            and metrics.get('checkpoint') == head['checkpoint']):
        for config_key, metric, reason in (
                ('compact_after_recovery_changes', 'changes', 'recovery_changes'),
                ('compact_after_recovery_seconds', 'seconds', 'recovery_seconds')):
            limit = (recovery_limits or {}).get(config_key, 0)
            workload = metrics.get(metric, 0)
            if (metric == 'changes' and isinstance(publication_metrics, dict)
                    and publication_metrics.get('status') == 'confirmed'
                    and publication_metrics.get('checkpoint') == head['checkpoint']):
                workload += publication_metrics.get('changes', 0)
            if metric == 'seconds' and head['sequence'] < (recovery_limits or {}).get('compact_min_transactions_for_time', 0):
                continue
            if limit and workload >= limit:
                reasons.append('journal_changes' if metric == 'changes' and metrics.get(metric, 0) < limit else reason)
    return reasons


def checkpoint_if_due(runtime, local_dsn, journal, reference, checkpoints, *, threshold, force=False, recovery_limits=None, plan_only=False):
    head = journal.read()[0]
    reasons = checkpoint_reasons(head, getattr(runtime, 'recovery_metrics', None),
                                 threshold=threshold, recovery_limits=recovery_limits, force=force,
                                 publication_metrics=getattr(journal, 'publication_metrics', None))
    if plan_only:
        plan = dict(status='due' if reasons else 'not_due', reasons=reasons,
                    head=head, recovery_metrics=getattr(runtime, 'recovery_metrics', None),
                    publication_metrics=getattr(journal, 'publication_metrics', None))
        path = Path('results/project_r2_checkpoint_plan.json')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(plan, indent=2)+'\n')
        print('Project R2 checkpoint plan: '+json.dumps(plan), flush=True)
        return
    if not reasons:
        return
    from common.project_compaction import compact
    # Roll back uncommitted caller work. compact separately rejects a poisoned
    # database, unpublished rows or lost writer ownership before publication.
    runtime.close()
    reference = checkpoint_reference({'checkpoint_reference':reference}, journal.read()[0])
    started = time.monotonic()
    result = compact(local_dsn, journal, runtime.lease, reference, checkpoints)
    result['seconds'] = round(time.monotonic()-started,3)
    result['reasons'] = reasons
    result['recovery_metrics'] = getattr(runtime, 'recovery_metrics', None)
    published = getattr(journal, 'publication_metrics', None)
    result['publication_metrics'] = published if isinstance(published, dict) else None
    path = Path('results/project_r2_compaction.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,indent=2)+'\n')
    print('Project R2 checkpoint: '+json.dumps(result),flush=True)


def execute_with_checkpoint(runtime, module, arguments, local_dsn, journal, reference,
                            checkpoints, *, threshold, force=False, recovery_limits=None, plan_only=False):
    policy = dict(threshold=threshold, force=force)
    if plan_only:
        policy['plan_only'] = True
    if recovery_limits is not None:
        policy['recovery_limits'] = recovery_limits
    try:
        execute(module, arguments, runtime.dsn)
    except (Exception, SystemExit) as error:
        # Fatal durability/lease/recovery failures derive from BaseException and
        # must never enter checkpointing. Do not extend an explicit cancellation.
        if isinstance(error,SystemExit) and error.code in (130,137,143):
            raise
        checkpoint_if_due(runtime, local_dsn, journal, reference, checkpoints,
                          **policy)
        raise  # A valid checkpoint does not make the failed application succeed.
    else:
        checkpoint_if_due(runtime, local_dsn, journal, reference, checkpoints,
                          **policy)


@contextmanager
def available_runtime(*args, timeout=960, clock=time.monotonic, pause=time.sleep):
    """Wait for a cancelled runner's lease to expire without stealing it.

    Retry only context entry. Once an application starts, no failure can replay
    it automatically or duplicate committed scores/notifications.
    """
    deadline = clock() + timeout
    with ExitStack() as stack:
        while True:
            try:
                runtime = stack.enter_context(prepared(*args))
                break
            except LeaseBusy:
                remaining = deadline - clock()
                if remaining <= 0:
                    raise
                print('Project R2 lease still active; waiting for safe acquisition', flush=True)
                pause(min(30, remaining))
        yield runtime


def _main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True)
    parser.add_argument('--module',required=True)
    parser.add_argument('--argv-json',default='[]')
    parser.add_argument('--compact-now',action='store_true',
                        help='Verify and publish a fresh checkpoint after the worker finishes')
    parser.add_argument('--checkpoint-plan-only', action='store_true',
                        help='Report checkpoint need without publishing a checkpoint')
    args = parser.parse_args()
    if args.compact_now and args.checkpoint_plan_only:
        parser.error('--compact-now cannot be combined with --checkpoint-plan-only')
    config = json.loads(Path(args.config).read_text())
    backend(config)  # Reject blocked production activation before any storage access.
    if config.get('backend') != 'r2' or os.getenv('PROJECT_DB_BACKEND') != 'r2':
        raise RuntimeError('Runner requires explicit R2 configuration; no backend fallback')
    threshold = config.get('compact_after_transactions',0)
    if type(threshold) is not int or (threshold != 0 and not 1000 <= threshold <= 100000):
        raise ValueError('Compaction threshold must be zero or 1000..100000 transactions')
    recovery_limits = checkpoint_limits(config)
    arguments = json.loads(args.argv_json)
    namespace = config['namespace']
    # Apply the same cheap gate to every consumer that requires features,
    # including routes without a separate workflow preflight step. This is
    # advisory; ready_input still checks the restored database in the worker.
    if os.getenv('FEATURE_BUILD_REQUIRED') == '1':
        from maintenance.feature_preflight import main as feature_preflight
        feature_preflight()
    base = store()
    max_bytes = config.get('max_project_bytes',DEFAULT_MAX_PROJECT_BYTES)
    storage_report(base,max_bytes,'results/project_r2_storage_before.json')
    journal = Journal(R2Store(base.client,base.bucket,namespace+'/transactions'),namespace)
    checkpoints = R2Store(base.client,base.bucket,'project/v1/manifests')
    reference = checkpoint_reference(config,journal.read()[0])
    reference[MARKER].setdefault('bucket',base.bucket)
    with available_runtime(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],journal,reference,checkpoints) as runtime:
        execute_with_checkpoint(runtime,args.module,arguments,
            os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],journal,reference,checkpoints,
            threshold=threshold,force=args.compact_now,recovery_limits=recovery_limits,
            plan_only=args.checkpoint_plan_only)
        storage_report(base,max_bytes,'results/project_r2_storage_after.json')


def main():
    from common.project_cancellation import RunnerCancelled, cancellation_signals
    try:
        with cancellation_signals():
            _main()
    except RunnerCancelled as error:
        raise SystemExit(error.exit_code) from None


if __name__ == '__main__':
    main()
