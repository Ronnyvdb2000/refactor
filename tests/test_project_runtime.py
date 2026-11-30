"""Native full checkpoint -> explicit runtime -> commit -> fresh restart proof."""
import hashlib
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


def test_native_full_runtime_bootstrap_and_restart(native,monkeypatch):
    source_dsn,local_dsn = native
    client = FilesS3()
    objects = R2Store(client,'private-test','project/v1/manifests')
    monkeypatch.setattr(checkpoint,'object_store',lambda:objects)
    report = checkpoint.export_and_verify(source_dsn,local_dsn)
    journal = Journal(R2Store(client,'private-test','project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects):
        with connect('postgresql://never-contact-source.invalid/db') as conn:
            with conn.cursor() as cur:
                cur.execute('UPDATE parent SET precise=7 WHERE id=1')
    assert journal.read()[0]['sequence'] == 1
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
