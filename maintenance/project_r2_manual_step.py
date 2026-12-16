"""Run the four manual tools inside the existing prepared R2 context."""
import argparse
import os
import sys
from pathlib import Path
from contextlib import redirect_stdout, redirect_stderr
from common.project_db import current_runtime
from maintenance.project_r2_run import execute


def plan(task, env):
    if task == 'forward-returns':
        return 'analyses.analyse_forward_returns', ['--min-n', env.get('INPUT_MIN_N') or '30']
    if task == 'rank-backfill':
        return 'maintenance.backfill_rank_kolommen', ['--apply'] if env.get('INPUT_APPLY') == 'true' else []
    if task == 'top-dist-sma50':
        return 'analyses.a_top_dist_sma50', ['--dagen', env.get('INPUT_DAGEN') or '15',
                                          '--top', env.get('INPUT_TOP') or '10', '--telegram', '--email']
    if task == 'technical-backfill':
        return 'maintenance.backfill_technische_features', []
    raise ValueError('Unknown manual task')


class Tee:
    def __init__(self, stream, log):
        self.stream, self.log = stream, log

    def write(self, text):
        self.log.write(text)
        return self.stream.write(text)

    def flush(self):
        self.log.flush()
        self.stream.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('task', choices=('forward-returns', 'rank-backfill', 'top-dist-sma50', 'technical-backfill'))
    args = parser.parse_args()
    runtime = current_runtime()
    if os.getenv('PROJECT_DB_BACKEND') != 'r2' or runtime is None:
        raise RuntimeError('Manual task requires a prepared R2 runtime')
    module, arguments = plan(args.task, os.environ)
    if args.task == 'technical-backfill':
        Path('results').mkdir(exist_ok=True)
        with Path('results/backfill_log.txt').open('w') as log:
            with redirect_stdout(Tee(sys.stdout, log)), redirect_stderr(Tee(sys.stderr, log)):
                execute(module, arguments, runtime.dsn)
    else:
        execute(module, arguments, runtime.dsn)


if __name__ == '__main__':
    main()
