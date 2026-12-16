"""Native full checkpoint -> explicit runtime -> commit -> fresh restart proof."""
import hashlib
import json
from pathlib import Path

import psycopg2
import pytest

from common import project_checkpoint as checkpoint
from common.backtest_storage import R2Store,MARKER
from common.project_journal import Journal
from common.project_runtime import prepared
from common.project_db import connect
from test_project_checkpoint import native
from test_project_journal import MemoryS3


class FilesS3(MemoryS3):
    def upload_file(self,path,bucket,key,**kwargs):
        raw = Path(path).read_bytes()
        self.values[key] = (raw,hashlib.sha256(raw).hexdigest())


def clear_runner(dsn):
    conn = psycopg2.connect(dsn)
    try:
        with conn,conn.cursor() as cur:
            cur.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
            cur.execute('DROP SCHEMA IF EXISTS project_r2_internal CASCADE')
    finally:
        conn.close()


def test_native_full_runtime_bootstrap_and_restart(native,monkeypatch,tmp_path):
    source_dsn,local_dsn = native
    client = FilesS3()
    objects = R2Store(client,'private-test','project/v1/manifests')
    monkeypatch.setattr(checkpoint,'object_store',lambda:objects)
    report = checkpoint.export_and_verify(source_dsn,local_dsn)
    journal = Journal(R2Store(client,'private-test','project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.chdir(tmp_path)
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects):
        with connect('postgresql://never-contact-source.invalid/db') as conn:
            with conn.cursor() as cur:
                cur.execute('UPDATE parent SET precise=7 WHERE id=1')
    assert journal.read()[0]['sequence'] == 1
    timing = json.loads(Path('results/project_r2_writer_timing.json').read_text())
    assert timing['status'] == 'completed'
    phases = timing['restore_phases']
    assert set(phases) == {'checkpoint_download_seconds', 'checkpoint_restore_verify_seconds',
                           'capture_install_seconds', 'journal_recovery_seconds',
                           'analyze_seconds', 'access_configure_seconds'}
    assert all(value >= 0 for value in phases.values())
    assert sum(phases.values()) <= timing['restore_seconds'] + .01
    with psycopg2.connect(local_dsn) as admin, admin.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_stats WHERE schemaname='public' AND tablename='parent'")
        assert cur.fetchone()[0] > 0
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects):
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT precise FROM parent WHERE id=1')
                assert cur.fetchone()[0] == 7
    assert journal.read()[0]['sequence'] == 1
    with checkpoint.snapshot_connection(source_dsn) as source:
        assert checkpoint.fingerprint(source,'parent') == report['tables']['parent']

def test_runtime_rejects_admin_role_and_connection_override_before_network(monkeypatch):
    from common.project_runtime import Runtime
    from types import SimpleNamespace
    with pytest.raises(ValueError,match='restricted'):
        Runtime('postgresql://postgres:p@localhost/project_r2_verify',None,None)
    runtime = Runtime('postgresql://project_r2_app:p@localhost/project_r2_verify',None,
                      SimpleNamespace(require=lambda:pytest.fail('network must not be touched')))
    for kwargs in ({'host':'production'}, {'user':'postgres'}, {'async_':True},
                   {'options':'-c standard_conforming_strings=off'}):
        with pytest.raises(ValueError,match='overrides'):
            runtime.connect(**kwargs)


def test_native_late_recovery_failure_never_exposes_partial_database(native,monkeypatch,tmp_path):
    import json
    from uuid import uuid4
    from common.project_changes import install,pending
    from common.project_sequences import snapshot
    from common.project_recovery import RecoveryFailure
    from common.project_db import connect
    source_dsn,local_dsn=native
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    report=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    head=journal.initialize(report['manifest'][MARKER]['sha256'],report['manifest'])
    connection=psycopg2.connect(local_dsn)
    try:
        install(connection);connection.commit()
        with connection.cursor() as cur:cur.execute('UPDATE parent SET precise=23 WHERE id=1')
        changes,sequences=pending(connection),snapshot(connection)
        connection.rollback()
    finally:connection.close()
    head=journal.append(*head,str(uuid4()),dict(changes=changes,sequences=sequences))
    invalid=dict(schema='public',table='child',operation='INSERT',old=None,
                 new=json.dumps(dict(id=99,parent_id=999)))
    head=journal.append(*head,str(uuid4()),dict(changes=[invalid],sequences=sequences))
    clear_runner(local_dsn)
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RecoveryFailure):
        with prepared(local_dsn,journal,report['manifest'],objects):
            pytest.fail('A partially recovered database must never reach an application')
    with pytest.raises(RuntimeError,match='not enabled'):connect()
    assert journal.read()[0]['sequence']==head[0]['sequence']
    timing = json.loads(Path('results/project_r2_writer_timing.json').read_text())
    assert timing['status'] == 'failed'
    assert 'journal_recovery_seconds' in timing['restore_phases']
    assert 'analyze_seconds' not in timing['restore_phases']
