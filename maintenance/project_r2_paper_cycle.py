"""Run paper follow-up, calculation and notification inside one prepared runtime."""
import json
import os
from pathlib import Path


def main():
    if os.getenv('PROJECT_DB_BACKEND')!='r2':
        raise RuntimeError('Prepared R2 paper cycle requires explicit R2 backend')
    from common.project_db import connect
    conn=connect(connect_timeout=20)
    try:
        with conn,conn.cursor() as cur:
            for name in ('paper_trials','paper_batches','paper_prices','paper_nav','paper_reports','paper_notices'):
                cur.execute('SELECT to_regclass(%s)',('public.'+name,))
                if cur.fetchone()[0] is None:raise ValueError('Paper schema must be migrated before R2 activation')
    finally:
        conn.close()
    from analyses import paper_legacy_follow,paper_dispatch,paper_telegram
    # Every stage shares the prepared factory and writer lease. Any stage
    # failure stops the cycle; durable confirmed progress survives a restart.
    paper_legacy_follow.main()
    paper_dispatch.main()
    paper_telegram.main()
    path=Path('results/project_r2_paper_cycle.json')
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(dict(status='paper_cycle_completed',backend='r2'))+'\n')


if __name__=='__main__':main()
