"""Read-only export, native PostgreSQL verification, then guarded source-table removal."""
import argparse
import json
import os
import gzip
import hashlib
import io
import re
from pathlib import Path
import psycopg2
from psycopg2 import sql
from common.backtest_storage import store, hydrate_snapshot, hydrate_cache, MAX_RAW, MAX_COMPRESSED, MARKER
from common.research_r2 import (ROOT, TABLES, Head, export_base, local_connection,
    restore, fingerprint, backend, compact, runtime_code_hash, smoke_proof_head, canonical_record)


def source_connection():
    conn=psycopg2.connect(os.environ['SUPABASE_DB_URL'],connect_timeout=30,options='-c timezone=UTC -c enable_sort=off -c max_parallel_workers_per_gather=0')
    conn.set_session(readonly=True,isolation_level='REPEATABLE READ')
    return conn


def verify_references(conn):
    count=0
    with conn.cursor(name='existing_r2_inputs') as cur:
        cur.execute("SELECT selection_snapshot FROM public.research_backtests WHERE selection_snapshot ? 'inputs_blob'")
        for row in cur:
            hydrate_snapshot(row[0]);count+=1
    with conn.cursor(name='existing_r2_cache') as cur:
        cur.execute("SELECT data FROM public.research_backtest_cache WHERE data ? '_backtest_object'")
        for row in cur:
            hydrate_cache(row[0]);count+=1
    return count


def verify_local(conn,state,objects):
    manifest=restore(conn,state,objects)
    references=verify_references(conn)
    conn.rollback()
    return manifest,references


def export():
    head=Head();source=source_connection();local=local_connection()
    try:
        base,manifest=export_base(source,head.objects)
        source.rollback()
        state=dict(version=1,base=base,events=[])
        restored,references=verify_local(local,state,head.objects)
        if restored!=manifest:raise ValueError('Restored manifest differs')
        head.write(state)
        report=dict(status='export_verified',tables={t:{k:s[k] for k in ('rows','sha256')}
            for t,s in manifest['tables'].items()},verified_external_references=references)
        print(json.dumps(report,sort_keys=True),flush=True)
        return report
    finally:
        source.close();local.close()


def recover_export():
    """Adopt the completed immutable export after a representation-only restore failure."""
    head=Head();objects=head.objects
    candidates=[]
    for page in objects.client.get_paginator('list_objects_v2').paginate(Bucket=objects.bucket,Prefix=objects.prefix+'/'):
        candidates.extend(x for x in page.get('Contents',[]) if x['Size']<=256*1024
                          and re.fullmatch(re.escape(objects.prefix)+r'/[0-9a-f]{2}/[0-9a-f]{64}\.json\.gz',x['Key']))
        if len(candidates)>10000:raise ValueError('Too many export candidates; use explicit manifest')
    manifest=None;original=None
    for candidate in sorted(candidates,key=lambda x:x['LastModified'],reverse=True)[:50]:
        response=objects.client.get_object(Bucket=objects.bucket,Key=candidate['Key']);body=response['Body']
        try:packed=body.read(MAX_COMPRESSED+1)
        finally:body.close()
        if len(packed)>MAX_COMPRESSED:raise ValueError('Candidate compressed size limit')
        with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:raw=stream.read(MAX_RAW+1)
        digest=hashlib.sha256(raw).hexdigest()
        if len(raw)>MAX_RAW or not candidate['Key'].endswith('/'+digest+'.json.gz'):
            raise ValueError('Candidate checksum mismatch')
        value=json.loads(raw)
        if (value.get('version')==1 and set(value.get('tables',{}))==set(TABLES)
                and all(v.get('hash_method') in (None,'ordered-row-text-v1') for v in value['tables'].values())):
            manifest=value
            original={MARKER:dict(version=1,bucket=objects.bucket,key=candidate['Key'],sha256=digest,raw_bytes=len(raw))}
            break
    if manifest is None:raise ValueError('Completed staged export manifest not found')
    for table in TABLES:
        spec=manifest['tables'][table];old_digest=hashlib.sha256();leaves=[];count=0
        for ref in spec['chunks']:
            payload=objects.read(ref)
            if payload['table']!=table:raise ValueError('Staged table mismatch')
            for row in payload['rows']:
                old_digest.update(row.encode());old_digest.update(b'\n')
                leaves.append(hashlib.sha256(canonical_record(row)).digest());count+=1
        # Preserve and verify the original byte-exact transfer before normalizing comparison.
        if spec.get('hash_method') not in (None,'ordered-row-text-v1'):
            raise ValueError('Recovery expects the original completed export')
        if count!=spec['rows'] or old_digest.hexdigest()!=spec['sha256']:
            raise ValueError('Original staged export integrity failure')
        digest=hashlib.sha256()
        for leaf in sorted(leaves):digest.update(leaf)
        spec['sha256']=digest.hexdigest();spec['hash_method']='canonical-json-decimal-row-sha256-v1'
    manifest['recovered_from']=original
    base=objects.write(manifest);state=dict(version=1,base=base,events=[])
    local=local_connection()
    try:
        restored,references=verify_local(local,state,objects)
        head.write(state)
        report=dict(status='recovered_export_verified',tables={t:{k:v[k] for k in ('rows','sha256')}
                    for t,v in restored['tables'].items()},verified_external_references=references)
        print(json.dumps(report,sort_keys=True),flush=True)
        return report
    finally:local.close()


def verify():
    head=Head();state,_=head.read();local=local_connection()
    try:
        manifest,references=verify_local(local,state,head.objects)
        report=dict(status='restore_verified',tables={t:fingerprint(local,t) for t in TABLES},
                    verified_external_references=references)
        local.rollback()
        print(json.dumps(report,sort_keys=True),flush=True)
        return report
    finally:local.close()


def drop_source():
    if backend()!='r2':raise ValueError('Deploy R2 readers before dropping source tables')
    head=Head();state,etag=head.read()
    if state['events']:raise ValueError('Compact R2 state before source deletion')
    proof_state,_=smoke_proof_head().read()
    proof=head.objects.read(proof_state['base'])
    if (not proof.get('source_and_r2_identical') or proof.get('base')!=state['base']
            or proof.get('runtime_code_hash')!=runtime_code_hash()):
        raise ValueError('Matching deployed-code workflow smoke proof is required before deletion')
    local=local_connection();source=source_connection()
    try:
        manifest,_=verify_local(local,state,head.objects)
        source.rollback()
        # The exclusive locks are scoped to these three research tables only.
        with source.cursor() as cur:
            cur.execute('SET TRANSACTION READ WRITE')
            cur.execute("SET LOCAL lock_timeout='5s'")
            cur.execute("SET LOCAL statement_timeout='30s'")
            cur.execute('LOCK TABLE public.research_backtests,public.research_backtest_cache,'
                        'public.research_backtest_notices IN ACCESS EXCLUSIVE MODE')
            for table in TABLES:
                actual=fingerprint(source,table,manifest['tables'][table].get('hash_method','ordered-row-text-v1'))
                expected={k:manifest['tables'][table][k] for k in ('rows','sha256')}
                if actual!=expected:raise ValueError('Locked source differs from R2 export: '+table)
            # Reject a changed R2 head and unexpected dependencies; never use CASCADE here.
            if head.read()[1]!=etag:raise ValueError('R2 state changed during source verification')
            cur.execute('DROP TABLE public.research_backtest_notices,public.research_backtest_cache,'
                        'public.research_backtests')
        source.commit()
        with source.cursor() as cur:
            cur.execute("SELECT to_regclass('public.research_backtests'),"
                        "to_regclass('public.research_backtest_cache'),"
                        "to_regclass('public.research_backtest_notices'),pg_database_size(current_database())")
            row=cur.fetchone()
        if any(row[:3]):raise ValueError('Source tables still exist')
        report=dict(status='source_tables_removed',database_bytes=row[3])
        print(json.dumps(report,sort_keys=True),flush=True)
        return report
    except Exception:
        source.rollback();raise
    finally:local.close();source.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('export','recover','verify','compact','drop'))
    args=parser.parse_args()
    if args.mode=='compact':compact()
    else:globals()[{'export':'export','recover':'recover_export','verify':'verify','drop':'drop_source'}[args.mode]]()


if __name__=='__main__':main()
