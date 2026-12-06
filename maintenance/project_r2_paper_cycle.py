"""Run paper follow-up, calculation and notification inside one prepared runtime."""
import json
import os
from pathlib import Path
import time

from common.project_db import connect, current_runtime


def main():
    if os.getenv('PROJECT_DB_BACKEND') != 'r2' or current_runtime() is None:
        raise RuntimeError('R2 paper cycle requires a prepared runtime')
    path = Path('results/project_r2_paper_cycle.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    report = dict(status='running', backend='r2', stages=[],
                  full_daily_chain_verified=False, production_acceptance=False)
    started = time.monotonic()
    try:
        conn = connect(connect_timeout=20)
        try:
            with conn, conn.cursor() as cur:
                for name in ('paper_trials', 'paper_batches', 'paper_prices', 'paper_nav', 'paper_reports', 'paper_notices'):
                    cur.execute('SELECT to_regclass(%s)', ('public.' + name,))
                    if cur.fetchone()[0] is None:
                        raise ValueError('Paper schema must be migrated before R2 activation')
        finally:
            conn.close()
        from analyses import paper_legacy_follow, paper_dispatch, paper_telegram
        # All stages share the prepared runtime. Any failure stops the cycle;
        # confirmed durable progress survives a restart.
        for module in (paper_legacy_follow, paper_dispatch, paper_telegram):
            stage = dict(module=module.__name__, status='running')
            report['stages'].append(stage)
            path.write_text(json.dumps(report, indent=2) + '\n')
            stage_started = time.monotonic()
            try:
                module.main()
                stage['status'] = 'completed'
            except BaseException as error:
                stage.update(status='failed', error_type=type(error).__name__)
                raise
            finally:
                stage['seconds'] = round(time.monotonic() - stage_started, 3)
        report['status'] = 'paper_cycle_completed'
    except BaseException as error:
        report.update(status='failed', error_type=type(error).__name__)
        raise
    finally:
        report['seconds'] = round(time.monotonic() - started, 3)
        path.write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
