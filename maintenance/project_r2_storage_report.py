"""Read-only project storage accounting and retention dry run; never deletes."""
import argparse
from datetime import datetime,timezone
import json
from pathlib import Path

from common.backtest_storage import R2Store,store
from common.project_compaction import _registry_read
from common.project_journal import Journal
from common.project_retention import plan
from common.project_storage_details import details
from common.project_storage_usage import inventory,usage,require_capacity
from maintenance.project_r2_run import DEFAULT_MAX_PROJECT_BYTES


def report(objects, *, max_bytes=DEFAULT_MAX_PROJECT_BYTES, grace_days=7, now=None):
    # `now` pins retention eligibility across reviewed cleanup batches. Mutable
    # registry/lease objects can legitimately be newer than that proof boundary.
    now = now or datetime.now(timezone.utc)
    entries = inventory(objects)
    accounting = usage(entries,max_bytes=max_bytes)
    journal = Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    checkpoints = R2Store(objects.client,objects.bucket,'project/v1/manifests')
    _,registry,etag = _registry_read(journal)
    retention = plan(journal,checkpoints,registry,entries,now,
                     grace_days=grace_days)
    # A changed registry invalidates the plan just as a changed head does.
    if _registry_read(journal)[2] != etag:
        retention = dict(status='blocked_registry_changed',dry_run=True,candidates=[])
    return dict(storage=accounting,retention=retention,objects_deleted=0,
                retention_planned_at=now.isoformat(),
                details=details(entries, retention, datetime.now(timezone.utc)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',default='config/project_runtime.json')
    parser.add_argument('--output',default='results/project_r2_storage_report.json')
    parser.add_argument('--grace-days',type=int,default=7)
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text())
    result = report(store(),max_bytes=config.get('max_project_bytes',DEFAULT_MAX_PROJECT_BYTES),
                    grace_days=args.grace_days)
    path = Path(args.output)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,indent=2)+'\n')
    print('Project storage: '+str(result['storage']['project_bytes'])+' bytes; retention: '
          +result['retention']['status'],flush=True)
    require_capacity(result['storage'])


if __name__ == '__main__':
    main()
