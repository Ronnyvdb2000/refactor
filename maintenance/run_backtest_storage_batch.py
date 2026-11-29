"""Execute an exact, bounded storage request and verify frozen row invariants."""
import json
import os
from pathlib import Path
from psycopg2.extras import RealDictCursor
from common.backtest_storage import canonical, hydrate_snapshot, hydrate_cache
from maintenance.migrate_backtest_storage import migrate


def run_batch(conn, request):
    if request.get('paused'):
        return dict(status='paused')
    keys=request.get('run_keys',[])
    limit=request.get('cache_limit',1)
    if (not isinstance(keys,list) or not 1<=len(keys)<=5 or len(set(keys))!=len(keys)
            or not all(isinstance(k,str) and k for k in keys)
            or type(limit) is not int or not 1<=limit<=100):
        raise ValueError('Invalid bounded migration request')
    reports=[]
    for key in keys:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT b.selection_snapshot,md5((to_jsonb(b)-'selection_snapshot')::text) AS invariant "
                        "FROM public.research_backtests b WHERE run_key=%s",(key,))
            before=cur.fetchone()
            if not before:raise ValueError('Requested run missing')
            expected_snapshot=canonical(hydrate_snapshot(before['selection_snapshot']))
            cur.execute("SELECT ticker,data FROM public.research_backtest_cache WHERE run_key=%s "
                "AND NOT data ? '_backtest_object' AND NOT data ? 'error' ORDER BY ticker LIMIT %s",(key,limit))
            expected_cache={r['ticker']:canonical(r['data']) for r in cur.fetchall()}
        conn.rollback()
        report=migrate(conn,key,mode='apply',limit=limit)
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT b.selection_snapshot,md5((to_jsonb(b)-'selection_snapshot')::text) AS invariant "
                        "FROM public.research_backtests b WHERE run_key=%s",(key,))
            after=cur.fetchone()
            if before['invariant']!=after['invariant']:
                raise ValueError('Frozen run metadata/config/result changed')
            if canonical(hydrate_snapshot(after['selection_snapshot']))!=expected_snapshot:
                raise ValueError('Restored snapshot differs after migration')
            cur.execute('SELECT ticker,data FROM public.research_backtest_cache WHERE run_key=%s AND ticker=ANY(%s)',
                        (key,sorted(expected_cache)))
            actual_cache={r['ticker']:canonical(hydrate_cache(r['data'])) for r in cur.fetchall()}
            if actual_cache!=expected_cache:raise ValueError('Restored cache differs after migration')
        conn.rollback()
        report['frozen_values_verified']=True
        reports.append(report)
        print(json.dumps(report,sort_keys=True),flush=True)
    with conn.cursor() as cur:
        cur.execute('SELECT pg_database_size(current_database())')
        database_bytes=cur.fetchone()[0]
    conn.rollback()
    return dict(reports=reports,database_bytes=database_bytes)


def main():
    import psycopg2
    request=json.loads(Path('config/r2_migration_batch.json').read_text())
    if request.get('paused'):
        print(json.dumps(dict(status='paused')),flush=True)
        return
    with psycopg2.connect(os.environ['SUPABASE_DB_URL']) as conn:
        report=run_batch(conn,request)
        print(json.dumps(report,sort_keys=True),flush=True)


if __name__=='__main__':main()
