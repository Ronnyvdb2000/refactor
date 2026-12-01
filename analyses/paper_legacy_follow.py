"""Finish existing v1 baskets without starting any new v1 decisions."""
from common.project_db import connect as project_connect
import json
import os
from analyses import paper_trial_legacy as legacy
from analyses.paper_dispatch import follow_frozen_protocol
from common.paper_quotes import optional_quotes


def main():
    import psycopg2
    legacy.freeze_batch = lambda *args, **kwargs: None
    with project_connect(os.environ['SUPABASE_DB_URL'], connect_timeout=20) as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT protocol FROM public.paper_trials WHERE id=%s',(legacy.TRIAL,))
            row=cur.fetchone()
        if not row:raise ValueError('Bevroren v1-paperprotocol ontbreekt')
        follow_frozen_protocol(legacy,row[0])
        result = legacy.run(conn,fetch=optional_quotes(legacy.provider))
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == '__main__':
    main()
