"""Verify references and apply only a freshly proven, bounded retention plan."""
import argparse
import json
import os
from pathlib import Path

from common.backtest_storage import store
from common.project_cleanup import apply, digest
from common.project_registry_repair import repair
from maintenance.project_r2_storage_report import report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--grace-days', type=int, default=7)
    args = parser.parse_args()
    if os.getenv('GITHUB_REF') != 'refs/heads/main':
        raise ValueError('Production cleanup requires main')
    target = Path('results/project_r2_cleanup.json')
    target.parent.mkdir(exist_ok=True)
    result = dict(status='started', objects_deleted=0)
    try:
        objects = store()
        result['repair'] = repair(objects, grace_days=args.grace_days)
        if result['repair']['status'] != 'registry_verified':
            result['status'] = 'blocked'
            raise RuntimeError('Reference proof blocks cleanup')
        # Rebuild under the cleanup lock; reject any change to the reviewed plan.
        before = report(objects, grace_days=args.grace_days)
        result['before'] = before
        plan = before['retention']
        if plan['status'] != 'planned':
            result['status'] = 'blocked'
            raise RuntimeError('Reference proof blocks cleanup')
        result['cleanup'] = apply(objects,
            lambda: report(objects, grace_days=args.grace_days)['retention'],
            digest(plan), max_objects=10000, max_bytes=4*1024**3)
        result['objects_deleted'] = result['cleanup']['objects_deleted']
        result['after'] = report(objects, grace_days=args.grace_days)
        result['status'] = 'completed'
    except Exception as error:
        result.update(status='failed', failure_type=type(error).__name__)
        raise
    finally:
        target.write_text(json.dumps(result, indent=2)+'\n')
        print(json.dumps(result))


if __name__ == '__main__':
    main()
