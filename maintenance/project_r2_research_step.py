"""Coordinate research computations and notices in one prepared project runtime.

Research output retains its separate R2 head and local research PostgreSQL.
Only project input reads use the prepared project database.
"""
import argparse
import os
from contextlib import contextmanager
from common.project_db import current_runtime
from maintenance.project_r2_run import execute

TASKS = {
    'backtest-parameter': ('analyses.backtest_parameter', 'analyses.backtest_telegram'),
    'backtest-ml': ('analyses.backtest_ml', 'analyses.backtest_telegram'),
    'backtest-extra-trees': ('analyses.backtest_extra_trees', 'analyses.backtest_telegram'),
    'backtest-elastic-net': ('analyses.backtest_elastic_net', 'analyses.backtest_telegram'),
    'backtest-europe': ('analyses.backtest_europe', 'analyses.backtest_europe_telegram'),
    'backtest-europe-ml': ('analyses.backtest_europe_ml', 'analyses.backtest_europe_ml_telegram'),
}
NOTICE_KEYS = ('TELEGRAM_TOKEN', 'TELEGRAM_CHAT_ID')


@contextmanager
def without_notice_credentials():
    saved = {key: os.environ.pop(key) for key in NOTICE_KEYS if key in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)


def run(task):
    runtime = current_runtime()
    if os.getenv('PROJECT_DB_BACKEND') != 'r2' or runtime is None:
        raise RuntimeError('Research task requires a prepared R2 project runtime')

    def call(module, arguments=None):
        execute(module, arguments or [], runtime.dsn)

    def compute_and_notify(module, notice):
        failure = None
        try:
            with without_notice_credentials():
                call(module)
        except (Exception, SystemExit) as error:
            failure = error
        # Fatal durability failures are BaseException and bypass notification.
        call(notice)
        if failure is not None:
            raise failure

    if task == 'weekly-correlation':
        call('weekly.analyseer_weekly_correlaties')
        return
    if task == 'factor-evaluation':
        call('analyses.factor_evaluation', ['--latest-research'])
        return
    if task == 'historical-recovery':
        call('maintenance.recover_sel_par')
        return
    try:
        if task == 'backtest-europe-horizons':
            compute_and_notify(*TASKS['backtest-europe'])
            compute_and_notify(*TASKS['backtest-europe-ml'])
        else:
            compute_and_notify(*TASKS[task])
    except (Exception, SystemExit):
        call('maintenance.migrate_research_tables', ['compact'])
        raise
    else:
        call('maintenance.migrate_research_tables', ['compact'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('task', choices=(*TASKS, 'backtest-europe-horizons',
                        'factor-evaluation', 'weekly-correlation', 'historical-recovery'))
    run(parser.parse_args().task)


if __name__ == '__main__':
    main()
