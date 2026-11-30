"""Isolated workflow proof using copied source-progress tables; no notifications."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from common.project_db import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('write','verify'))
    mode = parser.parse_args().mode
    cycle = 'r2-bootstrap-probe:'+os.environ['GITHUB_RUN_ID']
    if mode == 'write':
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO source_bot_cycles(cycle_id,bot,status,origin_run_id,source_sha,"
                            "universe,config_hash,total,last_run_id,detail) "
                            "VALUES(%s,'hoogl','running',%s,%s,%s::jsonb,%s,1,%s,'isolated R2 bootstrap proof')",
                            (cycle,os.environ['GITHUB_RUN_ID'],os.environ['GITHUB_SHA'],
                             json.dumps(['R2.PROBE']),hashlib.sha256(b'isolated-r2-probe').hexdigest(),
                             os.environ['GITHUB_RUN_ID']))
                cur.execute('INSERT INTO source_bot_items(cycle_id,item_key,payload) VALUES(%s,%s,%s::jsonb)',
                            (cycle,'R2.PROBE',json.dumps({'probe':True})))
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE source_bot_cycles SET processed=1,status='paused',"
                            "detail='isolated probe recorded' WHERE cycle_id=%s",(cycle,))
    with connect() as conn:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            cur.execute('SELECT status,processed,total FROM source_bot_cycles WHERE cycle_id=%s',(cycle,))
            if cur.fetchone() != ('paused',1,1):
                raise ValueError('Copied source-cycle recovery differs')
            cur.execute('SELECT count(*) FROM source_bot_items WHERE cycle_id=%s',(cycle,))
            if cur.fetchone()[0] != 1:
                raise ValueError('Copied source-item recovery differs')
            cur.execute('SELECT count(*) FROM source_bot_events WHERE cycle_id=%s',(cycle,))
            if cur.fetchone()[0] != 2:
                raise ValueError('Source trigger events were duplicated or lost')
    target = Path('results/project_r2_bootstrap_'+mode+'.json')
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(dict(status='verified',phase=mode,cycle=cycle,
                                     source_modified=False,notifications_sent=False))+'\n')
    print('Isolated R2 bootstrap '+mode+' verified',flush=True)


if __name__ == '__main__':
    main()
