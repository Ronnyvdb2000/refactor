"""Rehearse a source write fence, R2 restart and native return on local copies."""
import argparse
import json
import os
from pathlib import Path
import re
import time

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import make_dsn, parse_dsn

from common.backtest_storage import MARKER, R2Store, store
from common.project_checkpoint import (export_and_verify, fingerprint, schema_signature,
                                       snapshot_connection, validate_local)
from common.project_db import connect, current_runtime, configured_backend
from common.project_journal import Journal
from common.project_locale import database_locale, require_compatible
from common.project_source_freeze import freeze, unfreeze
from maintenance.project_r2_paper_probe import discard

REQUEST = Path('config/project_r2_cutover_probe_request.json')
REPORT = Path('results/project_r2_cutover_probe.json')
LOCALE_REPORT = Path('results/project_r2_cutover_locale.json')
PRIVATE = Path('results/project_r2_cutover_probe_private.json')
CONFIG = Path('results/project-r2-cutover-probe-config.json')
SOURCE = 'project_r2_source'
RETAINED = 'project_r2_source_retained'


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2)+'\n')


def identity():
    run, attempt = os.environ.get('GITHUB_RUN_ID',''), os.environ.get('GITHUB_RUN_ATTEMPT','')
    if not re.fullmatch('[1-9][0-9]*',run) or not re.fullmatch('[1-9][0-9]{0,2}',attempt):
        raise ValueError('Numeric run and attempt identities required')
    # A retry receives a fresh isolated head, never an old partially executed one.
    return 'project/v1/probes/'+str(int(run)*1000+int(attempt)), 'r2-cutover-probe:'+run+':'+attempt


def guard(mode):
    request=json.loads(REQUEST.read_text())
    if (request.get('mode')!='verify' or request.get('production_activation') is not False
            or request.get('external_notifications') is not False):
        raise ValueError('Explicit isolated cutover rehearsal required')
    namespace, cycle=identity()
    local=os.environ['LOCAL_PROJECT_VERIFY_DB_URL']
    validate_local(local)
    if parse_dsn(local)['dbname']!='project_r2_verify':raise ValueError('Primary disposable database required')
    if configured_backend()!='supabase':raise RuntimeError('Rehearsal requires pre-activation configuration')
    if any(os.getenv(k) for k in ('TELEGRAM_TOKEN','TELEGRAM_CHAT_ID','EMAIL_USER','EMAIL_PASS','EMAIL_RECEIVER')):
        raise ValueError('Cutover rehearsal must not receive delivery credentials')
    if mode in ('write','verify'):
        runtime=current_runtime()
        if (os.getenv('PROJECT_DB_BACKEND')!='r2' or runtime is None
                or runtime.journal.key!=namespace+'/head.json'):
            raise RuntimeError('This attempt isolated prepared R2 runtime required')
        if os.getenv('SUPABASE_DB_URL')!=runtime.dsn:
            raise ValueError('Prepared execution must expose only its own local DSN')
    elif current_runtime() is not None:
        raise RuntimeError('Local cutover operations cannot run inside a bound R2 runtime')
    elif mode not in ('snapshot','locale-check') and os.getenv('SUPABASE_DB_URL'):
        raise ValueError('Only the read-only snapshot phase may receive a source DSN')
    if mode=='native-fallback' and os.getenv('PROJECT_DB_BACKEND')!='supabase':
        raise RuntimeError('Explicit native adapter required')
    return local, namespace, cycle


def hashes(conn, tables):
    return {name:fingerprint(conn,name) for name in sorted(tables)}


def state(tables):
    conn=connect()
    try:
        conn.set_session(readonly=True,isolation_level='REPEATABLE READ')
        return hashes(conn,tables)
    finally:conn.close()


def require_blocked(conn):
    try:
        with conn.cursor() as cur:
            cur.execute('UPDATE public.source_bot_cycles SET detail=detail WHERE false')
    except psycopg2.errors.ReadOnlySqlTransaction:
        conn.rollback()
        return
    conn.rollback()
    raise ValueError('Copied source did not reject DML')


def require_canary(cycle):
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT status,processed,total FROM public.source_bot_cycles WHERE cycle_id=%s',(cycle,))
            if cur.fetchone()!=('paused',1,1):raise ValueError('R2 canary cycle differs')
            for table,expected in (('source_bot_items',1),('source_bot_events',2)):
                cur.execute(sql.SQL('SELECT count(*) FROM public.{} WHERE cycle_id=%s').format(sql.Identifier(table)),(cycle,))
                if cur.fetchone()!=(expected,):raise ValueError('R2 canary items/events differ')


def rename_source(local, *, returning=False):
    validate_local(local)  # Validate the original DSN before deriving an admin DSN.
    if parse_dsn(local)['dbname']!='project_r2_verify':raise ValueError('Primary disposable database required')
    admin=psycopg2.connect(make_dsn(local,dbname='postgres'))
    admin.autocommit=True
    try:
        with admin.cursor() as cur:
            cur.execute('SELECT datname FROM pg_database WHERE datname IN (%s,%s)',(SOURCE,RETAINED))
            names={r[0] for r in cur.fetchall()}
            if names != ({SOURCE} if returning else set()):
                raise ValueError('Disposable source database inventory differs')
            # Never terminate connections or overwrite an existing target.
            if returning:
                cur.execute(sql.SQL('ALTER DATABASE {} RENAME TO {}').format(sql.Identifier(SOURCE),sql.Identifier(RETAINED)))
                cur.execute(sql.SQL('ALTER DATABASE project_r2_verify RENAME TO {}').format(sql.Identifier(SOURCE)))
            else:
                cur.execute(sql.SQL('ALTER DATABASE project_r2_verify RENAME TO {}').format(sql.Identifier(SOURCE)))
                cur.execute('CREATE DATABASE project_r2_verify')
    finally:admin.close()


def run(mode):
    local,namespace,cycle=guard(mode)
    if mode=='locale-check':
        # This independent read-only gate need not repeat the data round trip.
        with snapshot_connection(os.environ['SUPABASE_DB_URL']) as conn:
            source_locale=database_locale(conn)
        with snapshot_connection(local) as conn:runner_locale=database_locale(conn)
        require_compatible(source_locale,runner_locale)
        save(LOCALE_REPORT,dict(status='verified_source_locale_compatibility',
            source_locale=source_locale,runner_locale=runner_locale,source_modified=False,
            production_head_modified=False,production_cutover_executed=False,
            full_roundtrip_executed=False))
        return
    if mode=='snapshot':
        report=dict(status='snapshot_started',source_modified=False,production_head_modified=False,
            production_cutover_executed=False,production_fallback_tested=False,
            external_notifications_sent=0,namespace=namespace,stages=[])
        save(REPORT,report)
        proof=export_and_verify(os.environ['SUPABASE_DB_URL'],local)
        required={'source_bot_cycles','source_bot_items','source_bot_events'}
        if not required<=set(proof['tables']):raise ValueError('Source progress tables required')
        with snapshot_connection(local) as conn:
            runner_locale=database_locale(conn)
            require_compatible(proof['database_locale'],runner_locale)
            original_schema=schema_signature(conn)
        save(PRIVATE,dict(original_schema=original_schema,original_tables=proof['tables']))
        report.update(status='snapshot_verified',original_tables=proof['tables'],
                      source_locale=proof['database_locale'],runner_locale=runner_locale)
        save(REPORT,report)
        return
    report=json.loads(REPORT.read_text())
    private=json.loads(PRIVATE.read_text())
    if report['namespace']!=namespace:raise ValueError('Rehearsal attempt differs')
    source=make_dsn(local,dbname=SOURCE)
    if mode=='freeze-copy':
        if report['status']!='snapshot_verified':raise ValueError('Verified source copy required')
        rename_source(local)
        conn=psycopg2.connect(source)
        try:
            if hashes(conn,private['original_tables'])!=private['original_tables']:
                raise ValueError('Copied source rows differ before freezing')
            conn.rollback()
            receipt=freeze(conn,source_database=SOURCE,authorized=True)
            conn.commit()
            require_blocked(conn)
        finally:conn.close()
        private['receipt']=receipt
        save(PRIVATE,private)
        proof=export_and_verify(source,local)
        if proof['tables']!=private['original_tables']:raise ValueError('Freeze changed copied rows')
        base=store();reference=proof['manifest']
        journal=Journal(R2Store(base.client,base.bucket,namespace+'/transactions'),namespace)
        journal.initialize(reference[MARKER]['sha256'],reference)
        save(CONFIG,dict(backend='r2',namespace=namespace,checkpoint_reference=reference))
        report.update(status='copied_source_frozen_and_bootstrapped',copied_source_dml_blocked=True)
    elif mode=='discard':
        discard()
        return
    elif mode=='write':
        if report['status']!='copied_source_frozen_and_bootstrapped':raise ValueError('Frozen bootstrap required')
        if state(private['original_tables'])!=private['original_tables']:raise ValueError('R2 baseline differs')
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO public.source_bot_cycles(cycle_id,bot,status,origin_run_id,source_sha,"
                    "universe,config_hash,total,last_run_id,detail) VALUES(%s,'hoogl','running',%s,%s,"
                    "'[\"R2.PROBE\"]'::jsonb,%s,1,%s,'isolated cutover canary')",
                    (cycle,os.environ['GITHUB_RUN_ID'],os.environ['GITHUB_SHA'],'0'*64,os.environ['GITHUB_RUN_ID']))
                cur.execute('INSERT INTO public.source_bot_items(cycle_id,item_key,payload) VALUES(%s,%s,%s::jsonb)',
                            (cycle,'R2.PROBE','{"probe":true}'))
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE public.source_bot_cycles SET processed=1,status='paused' WHERE cycle_id=%s",(cycle,))
        if current_runtime().journal.read()[0]['sequence']!=2:
            raise ValueError('Expected exactly two confirmed canary transactions')
        require_canary(cycle)
        report.update(status='r2_canary_stored',after=state(private['original_tables']),confirmed_transactions=2)
    elif mode=='verify':
        if report['status']!='r2_canary_stored' or state(private['original_tables'])!=report['after']:
            raise ValueError('Latest R2 recovery differs from stored canary state')
        require_canary(cycle)
        report['status']='verified_r2_restart'
    elif mode=='native-fallback':
        if report['status']!='verified_r2_restart':raise ValueError('Verified latest R2 restart required')
        # Verify ownership and unchanged retained source before any local renames.
        conn=psycopg2.connect(source)
        try:
            if hashes(conn,private['original_tables'])!=private['original_tables']:
                raise ValueError('Frozen copied source changed during R2 execution')
            conn.rollback()
            unfreeze(conn,private['receipt'],authorized=True)
            conn.rollback()  # Validate the receipt, retaining the original fence.
        finally:conn.close()
        with snapshot_connection(local) as conn:
            if hashes(conn,private['original_tables'])!=report['after']:
                raise ValueError('Recovered local database differs before native return')
        rename_source(local,returning=True)
        conn=connect(source,connect_timeout=20)
        try:
            require_blocked(conn)
            unfreeze(conn,private['receipt'],authorized=True)
            with conn.cursor() as cur:cur.execute('DROP SCHEMA project_r2_internal CASCADE')
            conn.commit()
            if schema_signature(conn)!=private['original_schema']:
                raise ValueError('Original public schema was not restored')
            if hashes(conn,private['original_tables'])!=report['after']:
                raise ValueError('Native return lost latest confirmed R2 rows')
            conn.rollback()
            with conn,conn.cursor() as cur:
                cur.execute("UPDATE public.source_bot_cycles SET detail='native fallback confirmed' WHERE cycle_id=%s",(cycle,))
                if cur.rowcount!=1:raise ValueError('Native canary write not confirmed')
            with conn.cursor() as cur:
                cur.execute('SELECT detail FROM public.source_bot_cycles WHERE cycle_id=%s',(cycle,))
                if cur.fetchone()!=('native fallback confirmed',):raise ValueError('Native write readback differs')
            conn.rollback()
        finally:conn.close()
        report.update(status='verified_isolated_cutover_roundtrip',latest_r2_rows_restored_to_native=True,
            original_public_schema_restored=True,native_write_committed=True,
            original_source_copy_retained=True,production_acl_restore_tested=False)
    report['stages'].append(dict(mode=mode,status='completed'))
    save(REPORT,report)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('locale-check','snapshot','freeze-copy','discard','write','verify','native-fallback'))
    mode=parser.parse_args().mode
    started=time.monotonic()
    try:run(mode)
    except BaseException as error:
        # Never put a libpq DSN, source SQL definitions or receipt in the artifact.
        report=json.loads(REPORT.read_text()) if REPORT.exists() else {}
        report.update(status='failed',failed_mode=mode,error_type=type(error).__name__,
                      source_modified=False,production_head_modified=False)
        save(REPORT,report)
        raise RuntimeError('Isolated cutover rehearsal failed; inspect redacted report') from None
    print('Isolated cutover phase '+mode+' completed in '+str(round(time.monotonic()-started,2))+'s',flush=True)


if __name__=='__main__':main()
