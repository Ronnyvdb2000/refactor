"""Checkpoint tests include a real pg_dump/R2/pg_restore round trip in CI."""
import hashlib
import io
import os
from pathlib import Path
from unittest.mock import Mock

import psycopg2
from psycopg2.extensions import make_dsn
import pytest
from botocore.exceptions import ClientError
from common import project_checkpoint as project


class MemoryS3:
    def __init__(self):
        self.data = {}

    def upload_file(self, path, bucket, key, **kwargs):
        self.data[key] = Path(path).read_bytes()

    def put_object(self, Bucket, Key, Body, IfMatch=None, IfNoneMatch=None, **kwargs):
        previous = self.data.get(Key)
        if ((IfMatch is not None and (previous is None or hashlib.sha256(previous).hexdigest() != IfMatch))
                or (IfNoneMatch == '*' and previous is not None)):
            raise ClientError({'Error':{'Code':'PreconditionFailed'},
                               'ResponseMetadata':{'HTTPStatusCode':412}},'PutObject')
        self.data[Key] = Body

    def get_object(self, Bucket, Key):
        if Key not in self.data:
            raise ClientError({'Error':{'Code':'NoSuchKey'},'ResponseMetadata':{'HTTPStatusCode':404}},'GetObject')
        return {'Body': io.BytesIO(self.data[Key]),'ETag':hashlib.sha256(self.data[Key]).hexdigest()}


@pytest.fixture
def objects():
    return project.R2Store(MemoryS3(), 'private-test', project.PREFIX + '/manifests')


def test_roundtrip_checks_stored_bytes(objects, tmp_path):
    original = tmp_path / 'input.dump'
    original.write_bytes(b'PGDMP' + os.urandom(2 * 1024 * 1024))
    reference = project.upload(objects, original)
    restored = tmp_path / 'output.dump'
    project.download(objects, reference, restored)
    assert restored.read_bytes() == original.read_bytes()
    objects.client.data[reference['key']] = b'corrupt'
    with pytest.raises(ValueError, match='checksum'):
        project.download(objects, reference, restored)


def test_oversized_download_stops(objects, tmp_path):
    content = b'dump'
    digest = hashlib.sha256(content).hexdigest()
    ref = dict(sha256=digest, bytes=4, key=f'{project.PREFIX}/dumps/{digest}.dump')
    objects.client.data[ref['key']] = content + b'extra'
    with pytest.raises(ValueError, match='declared size'):
        project.download(objects, ref, tmp_path / 'invalid.dump')


def test_upload_retains_verified_r2_readback_once(objects, tmp_path, monkeypatch):
    original, readback = tmp_path / 'input.dump', tmp_path / 'readback.dump'
    original.write_bytes(b'PGDMP verified stored bytes')
    get = Mock(wraps=objects.client.get_object)
    monkeypatch.setattr(objects.client, 'get_object', get)
    reference = project.upload(objects, original, readback_path=readback)
    project.verify_file(readback, reference)
    assert readback.read_bytes() == original.read_bytes()
    assert sum(call.kwargs['Key'].endswith('.dump') for call in get.call_args_list) == 1


def test_retained_readback_rejects_corrupt_stored_upload(objects, tmp_path, monkeypatch):
    original = tmp_path / 'input.dump'
    original.write_bytes(b'PGDMP valid source')
    upload = objects.client.upload_file

    def corrupt(path, bucket, key, **kwargs):
        upload(path, bucket, key, **kwargs)
        objects.client.data[key] = b'x' * original.stat().st_size

    monkeypatch.setattr(objects.client, 'upload_file', corrupt)
    with pytest.raises(ValueError, match='checksum'):
        project.upload(objects, original, readback_path=tmp_path / 'readback.dump')


def test_readback_cannot_overwrite_upload_source(objects, tmp_path):
    original = tmp_path / 'input.dump'
    original.write_bytes(b'PGDMP source')
    with pytest.raises(ValueError, match='differ'):
        project.upload(objects, original, readback_path=original)
    assert original.read_bytes() == b'PGDMP source'
    assert not any(key.endswith('.dump') for key in objects.client.data)


@pytest.mark.parametrize('dsn', [
    'postgresql://user:pass@production.example/project_r2_verify',
    'postgresql://user:pass@localhost/postgres',
    'host=localhost hostaddr=203.0.113.5 dbname=project_r2_verify',
])
def test_restore_rejects_other_databases(dsn):
    with pytest.raises(ValueError, match='isolated'):
        project.validate_local(dsn)


def test_credentials_are_not_command_arguments(monkeypatch):
    called = Mock(return_value=Mock(returncode=0))
    monkeypatch.setattr(project.subprocess, 'run', called)
    monkeypatch.setenv('PGSERVICE', 'untrusted-service')
    project.run_pg(['pg_dump', '--schema=public'],
                   'postgresql://writer:private-password@source.example/postgres?sslmode=require', readonly=True)
    args, kwargs = called.call_args
    assert 'private-password' not in str(args)
    assert kwargs['env']['PGPASSWORD'] == 'private-password'
    assert 'PGSERVICE' not in kwargs['env']
    assert 'default_transaction_read_only=on' in kwargs['env']['PGOPTIONS']


def test_command_failure_does_not_expose_credentials(monkeypatch):
    monkeypatch.setattr(project.subprocess, 'run', Mock(return_value=Mock(
        returncode=1, stderr=b'password=private-password connection failed')))
    with pytest.raises(RuntimeError, match='pg_dump failed with exit code 1') as error:
        project.run_pg(['pg_dump'], 'postgresql://u:private-password@source/db', readonly=True)
    assert 'private-password' not in str(error.value)


def test_catalogue_order_does_not_change_constraint_meaning():
    schema = dict(columns=[['t', 'first'], ['t', 'second']],
                  constraints=[['sel_par', 'pk', 'PRIMARY KEY (id)'],
                               ['selecties', 'pk', 'PRIMARY KEY (id)']])
    reordered = {**schema, 'constraints': list(reversed(schema['constraints']))}
    assert project.normalize_catalogue(schema) == project.normalize_catalogue(reordered)
    changed = {**schema, 'constraints': [['sel_par', 'pk', 'PRIMARY KEY (other)']]}
    assert project.normalize_catalogue(schema) != project.normalize_catalogue(changed)
    changed_columns = {**schema, 'columns': list(reversed(schema['columns']))}
    assert project.normalize_catalogue(schema) != project.normalize_catalogue(changed_columns)


@pytest.fixture
def native():
    dsn = os.getenv('LOCAL_PROJECT_VERIFY_DB_URL')
    if not dsn:
        pytest.skip('Requires the dedicated PostgreSQL service and PostgreSQL 17 clients')
    project.validate_local(dsn)
    admin = psycopg2.connect(make_dsn(dsn, dbname='postgres'))
    admin.autocommit = True
    with admin.cursor() as cur:
        cur.execute('DROP DATABASE IF EXISTS project_r2_source WITH (FORCE)')
        cur.execute('CREATE DATABASE project_r2_source')
    local = psycopg2.connect(dsn)
    with local, local.cursor() as cur:
        cur.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
    local.close()
    source_dsn = make_dsn(dsn, dbname='project_r2_source')
    source = psycopg2.connect(source_dsn)
    with source, source.cursor() as cur:
        cur.execute('''
            CREATE TABLE public.parent(id bigserial PRIMARY KEY, precise numeric, score double precision, payload jsonb);
            CREATE TABLE public.child(id integer PRIMARY KEY, parent_id bigint REFERENCES public.parent(id));
            CREATE TABLE public.empty_table(id integer);
            INSERT INTO public.parent(precise,score,payload) VALUES
                (0.123456789012345678901234567890,0.12345678901234568,'{"unicode":"é中","nested":[1,true,null]}');
            INSERT INTO public.child VALUES(1,1);
            ALTER TABLE public.parent ENABLE ROW LEVEL SECURITY;
            CREATE POLICY private ON public.parent USING(false);
            CREATE FUNCTION public.unchanged() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RETURN NEW; END $$;
            CREATE TRIGGER intact BEFORE UPDATE ON public.parent
                FOR EACH ROW EXECUTE FUNCTION public.unchanged();
        ''')
    source.close()
    yield source_dsn, dsn
    with admin.cursor() as cur:
        cur.execute('DROP DATABASE project_r2_source WITH (FORCE)')
    admin.close()


def test_native_full_checkpoint_roundtrip(native, objects, monkeypatch):
    source_dsn, local_dsn = native
    monkeypatch.setattr(project, 'object_store', lambda: objects)
    get = Mock(wraps=objects.client.get_object)
    monkeypatch.setattr(objects.client, 'get_object', get)
    report = project.export_and_verify(source_dsn, local_dsn)
    assert report['status'] == 'project_snapshot_restore_verified'
    assert report['tables']['empty_table']['rows'] == 0
    assert report['production_backend'] == 'supabase'
    dump_reads = [call for call in get.call_args_list if call.kwargs['Key'].endswith('.dump')]
    assert len(dump_reads) == 1
    assert report['source_modified'] is False
    with project.snapshot_connection(local_dsn) as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT precise::text FROM public.parent')
            assert cur.fetchone()[0] == '0.123456789012345678901234567890'
    sequence_conn = psycopg2.connect(local_dsn)
    try:
        with sequence_conn, sequence_conn.cursor() as cur:
            cur.execute("SELECT nextval('public.parent_id_seq')")
            assert cur.fetchone()[0] == 2
    finally:
        sequence_conn.close()
    with project.snapshot_connection(source_dsn) as conn:
        assert project.fingerprint(conn, 'parent') == report['tables']['parent']


def test_native_restore_rejects_nonempty_target(native, tmp_path):
    _, local_dsn = native
    conn = psycopg2.connect(local_dsn)
    with conn, conn.cursor() as cur:
        cur.execute('CREATE TABLE keep_me(id integer)')
    conn.close()
    with pytest.raises(ValueError, match='empty'):
        project.verify_restore(tmp_path / 'not-used.dump', local_dsn, {}, {})


def test_native_failed_restore_stays_unverified_until_recovery(native, objects, monkeypatch):
    source_dsn, local_dsn = native
    monkeypatch.setattr(project, 'object_store', lambda: objects)
    original_restore = project.verify_restore
    monkeypatch.setattr(project, 'verify_restore', Mock(side_effect=ValueError('mismatch')))
    with pytest.raises(ValueError, match='mismatch'):
        project.export_and_verify(source_dsn, local_dsn)
    import gzip
    references = [{'_backtest_object': dict(version=1, bucket=objects.bucket,
                  key=key, sha256=key.split('/')[-1].split('.')[0],
                  raw_bytes=len(gzip.decompress(body)))}
                  for key, body in objects.client.data.items() if '/manifests/' in key]
    manifests = [objects.read(reference) for reference in references]
    assert manifests and all(value['phase'] == 'unverified' for value in manifests)
    monkeypatch.setattr(project, 'verify_restore', original_restore)
    report = project.recover_and_verify(references[0], local_dsn)
    verified = objects.read(report['manifest'])
    assert verified['phase'] == 'shadow_verified'
    assert verified['recovered_from'] == references[0]
    assert verified['dump'] == manifests[0]['dump']
    assert report['tables']['parent']['rows'] == 1


def test_native_pooler_ignored_startup_options_do_not_round_floats(native, objects, monkeypatch):
    source_dsn, local_dsn = native
    original_connect = psycopg2.connect
    conn = original_connect(source_dsn)
    with conn, conn.cursor() as cur:
        cur.execute('ALTER DATABASE project_r2_source SET extra_float_digits=0')
    conn.close()
    def pooler_connect(dsn, **kwargs):
        kwargs.pop('options', None)
        return original_connect(dsn, **kwargs)
    monkeypatch.setattr(project.psycopg2, 'connect', pooler_connect)
    monkeypatch.setattr(project, 'object_store', lambda: objects)
    report = project.export_and_verify(source_dsn, local_dsn)
    assert report['status'] == 'project_snapshot_restore_verified'
    with project.snapshot_connection(local_dsn) as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT score::text FROM public.parent')
            assert cur.fetchone()[0] == '0.12345678901234568'


def test_native_query_observer_compares_the_exported_snapshot_and_restored_copy(native,objects):
    source_dsn,local_dsn = native
    observed = []
    def observe(conn):
        with conn.cursor() as cur:
            cur.execute('SHOW transaction_read_only')
            assert cur.fetchone()[0] == 'on'
            cur.execute('SELECT precise::text,score::text FROM parent ORDER BY id')
            value = [list(row) for row in cur.fetchall()]
        observed.append(value)
        return dict(rows=value)
    report = project.export_and_verify(source_dsn,local_dsn,objects=objects,observer=observe)
    assert len(observed) == 2 and observed[0] == observed[1]
    assert report['observed_queries'] == dict(rows=observed[0])
    assert objects.read(report['manifest'])['observed_queries'] == report['observed_queries']
    assert report['database_locale']['provider'] in ('c','i')


def test_native_different_query_results_cannot_publish_or_bypass_proof_on_recovery(native,objects,monkeypatch):
    source_dsn,local_dsn = native
    from psycopg2.extensions import parse_dsn
    def observe(conn):return dict(database_is_source=parse_dsn(conn.dsn)['dbname']=='project_r2_source')
    with pytest.raises(ValueError,match='observations differ'):
        project.export_and_verify(source_dsn,local_dsn,objects=objects,observer=observe)
    import gzip
    references = [{'_backtest_object':dict(version=1,bucket=objects.bucket,key=key,
                   sha256=key.split('/')[-1].split('.')[0],raw_bytes=len(gzip.decompress(body)))}
                  for key,body in objects.client.data.items() if '/manifests/' in key]
    assert len(references) == 1 and objects.read(references[0])['phase'] == 'unverified'
    monkeypatch.setattr(project,'object_store',lambda:objects)
    with pytest.raises(ValueError,match='matching observer'):
        project.recover_and_verify(references[0],local_dsn)


def test_native_observer_cannot_write_to_source(native,objects):
    source_dsn,local_dsn = native
    def observe(conn):
        with conn.cursor() as cur:cur.execute('DELETE FROM parent')
    with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
        project.export_and_verify(source_dsn,local_dsn,objects=objects,observer=observe)
    assert set(objects.client.data) == {'project/v1/maintenance-lease.json'}


def test_native_reference_inventory_matches_restored_embedded_json(native, objects):
    import json
    source_dsn, local_dsn = native
    conn = psycopg2.connect(source_dsn)
    try:
        with conn, conn.cursor() as cur:
            cur.execute('UPDATE public.parent SET payload=%s::jsonb',
                        (json.dumps({'archive':json.dumps({'checkpoint':'a'*64,
                            'path':'project/v1/probes/123/head.json'})}),))
    finally:conn.close()
    report = project.export_and_verify(source_dsn,local_dsn,objects=objects)
    manifest = objects.read(report['manifest'])
    audit = manifest['reference_inventory']
    assert audit['rows'] == sum(t['rows'] for t in report['tables'].values())
    assert audit['paths'] == ['project/v1/probes/123/head.json']
    assert audit['checkpoints'] == ['a'*64]
    assert audit['requires_resolution'] is True


def test_native_recovery_rejects_forged_reference_inventory(native, objects, monkeypatch):
    source_dsn, local_dsn = native
    report = project.export_and_verify(source_dsn,local_dsn,objects=objects)
    manifest = objects.read(report['manifest'])
    manifest['phase'] = 'unverified'
    manifest['reference_inventory']['rows'] += 1
    staged = objects.write(manifest)
    conn = psycopg2.connect(local_dsn)
    try:
        with conn,conn.cursor() as cur:cur.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
    finally:conn.close()
    monkeypatch.setattr(project,'object_store',lambda:objects)
    with pytest.raises(ValueError,match='reference inventory differs'):
        project.recover_and_verify(staged,local_dsn)
