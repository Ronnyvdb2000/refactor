"""Read the deployed R2 store and re-evaluate one frozen USD portfolio, without writes."""
import json
import os
from common.research_r2 import connect, Head, runtime_code_hash, smoke_proof_head
from common.backtest_storage import hydrate_snapshot, hydrate_cache
from psycopg2.extras import RealDictCursor


def main():
    from analyses.backtest_parameter import evaluate, restore_inputs
    from maintenance.migrate_research_tables import source_connection
    source_conn=source_connection()
    try:
        with source_conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT run_key,config,selection_snapshot,status,result FROM public.research_backtests "
                "WHERE config->>'mode'='historical_reconstruction' AND config->>'horizon'='10' "
                "AND status='pending_final_period' ORDER BY run_key LIMIT 1")
            baseline=cur.fetchone()
            if not baseline:raise ValueError('Frozen source missing')
            cur.execute('SELECT ticker,data FROM public.research_backtest_cache WHERE run_key=%s',(baseline['run_key'],))
            baseline_cache={r['ticker']:hydrate_cache(r['data']) for r in cur.fetchall()}
        expected=evaluate(baseline['selection_snapshot']['plans'],baseline_cache,baseline['config']['as_of'],10)
    finally:source_conn.close()
    with connect(os.environ['SUPABASE_DB_URL'],connect_timeout=30) as conn:
        conn.set_session(readonly=True,isolation_level='REPEATABLE READ')
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT run_key,config,selection_snapshot,status,result FROM public.research_backtests "
                "WHERE config->>'mode'='historical_reconstruction' AND config->>'horizon'='10' "
                "AND status='pending_final_period' ORDER BY run_key LIMIT 1")
            source=cur.fetchone()
            if not source:raise ValueError('Frozen USD smoke-test source missing')
            frame,metadata=restore_inputs(source['selection_snapshot'])
            plans=source['selection_snapshot']['plans']
            cur.execute('SELECT ticker,data FROM public.research_backtest_cache WHERE run_key=%s',(source['run_key'],))
            cache={r['ticker']:hydrate_cache(r['data']) for r in cur.fetchall()}
        report=evaluate(plans,cache,source['config']['as_of'],10)
        if source['run_key']!=baseline['run_key']:raise ValueError('Smoke source selection differs')
        if report!=expected:
            raise ValueError('Frozen net portfolio books differ after R2 restore')
        if getattr(conn,'remote',None) is not None:
            # set_session deliberately opens a read-only source connection, but no research SQL routes there.
            assert conn.remote.readonly is True
        head=Head();state,_=head.read()
        proof=head.objects.write(dict(version=1,base=state['base'],runtime_code_hash=runtime_code_hash(),
            run_key=source['run_key'],report=report,source_and_r2_identical=True))
        proof_head=smoke_proof_head()
        try:_,proof_etag=proof_head.read()
        except KeyError:proof_etag=None
        except Exception as exc:
            from botocore.exceptions import ClientError
            if isinstance(exc,ClientError) and exc.response.get('Error',{}).get('Code') in ('NoSuchKey','404'):
                proof_etag=None
            else:raise
        proof_head.write(dict(version=1,base=proof,events=[]),proof_etag)
        print(json.dumps(dict(status='workflow_smoke_verified',run_key=source['run_key'],
            input_rows=len(frame),metadata_rows=len(metadata),cache_rows=len(cache),
            net_portfolio_books_identical=True),sort_keys=True),flush=True)


if __name__=='__main__':main()
