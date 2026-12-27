"""Verified project snapshots. This module never switches or deletes the source."""
from contextlib import contextmanager
from common.project_maintenance import coordinated_write
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn

from common.backtest_storage import R2Store, store
from common.research_r2 import canonical_record
from common.project_locale import database_locale,require_compatible

PREFIX = 'project/v1'
CHUNK = 1024 * 1024
MAX_DUMP = 8 * 1024**3


def file_digest(path):
    digest = hashlib.sha256()
    size = 0
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b''):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def verify_file(path, reference):
    if file_digest(path) != (reference['sha256'], reference['bytes']):
        raise ValueError('Checkpoint file checksum/size mismatch')


def object_store():
    existing = store()
    return R2Store(existing.client, existing.bucket, PREFIX + '/manifests')


def validate_reference(reference):
    digest = reference.get('sha256', '')
    if (not re.fullmatch('[0-9a-f]{64}', digest)
            or type(reference.get('bytes')) is not int
            or not 0 < reference['bytes'] <= MAX_DUMP
            or reference.get('key') != f'{PREFIX}/dumps/{digest}.dump'):
        raise ValueError('Invalid project checkpoint reference')


def download(objects, reference, path):
    validate_reference(reference)
    response = objects.client.get_object(Bucket=objects.bucket, Key=reference['key'])
    body = response['Body']
    count = 0
    try:
        with open(path, 'wb') as stream:
            while True:
                chunk = body.read(min(CHUNK, reference['bytes'] - count + 1))
                if not chunk:
                    break
                count += len(chunk)
                if count > reference['bytes']:
                    raise ValueError('Checkpoint download exceeds declared size')
                stream.write(chunk)
    finally:
        body.close()
    verify_file(path, reference)


@coordinated_write
def upload(objects, path, *, readback_path=None):
    """Upload and verify every stored byte; optionally retain that R2 readback."""
    if readback_path is not None and Path(readback_path).resolve() == Path(path).resolve():
        raise ValueError('Checkpoint readback must differ from upload source')
    digest, size = file_digest(path)
    reference = dict(sha256=digest, bytes=size, key=f'{PREFIX}/dumps/{digest}.dump')
    validate_reference(reference)
    # Simultaneous uploads of this key have identical contents. It is never a mutable head.
    objects.client.upload_file(str(path), objects.bucket, reference['key'],
                               ExtraArgs={'ContentType': 'application/octet-stream'})
    if readback_path is None:
        with tempfile.TemporaryDirectory() as temp:
            download(objects, reference, Path(temp) / 'readback.dump')
    else:
        download(objects, reference, readback_path)
    return reference


def pg_environment(dsn, *, readonly):
    """Pass credentials through libpq's environment, never shell or argv."""
    params = parse_dsn(dsn)
    keys = {'host': 'PGHOST', 'hostaddr': 'PGHOSTADDR', 'port': 'PGPORT',
            'dbname': 'PGDATABASE', 'user': 'PGUSER', 'password': 'PGPASSWORD',
            'sslmode': 'PGSSLMODE', 'sslcert': 'PGSSLCERT', 'sslkey': 'PGSSLKEY',
            'sslrootcert': 'PGSSLROOTCERT', 'connect_timeout': 'PGCONNECT_TIMEOUT',
            'application_name': 'PGAPPNAME'}
    if set(params) - set(keys) - {'options'}:
        raise ValueError('Unsupported libpq connection options')
    env = {key: value for key, value in os.environ.items() if not key.startswith('PG')}
    env.update({keys[key]: value for key, value in params.items() if key in keys})
    env['PGCONNECT_TIMEOUT'] = '30'
    env['PGOPTIONS'] = ('-c timezone=UTC -c extra_float_digits=3 '
                        + ('-c default_transaction_read_only=on' if readonly else ''))
    return env


def run_pg(command, dsn, *, readonly, stdout=None, stdin=None):
    environment = pg_environment(dsn, readonly=readonly)
    executable = command[0]
    container = os.getenv('PROJECT_PG_CONTAINER')
    if container:
        if not re.fullmatch('[a-zA-Z0-9_-]+', container):
            raise ValueError('Invalid PostgreSQL service container')
        prefix = ['docker', 'exec', '-i']
        for key in sorted(environment):
            if key.startswith('PG'):
                prefix += ['-e', key]
        command = prefix + [container] + command
    result = subprocess.run(command, env=environment,
                            stdout=stdout if stdout is not None else subprocess.DEVNULL,
                            stdin=stdin, stderr=subprocess.PIPE)
    if result.returncode:
        # libpq diagnostics can include connection strings. Keep them out of Actions artifacts/logs.
        raise RuntimeError(f'{executable} failed with exit code {result.returncode}')


def validate_local(dsn):
    params = parse_dsn(dsn)
    if (params.get('host') not in ('localhost', '127.0.0.1', '::1')
            or params.get('dbname') not in ('project_r2_verify','project_r2_compact_verify')
            or params.get('hostaddr') not in (None, '127.0.0.1', '::1')):
        raise ValueError('Restore requires isolated localhost database project_r2_verify')


def table_names(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname='public' AND c.relkind IN ('r','p') ORDER BY c.relname")
        return [row[0] for row in cur.fetchall()]


def fingerprint(conn, table, *, references=None):
    """Compare full-precision JSON values independent of row order and JSON formatting."""
    leaves = []
    with conn.cursor(name='project_snapshot_rows') as cur:
        cur.itersize = 1000
        cur.execute(sql.SQL('SELECT row_to_json(t)::text FROM public.{} t').format(sql.Identifier(table)))
        for row in cur:
            if references is not None:references.observe(row[0])
            leaves.append(hashlib.sha256(canonical_record(row[0])).digest())
    digest = hashlib.sha256()
    for leaf in sorted(leaves):
        digest.update(leaf)
    return dict(rows=len(leaves), sha256=digest.hexdigest())


def normalize_catalogue(schema):
    # Catalogue rows describe sets of objects; their order depends on the database
    # collation/provider. Column position remains strict and is never reordered.
    return {key: (rows if key == 'columns' else sorted(rows, key=lambda row: json.dumps(row)))
            for key, rows in schema.items()}


def schema_signature(conn):
    """Include columns, defaults, constraints, indexes, functions, policies and triggers."""
    queries = {
        'columns': "SELECT c.relname,a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,"
                   "a.attidentity,a.attgenerated,pg_get_expr(d.adbin,d.adrelid) FROM pg_class c "
                   "JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid "
                   "LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum "
                   "WHERE n.nspname='public' AND c.relkind IN ('r','p') AND a.attnum>0 AND NOT a.attisdropped "
                   "ORDER BY c.relname,a.attnum",
        'constraints': "SELECT conrelid::regclass::text,conname,pg_get_constraintdef(oid) "
                       "FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY 1,2",
        'indexes': "SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname='public' ORDER BY 1,2",
        'functions': "SELECT p.oid::regprocedure::text,pg_get_functiondef(p.oid) FROM pg_proc p "
                     "WHERE p.pronamespace='public'::regnamespace AND p.prokind IN ('f','p') ORDER BY 1",
        'triggers': "SELECT c.relname,t.tgname,pg_get_triggerdef(t.oid) FROM pg_trigger t "
                    "JOIN pg_class c ON c.oid=t.tgrelid WHERE c.relnamespace='public'::regnamespace "
                    "AND NOT t.tgisinternal ORDER BY 1,2",
        'policies': "SELECT tablename,policyname,permissive,roles::text,cmd,qual,with_check "
                    "FROM pg_policies WHERE schemaname='public' ORDER BY 1,2",
        'rls': "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class "
               "WHERE relnamespace='public'::regnamespace AND relkind IN ('r','p') ORDER BY 1",
        'sequences': "SELECT sequencename,data_type,start_value,min_value,max_value,increment_by,cycle,cache_size "
                     "FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename",
    }
    result = {}
    with conn.cursor() as cur:
        for name, query in queries.items():
            cur.execute(query)
            result[name] = [list(row) for row in cur.fetchall()]
    return normalize_catalogue(result)


@contextmanager
def snapshot_connection(dsn):
    conn = psycopg2.connect(dsn, connect_timeout=30,
                           options='-c timezone=UTC -c extra_float_digits=3')
    conn.set_session(readonly=True, isolation_level='REPEATABLE READ')
    try:
        # Transaction poolers can ignore startup options. Enforce serialization
        # in the actual transaction used for fingerprints, not only at connect.
        with conn.cursor() as cur:
            cur.execute("SET LOCAL TIME ZONE 'UTC'")
            cur.execute("SET LOCAL extra_float_digits=3")
            cur.execute("SET LOCAL DateStyle='ISO, YMD'")
            cur.execute("SELECT current_setting('extra_float_digits'),current_setting('TimeZone')")
            if cur.fetchone() != ('3', 'UTC'):
                raise ValueError('PostgreSQL snapshot serialization contract not applied')
        yield conn
    finally:
        conn.rollback()
        conn.close()


def sequence_states(conn):
    """Read exact public sequence values, including never-called sequences."""
    result = []
    with conn.cursor() as cur:
        cur.execute("SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace "
                    "AND relkind='S' ORDER BY relname")
        for name in [row[0] for row in cur.fetchall()]:
            cur.execute(sql.SQL('SELECT last_value,is_called FROM {}').format(sql.Identifier('public',name)))
            value,called = cur.fetchone()
            result.append(dict(schema='public',name=name,last_value=value,is_called=called))
    return result


def verify_restore(path, dsn, expected, schema, *, sequences=None, reference_inventory=None):
    validate_local(dsn)
    # Require a pristine service, never clean/drop an existing database for a test.
    with snapshot_connection(dsn) as conn:
        if table_names(conn):
            raise ValueError('Restore database must be empty')
    # pg_dump contains CREATE SCHEMA public. Remove only the empty local schema;
    # RESTRICT also rejects unexpected functions, views or other existing objects.
    local = psycopg2.connect(dsn, connect_timeout=30)
    try:
        with local, local.cursor() as cur:
            cur.execute('DROP SCHEMA IF EXISTS public RESTRICT')
    finally:
        local.close()
    with open(path, 'rb') as stream:
        run_pg(['pg_restore', '--exit-on-error', '--no-owner', '--no-acl',
                '--dbname='+parse_dsn(dsn)['dbname']], dsn, readonly=False, stdin=stream)
    with snapshot_connection(dsn) as conn:
        if sequences is not None and sequence_states(conn) != sequences:
            raise ValueError('Restored sequence state differs')
        actual_schema = schema_signature(conn)
        schema = normalize_catalogue(schema)
        if actual_schema != schema:
            differences = [key for key in schema if schema[key] != actual_schema.get(key)]
            if 'constraints' in differences:
                expected_constraints = {tuple(item) for item in schema['constraints']}
                actual_constraints = {tuple(item) for item in actual_schema['constraints']}
                print('Constraint source-only: ' + repr(sorted(expected_constraints - actual_constraints)), flush=True)
                print('Constraint restored-only: ' + repr(sorted(actual_constraints - expected_constraints)), flush=True)
            raise ValueError('Restored schema differs: ' + ','.join(differences))
        if table_names(conn) != sorted(expected):
            raise ValueError('Restored table inventory differs')
        from common.project_provenance import ReferenceInventory
        references = ReferenceInventory() if reference_inventory is not None else None
        actual = {}
        for table in expected:
            actual[table] = fingerprint(conn, table, references=references)
            if actual[table] != expected[table]:
                raise ValueError('Restored rows differ: ' + table)
            print(f'Verified restored table: {table} ({actual[table]["rows"]} rows)', flush=True)
        if references is not None and references.report() != reference_inventory:
            raise ValueError('Restored project reference inventory differs')
    return actual


@coordinated_write
def export_and_verify(source_dsn, local_dsn, *, include_internal=False, source_backend='supabase', objects=None,
                      observer=None, purpose='snapshot_export'):
    if source_backend not in ('supabase','r2'):
        raise ValueError('Unknown checkpoint source backend')
    validate_local(local_dsn)
    objects = objects or object_store()
    with tempfile.TemporaryDirectory() as temp:
        dump = Path(temp) / 'project.dump'
        with snapshot_connection(source_dsn) as source:
            with source.cursor() as cur:
                cur.execute('SELECT pg_export_snapshot()')
                snapshot = cur.fetchone()[0]
            schema = schema_signature(source)
            locale = database_locale(source)
            if observer is not None:
                with snapshot_connection(local_dsn) as target:
                    require_compatible(locale,database_locale(target))
            observed = observer(source) if observer is not None else None
            # Sequence values are not MVCC snapshots. Compaction holds the
            # exclusive writer lease with every application connection closed.
            # Only that path adds exact sequence-state verification.
            sequences = sequence_states(source) if include_internal else None
            from common.project_provenance import ReferenceInventory
            references = ReferenceInventory()
            tables = {}
            for table in table_names(source):
                tables[table] = fingerprint(source, table, references=references)
                print(f'Captured source table: {table} ({tables[table]["rows"]} rows)', flush=True)
            with open(dump, 'wb') as stream:
                internal = ['--schema=project_r2_internal','--exclude-table-data=project_r2_internal.*'] if include_internal else []
                run_pg(['pg_dump', '--format=custom', '--compress=6', '--schema=public', *internal,
                        '--no-owner', '--no-acl', '--lock-wait-timeout=5s',
                        '--snapshot=' + snapshot], source_dsn, readonly=True, stdout=stream)
        downloaded = Path(temp) / 'restored.dump'
        # Restore the bytes actually read back and verified from R2. Reusing
        # this private temporary file avoids downloading the full dump twice.
        reference = upload(objects, dump, readback_path=downloaded)
        staged_value = dict(version=1,phase='unverified',dump=reference,
                            tables=tables,schema=schema,production_backend=source_backend,
                            reference_inventory=references.report(),
                            database_locale=locale,
                            source_run=os.getenv('GITHUB_RUN_ID','local'))
        if sequences is not None:staged_value['sequence_states'] = sequences
        if observed is not None:staged_value['observed_queries'] = observed
        staged = objects.write(staged_value)
        print('Staged checkpoint reference: ' + repr(staged), flush=True)
        verify_restore(downloaded, local_dsn, tables, schema,sequences=sequences,
                       reference_inventory=references.report())
        if observer is not None:
            with snapshot_connection(local_dsn) as target:
                if observer(target) != observed:
                    raise ValueError('Restored query/model observations differ from source snapshot')
        # Publish only an immutable verified manifest; never replace the production head here.
        manifest = dict(version=1, phase='shadow_verified', dump=reference,
                        tables=tables, schema=schema, source_sha=os.getenv('GITHUB_SHA', 'local'),
                        source_run=os.getenv('GITHUB_RUN_ID', 'local'),
                        production_backend=source_backend, source_modified=False)
        from common.project_snapshot_origin import origin
        manifest['creation'] = origin(os.environ, source_backend=source_backend,
                                      include_internal=include_internal, purpose=purpose)
        manifest['reference_inventory'] = references.report()
        manifest['database_locale'] = locale
        if observed is not None:manifest['observed_queries'] = observed
        if sequences is not None:manifest['sequence_states'] = sequences
        manifest_ref = objects.write(manifest)
        return dict(status='project_snapshot_restore_verified', manifest=manifest_ref,
                    dump_bytes=reference['bytes'], tables=tables,
                    database_locale=locale,observed_queries=observed,
                    production_backend=source_backend, source_modified=False)


@coordinated_write
def recover_and_verify(staged_reference, local_dsn, *, observer=None):
    """Recheck an immutable staged snapshot without rereading or modifying its source."""
    validate_local(local_dsn)
    objects = object_store()
    staged_reference = {key: dict(value) for key, value in staged_reference.items()}
    staged_reference['_backtest_object'].setdefault('bucket', objects.bucket)
    staged = objects.read(staged_reference)
    if staged.get('version') != 1 or staged.get('phase') != 'unverified':
        raise ValueError('Expected an explicitly unverified project checkpoint')
    if 'observed_queries' in staged:
        if observer is None:
            raise ValueError('Staged model/query proof requires the matching observer')
        with snapshot_connection(local_dsn) as target:
            require_compatible(staged['database_locale'],database_locale(target))
    with tempfile.TemporaryDirectory() as temp:
        dump = Path(temp) / 'project.dump'
        download(objects, staged['dump'], dump)
        tables = verify_restore(dump, local_dsn, staged['tables'], staged['schema'],
                                sequences=staged.get('sequence_states'),
                                reference_inventory=staged.get('reference_inventory'))
        if 'observed_queries' in staged:
            with snapshot_connection(local_dsn) as target:
                if observer(target) != staged['observed_queries']:
                    raise ValueError('Recovered query/model observations differ from source snapshot')
    backend = staged.get('production_backend','supabase')
    if backend not in ('supabase','r2'):raise ValueError('Unknown checkpoint source backend')
    verified = {**staged, 'phase': 'shadow_verified', 'recovered_from': staged_reference,
                'production_backend': backend, 'source_modified': False,
                'verification_sha': os.getenv('GITHUB_SHA', 'local'),
                'verification_run': os.getenv('GITHUB_RUN_ID', 'local')}
    reference = objects.write(verified)
    return dict(status='project_snapshot_restore_verified', manifest=reference,
                dump_bytes=staged['dump']['bytes'], tables=tables,
                production_backend=backend, source_modified=False)
