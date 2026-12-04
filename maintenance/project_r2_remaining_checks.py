"""Run the outstanding model checks under one prepared production R2 lease."""
import json
from pathlib import Path

from common.project_db import current_runtime
from maintenance.project_r2_daily_step import run

CHECKS = ('lightgbm-controlled', 'xgboost-controlled', 'compare-10d',
          'compare-horizons', 'compare-diagnosis')


def main():
    if current_runtime() is None:
        raise RuntimeError('Model checks require a prepared R2 runtime')
    path = Path('results/project_r2_remaining_checks.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    report = dict(backend='r2', checks=[], status='running')
    try:
        for name in CHECKS:
            item = dict(check=name, status='running')
            report['checks'].append(item)
            path.write_text(json.dumps(report, indent=2)+'\n')
            try:
                run(name)
            except (Exception, SystemExit) as error:
                # Ordinary application/input failures must not hide later checks.
                # Fatal lease/durability failures derive from BaseException and
                # must escape immediately: a poisoned runtime cannot continue.
                item.update(status='failed', error_type=type(error).__name__)
                if isinstance(error, SystemExit):
                    item['exit_code'] = error.code
                print(f'R2 model check {name}: failed ({type(error).__name__})', flush=True)
            else:
                item['status'] = 'completed'
                print(f'R2 model check {name}: completed; inspect its scientific report', flush=True)
        report['status'] = 'failed' if any(c['status']=='failed' for c in report['checks']) else 'completed'
    except BaseException:
        report['status'] = 'aborted'
        raise
    finally:
        path.write_text(json.dumps(report, indent=2)+'\n')
    return int(report['status'] != 'completed')


if __name__ == '__main__':
    raise SystemExit(main())
