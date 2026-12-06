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


def checkpoint_if_due(runtime, local_dsn, journal, reference, checkpoints, *, threshold, force=False):
    if not force and not (threshold and journal.read()[0]['sequence'] >= threshold):
        return
    from common.project_compaction import compact
    # Roll back uncommitted caller work. compact separately rejects a poisoned
    # database, unpublished rows or lost writer ownership before publication.
    runtime.close()
    reference = checkpoint_reference({'checkpoint_reference':reference}, journal.read()[0])
    started = time.monotonic()
    result = compact(local_dsn, journal, runtime.lease, reference, checkpoints)
    result['seconds'] = round(time.monotonic()-started,3)
    path = Path('results/project_r2_compaction.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,indent=2)+'\n')
    print('Project R2 checkpoint: '+json.dumps(result),flush=True)


def execute_with_checkpoint(runtime, module, arguments, local_dsn, journal, reference,
                            checkpoints, *, threshold, force=False):
    try:
        execute(module, arguments, runtime.dsn)
    except (Exception, SystemExit) as error:
        # Fatal durability/lease/recovery failures derive from BaseException and
        # must never enter checkpointing. Do not extend an explicit cancellation.
        if isinstance(error,SystemExit) and error.code in (130,137,143):
            raise
        checkpoint_if_due(runtime, local_dsn, journal, reference, checkpoints,
                          threshold=threshold,force=force)
        raise  # A valid checkpoint does not make the failed application succeed.
    else:
        checkpoint_if_due(runtime, local_dsn, journal, reference, checkpoints,
                          threshold=threshold,force=force)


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True)
    parser.add_argument('--module',required=True)
    parser.add_argument('--argv-json',default='[]')
    parser.add_argument('--compact-now',action='store_true',
                        help='Verify and publish a fresh checkpoint after the worker finishes')
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text())
    backend(config)  # Reject blocked production activation before any storage access.
    if config.get('backend') != 'r2' or os.getenv('PROJECT_DB_BACKEND') != 'r2':
        raise RuntimeError('Runner requires explicit R2 configuration; no backend fallback')
    threshold = config.get('compact_after_transactions',0)
    if type(threshold) is not int or (threshold != 0 and not 1000 <= threshold <= 100000):
        raise ValueError('Compaction threshold must be zero or 1000..100000 transactions')
    arguments = json.loads(args.argv_json)
    namespace = config['namespace']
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
            threshold=threshold,force=args.compact_now)
        storage_report(base,max_bytes,'results/project_r2_storage_after.json')


if __name__ == '__main__':
    main()
