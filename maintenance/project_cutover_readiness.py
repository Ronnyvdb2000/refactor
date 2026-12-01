"""Read live source and R2 prerequisites without changing either backend."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

from psycopg2 import sql
from psycopg2.extras import RealDictCursor
from botocore.exceptions import ClientError
from common.project_checkpoint import snapshot_connection, table_names
from common.project_configuration import backend
from common.backtest_storage import store, R2Store
from common.project_journal import Journal
from common.project_storage_usage import inventory, usage
from common.run_manifest import sources_ready
from common.source_manifest import project_source_runs
from maintenance.refresh_sel_par import get_runs, readiness, sources


def inspect_source(conn, runs, cutoff):
    tables=set(table_names(conn))
    result=dict(tables=sorted(tables),cutoff=cutoff.isoformat())
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        for table,column in [('selecties','datum'),('sel_par','datum'),('sel_par_runs','selecties_tot')]:
            if table not in tables:continue
            cur.execute(sql.SQL('SELECT count(*) rows,max({}) latest FROM public.{}').format(
                sql.Identifier(column),sql.Identifier(table)))
            result[table]=dict(cur.fetchone())
        if 'sel_par_runs' in tables:
            cur.execute('SELECT selecties_tot,voltooid_op,resultaat FROM public.sel_par_runs '
                        'ORDER BY selecties_tot DESC LIMIT 3')
            result['recent_refreshes']=[dict(row) for row in cur.fetchall()]
        if 'source_bot_cycles' in tables:
            cur.execute('SELECT cycle_id,bot,status,processed,total,source_sha,updated_at,detail '
                        'FROM public.source_bot_cycles ORDER BY updated_at DESC LIMIT 10')
            result['source_cycles']=[dict(row) for row in cur.fetchall()]
        required={'source_bot_cycles','source_bot_items','source_bot_attempts','source_bot_manifests'}
        if required<=tables:
            cur.execute("SELECT c.cycle_id,c.bot,c.origin_run_id,c.status,c.updated_at, "
                        "(SELECT min(observed_at) FROM public.source_bot_items i WHERE i.cycle_id=c.cycle_id) first_seen, "
                        "ARRAY(SELECT a.run_id FROM public.source_bot_attempts a WHERE a.cycle_id=c.cycle_id) attempts, "
                        "m.manifest,m.manifest_hash FROM public.source_bot_cycles c "
                        "LEFT JOIN public.source_bot_manifests m ON m.cycle_id=c.cycle_id")
            runs=project_source_runs(runs,cur.fetchall(),cutoff)
        else:result['missing_source_contract_tables']=sorted(required-tables)
    result['source_readiness']=readiness(sources(),runs,cutoff)
    result['sources_ready']=sources_ready(result['source_readiness']) and not result.get('missing_source_contract_tables')
    return result


def main():
    cutoff=datetime.now(timezone.utc).date()-timedelta(days=1)
    result=dict(status='inspection',production_acceptance=False,source_modified=False,
                r2_modified=False,notifications_sent=0,inspected_at=datetime.now(timezone.utc).isoformat())
    path=Path('results/project_cutover_readiness.json');path.parent.mkdir(exist_ok=True)
    try:
        runs=get_runs(os.environ['GITHUB_REPOSITORY'],os.environ['GH_TOKEN'],cutoff)
        with snapshot_connection(os.environ['SUPABASE_DB_URL']) as conn:
            result['source']=inspect_source(conn,runs,cutoff)
        config=json.loads(Path('config/project_runtime.json').read_text())
        result['configured_backend']=backend(config,production=True)
        objects=store()
        result['storage']=usage(inventory(objects),max_bytes=config['max_project_bytes'])
        journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'),'project/v1')
        try:
            head,_=journal.read()
            result['production_head']=dict(present=True,sequence=head['sequence'],checkpoint=head['checkpoint'])
        except ClientError as error:
            if error.response['Error']['Code'] not in ('NoSuchKey','404','NotFound'):raise
            result['production_head']=dict(present=False)
        result['status']='inspected'
    except BaseException as error:
        result.update(status='inspection_failed',error_type=type(error).__name__)
        raise
    finally:
        path.write_text(json.dumps(result,indent=2,default=str)+'\n')
        print(json.dumps(result,default=str),flush=True)


if __name__=='__main__':main()
