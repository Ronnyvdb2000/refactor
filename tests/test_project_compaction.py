import pytest

from common import project_checkpoint as checkpoint
from common.backtest_storage import R2Store,MARKER
from common.project_journal import Journal
from common.project_runtime import prepared
from common.project_db import connect
from common.project_compaction import compact,_registry_read
from test_project_runtime import FilesS3,clear_runner
from test_project_checkpoint import native


def test_native_compaction_verifies_new_root_and_fresh_restart(native,monkeypatch):
    source_dsn,local_dsn = native
    client = FilesS3()
    objects = R2Store(client,'private-test','project/v1/manifests')
    monkeypatch.setattr(checkpoint,'object_store',lambda:objects)
    report = checkpoint.export_and_verify(source_dsn,local_dsn)
    journal = Journal(R2Store(client,'private-test','project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'],report['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects) as runtime:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute('UPDATE parent SET precise=7 WHERE id=1')
        runtime.close()
        result = compact(local_dsn,journal,runtime.lease,report['manifest'],objects)
        assert result['objects_deleted'] == 0 and result['retained_checkpoints'] == 2
        assert result['head']['sequence'] == 0
        assert result['head']['checkpoint'] != report['manifest'][MARKER]['sha256']
    _,registry,_ = _registry_read(journal)
    assert registry['complete'] is False  # No cleanup before provenance-pin audit.
    assert len(registry['pinned_heads']) == 1
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,result['checkpoint_reference'],objects):
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT precise FROM parent WHERE id=1')
                assert cur.fetchone()[0] == 7
    assert journal.read()[0]['sequence'] == 0
    with checkpoint.snapshot_connection(source_dsn) as source:
        assert checkpoint.fingerprint(source,'parent') == report['tables']['parent']


def test_native_failed_compaction_keeps_previous_confirmed_head(native,monkeypatch):
    source_dsn,local_dsn = native
    client = FilesS3()
    objects = R2Store(client,'private-test','project/v1/manifests')
    monkeypatch.setattr(checkpoint,'object_store',lambda:objects)
    report = checkpoint.export_and_verify(source_dsn,local_dsn)
    journal = Journal(R2Store(client,'private-test','project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'],report['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects) as runtime:
        expected = journal.read()
        def fail(*args,**kwargs):raise ValueError('Verification failed')
        monkeypatch.setattr(checkpoint,'export_and_verify',fail)
        runtime.close()
        with pytest.raises(ValueError,match='Verification failed'):
            compact(local_dsn,journal,runtime.lease,report['manifest'],objects)
        assert journal.read() == expected
