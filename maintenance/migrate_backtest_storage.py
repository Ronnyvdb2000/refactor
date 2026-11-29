"""Bounded, resumable migration of frozen data; no recalculation or row deletion."""
import argparse
import json
import os

from psycopg2.extras import Json, RealDictCursor
from common.backtest_storage import (canonical, hydrate_cache, hydrate_snapshot,
                                      pack_cache, pack_snapshot)


def migrate(conn, run_key, mode='inventory', limit=100):
    if mode not in ('inventory', 'copy', 'apply', 'restore') or not 1 <= limit <= 500:
        raise ValueError('Invalid migration mode or batch size')
    report = dict(run_key=run_key, mode=mode, cache_rows=0, changed_rows=0,
                  inline_bytes=0, replacement_bytes=0)
    # Read-only transactions end before object I/O and before each short CAS update.
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT selection_snapshot,md5(selection_snapshot::text) AS digest '
                    'FROM public.research_backtests WHERE run_key=%s', (run_key,))
        source = cur.fetchone()
    conn.rollback()
    if not source:
        raise ValueError('Unknown run key')
    operations = [('snapshot', None, source['selection_snapshot'], source['digest'])]
    condition = "data ? '_backtest_object'" if mode == 'restore' else "NOT data ? '_backtest_object' AND NOT data ? 'error'"
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT ticker,data,md5(data::text) AS digest '
                    'FROM public.research_backtest_cache WHERE run_key=%s AND '+condition+
                    ' ORDER BY ticker LIMIT %s', (run_key, limit))
        operations.extend(('cache', r['ticker'], r['data'], r['digest']) for r in cur.fetchall())
    conn.rollback()
    for kind, ticker, value, digest in operations:
        report['inline_bytes'] += len(canonical(value))
        report['cache_rows'] += kind == 'cache'
        if mode == 'inventory':
            continue
        if mode == 'restore':
            replacement = hydrate_snapshot(value) if kind == 'snapshot' else hydrate_cache(value)
        else:
            replacement = pack_snapshot(value, force=True) if kind == 'snapshot' else pack_cache(value, force=True)
        report['replacement_bytes'] += len(canonical(replacement))
        if canonical(value) == canonical(replacement):
            continue
        if mode == 'copy':
            continue
        # pack_* has already uploaded, read back and verified the exact payload.
        # Never overwrite a concurrent writer. Configuration/results/timestamps stay frozen.
        try:
            with conn.cursor() as cur:
                # psycopg2 starts BEGIN implicitly; set this transaction before its first query.
                cur.execute('SET TRANSACTION READ WRITE')
                cur.execute("SET LOCAL lock_timeout='5s'")
                cur.execute("SET LOCAL statement_timeout='30s'")
                if kind == 'snapshot':
                    cur.execute('UPDATE public.research_backtests SET selection_snapshot=%s '
                        'WHERE run_key=%s AND md5(selection_snapshot::text)=%s',
                        (Json(replacement), run_key, digest))
                else:
                    cur.execute('UPDATE public.research_backtest_cache SET data=%s '
                        'WHERE run_key=%s AND ticker=%s AND md5(data::text)=%s',
                        (Json(replacement), run_key, ticker, digest))
                if cur.rowcount != 1:
                    raise ValueError('Source changed concurrently; migration stopped')
            conn.commit()
            report['changed_rows'] += 1
        except Exception:
            conn.rollback()
            raise
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-key', help='Exact frozen run; required except for inventory')
    parser.add_argument('--mode', choices=('inventory','copy','apply','restore'), default='inventory')
    parser.add_argument('--limit', type=int, default=100)
    args = parser.parse_args()
    if not args.run_key and args.mode != 'inventory':
        parser.error('--run-key is required for writes')
    import psycopg2
    with psycopg2.connect(os.environ['SUPABASE_DB_URL']) as conn:
        if not args.run_key:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT b.run_key,b.status,pg_column_size(b.selection_snapshot) AS snapshot_bytes,"
                    "b.selection_snapshot ? 'inputs_blob' AS external_inputs,"
                    "coalesce(c.cache_rows,0) AS cache_rows,coalesce(c.cache_bytes,0) AS cache_bytes,"
                    "coalesce(c.external_rows,0) AS external_cache_rows "
                    "FROM public.research_backtests b LEFT JOIN (SELECT run_key,count(*) AS cache_rows,"
                    "sum(pg_column_size(data)) AS cache_bytes,"
                    "count(*) FILTER (WHERE data ? '_backtest_object') AS external_rows "
                    "FROM public.research_backtest_cache GROUP BY run_key) c USING(run_key) ORDER BY b.run_key")
                print(json.dumps([dict(r) for r in cur.fetchall()], sort_keys=True))
        else:
            print(json.dumps(migrate(conn, args.run_key, args.mode, args.limit), sort_keys=True))


if __name__ == '__main__':
    main()
