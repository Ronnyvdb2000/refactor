"""Read-only verified export of an explicit, bounded set of duplicate backtests.

This command never deletes or changes database rows. CSV headers and full JSONB
text are retained so the archive can restore each original row, not just metrics.
"""
import csv
from datetime import datetime,timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

import psycopg2
from psycopg2 import sql

TABLES=('research_backtests','research_backtest_cache','research_backtest_notices')


def validate_request(request):
    pairs=request.get('pairs',[])
    if request.get('mode')!='backup_only' or not 1<=len(pairs)<=8:
        raise ValueError('Alleen een begrensde read-only back-up is toegestaan')
    old=[p['old_key'] for p in pairs];keep=[p['keep_key'] for p in pairs]
    if len(set(old))!=len(old) or set(old)&set(keep) or any(not k.startswith('a_par_') for k in old+keep):
        raise ValueError('Ongeldige of overlappende backtestsleutels')
    if not 0<request['max_payload_bytes']<=110000000:
        raise ValueError('Export overschrijdt de beperkte opruimscope')
    return old


def file_hash(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()


def verify_export(path,keys,snapshot_hashes=None):
    csv.field_size_limit(256*1024*1024)
    counts=dict.fromkeys(keys,0)
    with gzip.open(path,'rt',encoding='utf-8',newline='') as stream:
        for row in csv.DictReader(stream):
            key=row['run_key']
            if key not in counts:raise ValueError('Onverwachte rij in back-up')
            counts[key]+=1
            if snapshot_hashes is not None:
                json.loads(row['selection_snapshot'])
                if hashlib.md5(row['selection_snapshot'].encode()).hexdigest()!=snapshot_hashes[key]:
                    raise ValueError('Snapshotcontrole mislukt')
    return counts


def backup(conn,request,output):
    keys=validate_request(request);output=Path(output);output.mkdir(parents=True,exist_ok=True)
    conn.set_session(readonly=True,isolation_level='REPEATABLE READ')
    manifest=dict(schema_version=1,request=request,created_at=datetime.now(timezone.utc).isoformat(),
                  database_writes=0,verified=False,source={},files={})
    with conn.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout='15min'")
        cur.execute("SELECT count(*) FROM public.research_backtests WHERE config->>'parent_run'=ANY(%s)",(keys,))
        if cur.fetchone()[0]:raise ValueError('Een geselecteerde run wordt nog als bron gebruikt')
        for pair in request['pairs']:
            cur.execute('''SELECT o.selection_snapshot=k.selection_snapshot,o.result=k.result,
                (o.config-'backtest_hash'-'replay_hash')=(k.config-'backtest_hash'-'replay_hash'),
                md5(o.selection_snapshot::text),md5(o.config::text),md5(o.result::text),o.status
                FROM public.research_backtests o JOIN public.research_backtests k ON k.run_key=%s
                WHERE o.run_key=%s''',(pair['keep_key'],pair['old_key']))
            row=cur.fetchone()
            if not row or row[:3]!=(True,True,True):raise ValueError('Backtests zijn niet identiek')
            cur.execute('''SELECT NOT EXISTS(SELECT 1 FROM
                (SELECT ticker,data FROM public.research_backtest_cache WHERE run_key=%s) o FULL JOIN
                (SELECT ticker,data FROM public.research_backtest_cache WHERE run_key=%s) k USING(ticker)
                WHERE o.ticker IS NULL OR k.ticker IS NULL OR o.data IS DISTINCT FROM k.data)''',
                (pair['old_key'],pair['keep_key']))
            if not cur.fetchone()[0]:raise ValueError('Koerscaches verschillen')
            manifest['source'][pair['old_key']]=dict(keep_key=pair['keep_key'],snapshot_md5=row[3],
                config_md5=row[4],result_md5=row[5],status=row[6])
        cur.execute('''SELECT coalesce((SELECT sum(pg_column_size(selection_snapshot)+pg_column_size(config)+
            coalesce(pg_column_size(result),0)) FROM public.research_backtests WHERE run_key=ANY(%s)),0)+
            coalesce((SELECT sum(pg_column_size(data)) FROM public.research_backtest_cache WHERE run_key=ANY(%s)),0)''',(keys,keys))
        manifest['payload_bytes']=cur.fetchone()[0]
        if manifest['payload_bytes']>request['max_payload_bytes']:raise ValueError('Te veel gegevens geselecteerd')
        for table in TABLES:
            cur.execute(sql.SQL('SELECT count(*) FROM public.{} WHERE run_key=ANY(%s)').format(sql.Identifier(table)),(keys,))
            expected=cur.fetchone()[0]
            path=output/(table+'.csv.gz')
            command=sql.SQL('COPY (SELECT * FROM public.{} WHERE run_key=ANY({}) ORDER BY run_key) TO STDOUT WITH (FORMAT CSV,HEADER TRUE)').format(sql.Identifier(table),sql.Literal(keys))
            with gzip.open(path,'wb',compresslevel=6) as stream:cur.copy_expert(command.as_string(conn),stream)
            hashes={key:value['snapshot_md5'] for key,value in manifest['source'].items()} if table=='research_backtests' else None
            counts=verify_export(path,keys,hashes)
            if sum(counts.values())!=expected:raise ValueError('Onvolledige export')
            if table=='research_backtests' and any(v!=1 for v in counts.values()):raise ValueError('Run ontbreekt')
            manifest['files'][path.name]=dict(rows=expected,counts=counts,bytes=path.stat().st_size,sha256=file_hash(path))
    conn.rollback()
    manifest['verified']=True
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    (output/'RESTORE.txt').write_text(
        'Verified read-only backup of eight duplicate backtest instances.\n'
        'No database rows have been removed by this workflow.\n'
        'Each csv.gz has a header and all original columns; empty unquoted CSV fields are SQL NULL.\n'
        'Restore research_backtests first, then cache and notices, using the header column order.\n'
        'Use COPY FROM STDIN with FORMAT CSV, HEADER TRUE, after decompressing.\n'
        'Do not recreate archived workflow IDs as new experiments. See manifest.json for retained equivalents.\n')
    return manifest


def main():
    request=json.loads(Path('config/backtest_archive_request.json').read_text())
    with psycopg2.connect(os.environ['SUPABASE_DB_URL'],connect_timeout=30,application_name='refactor_duplicate_backup') as conn:
        manifest=backup(conn,request,'results/backtest_duplicate_archive')
    print(json.dumps(dict(verified=manifest['verified'],payload_bytes=manifest['payload_bytes'],files=manifest['files']),indent=2))


if __name__=='__main__':main()
