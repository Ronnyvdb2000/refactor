"""Finish existing v1 baskets without starting any new v1 decisions."""
from common.project_db import connect as project_connect
import json
import os
import time
from analyses import paper_trial_legacy as legacy
from analyses.paper_dispatch import follow_frozen_protocol
from common.paper_quotes import optional_quotes
from common.paper_follow_cache import reuse_stored_prices


def follow_engine(legacy):
    started = time.monotonic()
    print('Paper follow started: '+legacy.TRIAL, flush=True)
    legacy.freeze_batch = lambda *args, **kwargs: None
    with project_connect(os.environ['SUPABASE_DB_URL'], connect_timeout=20) as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT protocol FROM public.paper_trials WHERE id=%s',(legacy.TRIAL,))
            row=cur.fetchone()
        if not row:raise ValueError('Bevroren paperprotocol ontbreekt: '+legacy.TRIAL)
        follow_frozen_protocol(legacy,row[0])
        with reuse_stored_prices(legacy):
            result = legacy.run(conn,fetch=optional_quotes(legacy.provider))
    print(json.dumps(result, sort_keys=True, allow_nan=False), flush=True)
    print('Paper follow completed: '+json.dumps(dict(trial=legacy.TRIAL,
          seconds=round(time.monotonic()-started, 3))), flush=True)


def main():
    follow_engine(legacy)


def follow_v2():
    from analyses.paper_versions import engine
    follow_engine(engine(2))


if __name__ == '__main__':
    main()
