import pytest
import psycopg2

from common import project_checkpoint as checkpoint
from common.backtest_storage import R2Store,MARKER
from common.project_journal import Journal
from common.project_runtime import prepared
from common.project_db import connect
from common.project_compaction import compact,_registry_read
from maintenance.project_r2_run import checkpoint_reference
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
                cur.execute("SELECT nextval('parent_id_seq')")
                assert cur.fetchone()[0] == 2
        runtime.close()
        result = compact(local_dsn,journal,runtime.lease,report['manifest'],objects)
        assert result['objects_deleted'] == 0 and result['retained_checkpoints'] == 2
        assert result['head']['sequence'] == 0
        assert result['head']['checkpoint'] != report['manifest'][MARKER]['sha256']
        manifest = objects.read(result['checkpoint_reference'])
        assert manifest['sequence_states'] == [dict(schema='public',name='parent_id_seq',last_value=2,is_called=True)]
    _,registry,_ = _registry_read(journal)
    assert registry['complete'] is False  # No cleanup before provenance-pin audit.
    assert len(registry['pinned_heads']) == 1
    clear_runner(local_dsn)
    reference = checkpoint_reference(dict(checkpoint_reference=report['manifest']),journal.read()[0])
    # Simulate the checkpoint changing while a runner was waiting for its lease.
    with prepared(local_dsn,journal,report['manifest'],objects):
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT precise FROM parent WHERE id=1')
                assert cur.fetchone()[0] == 7
                cur.execute("INSERT INTO parent(precise) VALUES(8) RETURNING id")
                assert cur.fetchone()[0] == 3
    assert journal.read()[0]['sequence'] == 1
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,reference,objects):
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT id,precise FROM parent ORDER BY id')
                assert cur.fetchall() == [(1,7),(3,8)]
    with checkpoint.snapshot_connection(source_dsn) as source:
        assert checkpoint.fingerprint(source,'parent') == report['tables']['parent']


@pytest.mark.parametrize('published_volume', [False, True])
def test_native_logical_failure_preserves_failure_and_compacts_committed_rows(native,monkeypatch,published_volume):
    from maintenance import project_r2_run as runner
    source_dsn,local_dsn=native
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    report=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'],report['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    clear_runner(local_dsn)
    def fail_after_commit(*args):
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute('UPDATE parent SET precise=7 WHERE id=1')
        raise ValueError('input coverage refused')
    monkeypatch.setattr(runner,'execute',fail_after_commit)
    with pytest.raises(ValueError,match='input coverage refused'):
        with prepared(local_dsn,journal,report['manifest'],objects) as runtime:
            runner.execute_with_checkpoint(runtime,'maintenance.worker',[],local_dsn,journal,
                report['manifest'],objects,threshold=1000 if published_volume else 1,
                recovery_limits=dict(compact_after_recovery_changes=1) if published_volume else None)
    assert journal.read()[0]['sequence']==0
    assert journal.read()[0]['checkpoint']!=report['manifest'][MARKER]['sha256']
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects):
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT precise FROM parent WHERE id=1')
                assert cur.fetchone()[0]==7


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


def test_native_sequence_corruption_cannot_publish_new_checkpoint(native,monkeypatch):
    source_dsn,local_dsn = native
    client = FilesS3()
    objects = R2Store(client,'private-test','project/v1/manifests')
    report = checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal = Journal(R2Store(client,'private-test','project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'],report['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects) as runtime:
        expected = journal.read()
        original = checkpoint.run_pg
        def corrupt(command,dsn,**kwargs):
            original(command,dsn,**kwargs)
            if command[0] == 'pg_restore':
                conn = psycopg2.connect(dsn)
                try:
                    with conn,conn.cursor() as cur:
                        cur.execute("SELECT setval('parent_id_seq',99,true)")
                finally:
                    conn.close()
        monkeypatch.setattr(checkpoint,'run_pg',corrupt)
        runtime.close()
        with pytest.raises(ValueError,match='sequence state differs'):
            compact(local_dsn,journal,runtime.lease,report['manifest'],objects)
        assert journal.read() == expected
        assert _registry_read(journal)[1]['retained_checkpoints'] == []


def test_native_failed_head_publication_keeps_recovery_roots_and_blocks_retention(native,monkeypatch):
    source_dsn,local_dsn = native
    client = FilesS3()
    objects = R2Store(client,'private-test','project/v1/manifests')
    report = checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal = Journal(R2Store(client,'private-test','project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'],report['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects) as runtime:
        expected = journal.read()
        client.fail_head = True
        runtime.close()
        with pytest.raises(OSError):
            compact(local_dsn,journal,runtime.lease,report['manifest'],objects)
        assert journal.read() == expected
        registry = _registry_read(journal)[1]
        assert registry['complete'] is False
        assert len(registry['retained_checkpoints']) == 2
        assert registry['pinned_heads'] == [expected[0]]


def test_native_batched_savepoint_failure_and_restart_preserve_only_confirmed_rows(native,monkeypatch):
    from maintenance.sel_par_batches import EnrichmentBatch
    source_dsn,local_dsn=native
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    report=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'],report['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects):
        conn=connect()
        batch=EnrichmentBatch(conn,enabled=True,seconds=1000)
        for ident in range(2,103):
            batch.begin()
            with conn.cursor() as cur:
                cur.execute('INSERT INTO parent(id,precise) VALUES(%s,%s)',(ident,ident))
            if ident == 51:
                with pytest.raises(psycopg2.errors.UniqueViolation):
                    with conn.cursor() as cur:
                        cur.execute('INSERT INTO parent(id) VALUES(1)')
                batch.abort()
            else:
                batch.finish(1)
        batch.flush()
        assert batch.commits == 1 and journal.read()[0]['sequence'] == 1
        # A crash can discard only the current unacknowledged batch.
        batch.begin()
        with conn.cursor() as cur:
            cur.execute('INSERT INTO parent(id) VALUES(103)')
        conn.close()
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects):
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT id FROM parent ORDER BY id')
                assert cur.fetchall() == [(ident,) for ident in range(1,103) if ident != 51]
