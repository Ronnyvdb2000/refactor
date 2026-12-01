from types import SimpleNamespace
import pytest

from analyses.paper_dispatch import calculate
from common.backtest_storage import R2Store,MARKER
from common import project_checkpoint as checkpoint
from common.project_journal import Journal
from common.project_runtime import prepared
from test_project_runtime import FilesS3,clear_runner
from test_project_checkpoint import native


def test_paper_entry_rejects_unprepared_r2_before_source_connection(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setenv('SUPABASE_DB_URL','postgresql://must-not-contact.invalid/db')
    with pytest.raises(RuntimeError,match='not enabled'):
        calculate(SimpleNamespace(run=lambda conn:pytest.fail('Unprepared engine must not run')))


def test_native_paper_entry_commits_through_prepared_factory(native,monkeypatch):
    source_dsn,local_dsn=native
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    report=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'],report['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setenv('SUPABASE_DB_URL','postgresql://must-not-contact.invalid/db')
    clear_runner(local_dsn)
    seen=[]
    def run(conn,fetch):
        assert callable(fetch)
        seen.append(conn)
        with conn.cursor() as cur:cur.execute('UPDATE parent SET precise=7 WHERE id=1')
        return dict(status='paper_storage_verified')
    with prepared(local_dsn,journal,report['manifest'],objects):
        assert calculate(SimpleNamespace(run=run,provider=lambda *a:(None,None),main=lambda:pytest.fail('Legacy direct connection'))) == dict(status='paper_storage_verified')
        assert seen[0].closed and journal.read()[0]['sequence']==1
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects) as runtime:
        with runtime.connect() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT precise FROM parent WHERE id=1')
                assert cur.fetchone()[0]==7
