"""R2 is durable storage; isolated runner PostgreSQL preserves research SQL semantics.

Project inputs are read lazily; explicit R2 execution uses its prepared local
project database, while the legacy source remains read-only. Every research commit
is published to an atomic R2 head before callers can perform external effects.
"""
import hashlib
import json
import os
import re
from decimal import Decimal
from pathlib import Path

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
from common.backtest_storage import store, canonical

ROOT = Path(__file__).resolve().parents[1]
TABLES = {
    'research_backtests': ('run_key',),
    'research_backtest_cache': ('run_key', 'ticker'),
    'research_backtest_notices': ('run_key', 'message_hash'),
}
HEAD_LIMIT = 8 * 1024 * 1024


def backend():
    path = ROOT / 'config/research_table_storage.json'
    config = json.loads(path.read_text()) if path.exists() else {'backend': 'database'}
    value = os.getenv('RESEARCH_TABLE_BACKEND') or config['backend']
    if value not in ('database', 'r2'):
        raise ValueError('Unknown research table backend')
    return value


def local_connection():
    dsn = os.environ['LOCAL_BACKTEST_DB_URL']
    parsed = parse_dsn(dsn)
    if parsed.get('host') not in ('localhost', '127.0.0.1', '::1') or parsed.get('dbname') != 'backtest_research':
        raise ValueError('Research working database must be isolated runner localhost/backtest_research')
    return psycopg2.connect(dsn, connect_timeout=20, options='-c timezone=UTC')


class Head:
    def __init__(self, objects=None):
        self.objects = objects or store()
        self.key = self.objects.prefix + '/research-head.json'

    def read(self):
        response = self.objects.client.get_object(Bucket=self.objects.bucket, Key=self.key)
        body = response['Body']
        try:
            raw = body.read(HEAD_LIMIT + 1)
        finally:
            body.close()
        if len(raw) > HEAD_LIMIT:
            raise ValueError('Research head exceeds limit; compaction required')
        value = json.loads(raw)
        if value.get('version') != 1 or not isinstance(value.get('events'), list):
            raise ValueError('Invalid research head')
        return value, response['ETag']

    def write(self, value, expected_etag=None):
        raw = canonical(value)
        if len(raw) > HEAD_LIMIT:
            raise ValueError('Research head exceeds limit; compaction required')
        condition = {'IfMatch': expected_etag} if expected_etag else {'IfNoneMatch': '*'}
        try:
            self.objects.client.put_object(Bucket=self.objects.bucket, Key=self.key,
                Body=raw, ContentType='application/json', **condition)
        except Exception:
            # A lost PUT response may still have committed; reconcile without overwriting.
            actual, etag = self.read()
            if canonical(actual) != raw:
                raise
            return etag
        actual, etag = self.read()
        if canonical(actual) != raw:
            raise ValueError('Research head readback differs')
        return etag


def configure(conn):
    with conn.cursor() as cur:
        cur.execute("SET TIME ZONE 'UTC'")
    conn.commit()


def row_stream(conn, table, batch=500):
    if table not in TABLES:
        raise ValueError('Unknown research table')
    with conn.cursor(name='r2_export_' + table) as cur:
        cur.itersize = batch
        cur.execute(sql.SQL('SELECT row_to_json(t)::text FROM public.{} t ORDER BY {}').format(
            sql.Identifier(table), sql.SQL(',').join(map(sql.Identifier, TABLES[table]))))
        while True:
            rows = cur.fetchmany(batch)
            if not rows:
                break
            yield [r[0] for r in rows]


def canonical_record(row):
    """Canonical JSON values without losing any decimal digits or depending on formatting."""
    def encode(value):
        if value is None:return 'null'
        if value is True:return 'true'
        if value is False:return 'false'
        if isinstance(value,Decimal):
            if not value.is_finite():raise ValueError('Nonfinite JSON number')
            sign,digits,exponent=value.as_tuple();digits=list(digits)
            if not any(digits):return '0e0'
            while len(digits)>1 and digits[-1]==0:digits.pop();exponent+=1
            return ('-' if sign else '')+''.join(map(str,digits))+'e'+str(exponent)
        if isinstance(value,str):return json.dumps(value,ensure_ascii=True)
        if isinstance(value,list):return '['+','.join(encode(v) for v in value)+']'
        if isinstance(value,dict):return '{'+','.join(encode(k)+':'+encode(value[k]) for k in sorted(value))+'}'
        raise ValueError('Unsupported JSON value')
    return encode(json.loads(row,parse_float=Decimal,parse_int=Decimal)).encode()


def fingerprint(conn, table, method='canonical-json-decimal-row-sha256-v1'):
    digest = hashlib.sha256(); count = 0; leaves = []
    for rows in row_stream(conn, table, batch=1 if table=='research_backtests' else 500):
        for row in rows:
            if method == 'canonical-json-decimal-row-sha256-v1': leaves.append(hashlib.sha256(canonical_record(row)).digest())
            elif method == 'sorted-row-sha256-v1': leaves.append(hashlib.sha256(row.encode()).digest())
            elif method == 'ordered-row-text-v1': digest.update(row.encode()); digest.update(b'\n')
            else: raise ValueError('Unknown row fingerprint method')
            count += 1
    if method in ('sorted-row-sha256-v1','canonical-json-decimal-row-sha256-v1'):
        for leaf in sorted(leaves): digest.update(leaf)
    return {'rows': count, 'sha256': digest.hexdigest()}


def export_base(conn, objects=None):
    objects = objects or store()
    manifest = {'version': 1, 'tables': {}}
    for table in TABLES:
        digest = hashlib.sha256(); count = 0; chunks = []; leaves = []
        # A snapshot row can be large; never accumulate all snapshots in memory.
        batch = 1 if table == 'research_backtests' else 500
        for rows in row_stream(conn, table, batch):
            for row in rows:
                leaves.append(hashlib.sha256(canonical_record(row)).digest()); count += 1
            chunks.append(objects.write({'table': table, 'rows': rows}))
        for leaf in sorted(leaves): digest.update(leaf)
        manifest['tables'][table] = {'rows': count, 'sha256': digest.hexdigest(), 'chunks': chunks,
                                     'hash_method': 'canonical-json-decimal-row-sha256-v1'}
        print(json.dumps({'exported_table': table, 'rows': count, 'chunks': len(chunks)}), flush=True)
    return objects.write(manifest), manifest


def initialize_schema(conn):
    # This function is only called with local_connection(), never with Supabase.
    with conn.cursor() as cur:
        for role in ('anon', 'authenticated'):
            cur.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (role,))
            if not cur.fetchone():
                cur.execute(sql.SQL('CREATE ROLE {} NOLOGIN').format(sql.Identifier(role)))
        cur.execute('DROP TABLE IF EXISTS public.research_backtest_notices, '
                    'public.research_backtest_cache, public.research_backtests CASCADE')
        cur.execute('DROP TABLE IF EXISTS public._r2_changes, public._r2_control')
        cur.execute((ROOT / 'maintenance/sql/research_backtests.sql').read_text())
        cur.execute((ROOT / 'maintenance/sql/backtest_notices.sql').read_text())
    conn.commit()


def put_row(cur, table, row):
    if table not in TABLES:
        raise ValueError('Unknown research table in archive')
    fields = list(json.loads(row))
    assignments = sql.SQL(',').join(sql.SQL('{}=EXCLUDED.{}').format(sql.Identifier(k), sql.Identifier(k))
                                    for k in fields if k not in TABLES[table])
    cur.execute(sql.SQL('INSERT INTO public.{} SELECT * FROM json_populate_record(NULL::public.{},%s::json) '
        'ON CONFLICT ({}) DO UPDATE SET {}').format(sql.Identifier(table), sql.Identifier(table),
            sql.SQL(',').join(map(sql.Identifier, TABLES[table])), assignments), (row,))


def delete_row(cur, table, row):
    if table not in TABLES:
        raise ValueError('Unknown research table in event')
    values = json.loads(row)
    cur.execute(sql.SQL('DELETE FROM public.{} WHERE {}').format(sql.Identifier(table),
        sql.SQL(' AND ').join(sql.SQL('{}=%s').format(sql.Identifier(k)) for k in TABLES[table])),
        tuple(values[k] for k in TABLES[table]))


def restore(conn, state, objects=None):
    objects = objects or store()
    initialize_schema(conn)
    base = objects.read(state['base'])
    if base.get('version') != 1 or set(base.get('tables', {})) != set(TABLES):
        raise ValueError('Invalid base manifest')
    for table in TABLES:
        spec = base['tables'][table]; digest = hashlib.sha256(); count = 0; leaves = []
        method = spec.get('hash_method', 'ordered-row-text-v1')
        for ref in spec['chunks']:
            payload = objects.read(ref)
            if payload['table'] != table:
                raise ValueError('Archive table mismatch')
            with conn.cursor() as cur:
                for row in payload['rows']:
                    put_row(cur, table, row)
                    if method == 'canonical-json-decimal-row-sha256-v1': leaves.append(hashlib.sha256(canonical_record(row)).digest())
                    elif method == 'sorted-row-sha256-v1': leaves.append(hashlib.sha256(row.encode()).digest())
                    elif method == 'ordered-row-text-v1': digest.update(row.encode()); digest.update(b'\n')
                    else: raise ValueError('Unknown row fingerprint method')
                    count += 1
            conn.commit()
        for leaf in sorted(leaves): digest.update(leaf)
        if count != spec['rows'] or digest.hexdigest() != spec['sha256']:
            raise ValueError('Archive rows/hash mismatch')
        if fingerprint(conn, table, method) != {k: spec[k] for k in ('rows', 'sha256')}:
            raise ValueError('Native PostgreSQL restore differs from source: '+table)
        conn.commit()
    for ref in state['events']:
        for change in objects.read(ref)['changes']:
            with conn.cursor() as cur:
                old = json.loads(change['old']) if change.get('old') else None
                new = json.loads(change['row']) if change.get('row') else None
                if old and (new is None or any(old[k] != new[k] for k in TABLES[change['table']])):
                    delete_row(cur, change['table'], change['old'])
                if change['operation'] != 'DELETE':
                    put_row(cur, change['table'], change['row'])
        conn.commit()
    return base


JOURNAL_SQL = """
CREATE TABLE public._r2_changes (
 id bigserial PRIMARY KEY, table_name text NOT NULL, operation text NOT NULL,
 row_data text, old_data text
);
CREATE TABLE public._r2_control (id integer PRIMARY KEY CHECK(id=1), head jsonb NOT NULL, etag text NOT NULL);
CREATE OR REPLACE FUNCTION public._r2_capture() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 INSERT INTO public._r2_changes(table_name,operation,row_data,old_data)
 VALUES(TG_TABLE_NAME,TG_OP,
   CASE WHEN TG_OP='DELETE' THEN NULL ELSE row_to_json(NEW)::text END,
   CASE WHEN TG_OP='INSERT' THEN NULL ELSE row_to_json(OLD)::text END);
 RETURN NULL;
END $$;
"""


def install_journal(conn, state, etag):
    with conn.cursor() as cur:
        cur.execute(JOURNAL_SQL)
        for table in TABLES:
            cur.execute(sql.SQL('CREATE TRIGGER _r2_capture AFTER INSERT OR UPDATE OR DELETE ON public.{} '
                'FOR EACH ROW EXECUTE FUNCTION public._r2_capture()').format(sql.Identifier(table)))
        cur.execute('INSERT INTO public._r2_control VALUES(1,%s::jsonb,%s)', (json.dumps(state), etag))
    conn.commit()


def materialize(conn, head):
    state, etag = head.read()
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public._r2_control')")
        exists = cur.fetchone()[0]
        if exists:
            cur.execute('SELECT etag FROM public._r2_control WHERE id=1')
            current = cur.fetchone()
            cur.execute('SELECT count(*) FROM public._r2_changes')
            clean = cur.fetchone()[0] == 0
            conn.commit()
            if current and current[0] == etag and clean:
                return state, etag
    conn.rollback()
    restore(conn, state, head.objects)
    install_journal(conn, state, etag)
    return state, etag


class ResearchCursor:
    def __init__(self, owner, *args, **kwargs):
        self.owner, self.args, self.kwargs = owner, args, kwargs
        self.cursors = {}; self.active = None

    def execute(self, query, params=None):
        text = query if isinstance(query, str) else query.as_string(self.owner.local)
        research = bool(re.search(r'\bresearch_backtests?\b|\bresearch_backtest_(cache|notices)\b|pg_\w*advisory_', text))
        target = self.owner.local if research else self.owner.source()
        kind = 'local' if research else 'source'
        if kind not in self.cursors:
            self.cursors[kind] = target.cursor(*self.args, **self.kwargs)
        self.active = self.cursors[kind]
        return self.active.execute(query, params)

    def __getattr__(self, name):
        if self.active is None:
            raise AttributeError(name)
        return getattr(self.active, name)

    def __iter__(self): return iter(self.active)
    def __enter__(self): return self
    def __exit__(self, *args): self.close()
    def close(self):
        for cur in self.cursors.values(): cur.close()


class ResearchConnection:
    def __init__(self, dsn, **kwargs):
        self.dsn, self.kwargs = dsn, kwargs
        self.local = local_connection(); self.remote = None
        self.head = Head(); self.poisoned = False
        self.state, self.etag = materialize(self.local, self.head)

    def source(self):
        if self.remote is None:
            source_dsn = self.dsn
            if os.getenv('PROJECT_DB_BACKEND', '').strip().lower() == 'r2':
                from common.project_db import current_runtime
                runtime = current_runtime()
                if runtime is None:
                    raise RuntimeError('Research input reads require a prepared R2 project runtime')
                # Never reuse a legacy/source DSN captured before runtime setup.
                source_dsn = runtime.dsn
            remote = psycopg2.connect(source_dsn, **self.kwargs)
            try:
                remote.set_session(readonly=True)
            except BaseException:
                remote.close()
                raise
            self.remote = remote
        return self.remote

    def cursor(self, *args, **kwargs): return ResearchCursor(self, *args, **kwargs)

    def set_session(self, *args, **kwargs):
        self.local.set_session(*args, **kwargs)
        remote_kwargs = {**kwargs, 'readonly': True}
        self.source().set_session(*args, **remote_kwargs)

    def commit(self):
        if self.poisoned: raise RuntimeError('R2 publication failed; working state must be discarded')
        if self.remote: self.remote.commit()
        self.local.commit()
        with self.local.cursor() as cur:
            cur.execute('SELECT id,table_name,operation,row_data,old_data FROM public._r2_changes ORDER BY id')
            rows = cur.fetchall()
        self.local.commit()
        if not rows: return
        try:
            refs = []
            chunk = []; size = 0
            for ident, table, operation, row, old in rows:
                change = dict(table=table, operation=operation, row=row, old=old)
                length = len(canonical(change))
                if chunk and size + length > 32 * 1024 * 1024:
                    refs.append(self.head.objects.write({'changes': chunk})); chunk=[]; size=0
                chunk.append(change); size+=length
            if chunk: refs.append(self.head.objects.write({'changes': chunk}))
            state = {**self.state, 'events': self.state['events'] + refs}
            etag = self.head.write(state, self.etag)
            with self.local.cursor() as cur:
                cur.execute('DELETE FROM public._r2_changes WHERE id<=%s', (rows[-1][0],))
                cur.execute('UPDATE public._r2_control SET head=%s::jsonb,etag=%s WHERE id=1',
                            (json.dumps(state), etag))
            self.local.commit(); self.state, self.etag = state, etag
        except Exception:
            self.poisoned = True
            self.local.rollback()
            raise

    def rollback(self):
        self.local.rollback()
        if self.remote: self.remote.rollback()

    def close(self):
        self.local.close()
        if self.remote: self.remote.close()

    def __enter__(self): return self
    def __exit__(self, kind, value, traceback):
        try:
            if kind is None: self.commit()
            else: self.rollback()
        finally: self.close()


def connect(dsn, **kwargs):
    return ResearchConnection(dsn, **kwargs) if backend() == 'r2' else psycopg2.connect(dsn, **kwargs)


def compact():
    head = Head()
    conn = local_connection()
    try:
        state, etag = materialize(conn, head)
        base, _ = export_base(conn, head.objects)
        conn.commit()
        new_state = {'version': 1, 'base': base, 'events': []}
        new_etag = head.write(new_state, etag)
        with conn.cursor() as cur:
            cur.execute('UPDATE public._r2_control SET head=%s::jsonb,etag=%s WHERE id=1',
                        (json.dumps(new_state), new_etag))
        conn.commit()
    finally: conn.close()


def runtime_code_hash():
    paths=set((ROOT/'analyses').glob('backtest*.py'))
    paths.update([ROOT/'analyses/factor_evaluation.py',ROOT/'common/research_r2.py',
        ROOT/'common/backtest_storage.py',ROOT/'maintenance/migrate_research_tables.py',
        ROOT/'maintenance/research_r2_smoke.py',ROOT/'common/costs.py',
        ROOT/'common/model_definitions.py',ROOT/'analyses/paper_trial.py',
        ROOT/'analyses/europe_execution.py',ROOT/'analyses/europe_market.py'])
    for name in ('backtest_parameter','backtest_ml','backtest_europe','backtest_europe_horizons',
        'backtest_europe_ml','backtest_elastic_net','backtest_extra_trees','backtest_diagnostic','factor_evaluation'):
        paths.add(ROOT/'.github/workflows'/f'{name}.yml')
    digest=hashlib.sha256()
    for path in sorted(paths):
        digest.update(str(path.relative_to(ROOT)).encode());digest.update(b'\0');digest.update(path.read_bytes())
    return digest.hexdigest()


def smoke_proof_head():
    proof=Head()
    proof.key=proof.objects.prefix+'/research-smoke-proof.json'
    return proof
