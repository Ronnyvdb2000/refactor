"""Real shared selection writes must persist and cannot silently fail on R2."""
from types import SimpleNamespace
import pytest
from common import db_logger as logger
from common.project_commit import DurabilityFailure
from test_project_checkpoint import native


def test_r2_logger_cannot_turn_connection_failure_into_successful_scan(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setattr(logger,'_dsn_invalid',False)
    def unavailable():raise RuntimeError('unavailable')
    monkeypatch.setattr(logger,'_get_connection',unavailable)
    values=dict(ticker='A',datum='2026-12-01',strategie='probe',koers=10,parameters={})
    with pytest.raises(DurabilityFailure):logger.log_selectie(**values)
    with pytest.raises(DurabilityFailure):logger.log_selecties_bulk([values])


def test_native_bulk_savepoints_recover_through_same_factory_without_duplicates(native,monkeypatch):
    import psycopg2
    from common import project_checkpoint as checkpoint
    from common.project_db import connect
    from common.backtest_storage import MARKER,R2Store
    from common.project_journal import Journal
    from common.project_runtime import prepared
    from test_project_runtime import FilesS3,clear_runner
    source_dsn,local_dsn=native
    with psycopg2.connect(source_dsn) as source,source.cursor() as cur:
        cur.execute('CREATE TABLE public.selecties(id bigserial PRIMARY KEY,ticker text,datum text,'
                    'strategie text,beurs text,koers real,parameters jsonb,created_at timestamptz DEFAULT now())')
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    proof=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(proof['manifest'][MARKER]['sha256'],proof['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setattr(logger,'_dsn_invalid',False)
    monkeypatch.setattr(logger,'_get_connection',connect)
    row=dict(ticker='A',datum='2026-12-01',strategie='probe',beurs=None,koers=10,parameters={})
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,proof['manifest'],objects):
        assert logger.log_selecties_bulk([row])==1
        assert logger.log_selecties_bulk([row])==0
        with connect() as connection,connection.cursor() as cur:
            cur.execute('SAVEPOINT row_to_discard')
            cur.execute("INSERT INTO selecties(ticker) VALUES('rolled_back')")
            cur.execute('ROLLBACK TO row_to_discard')
            cur.execute('RELEASE row_to_discard')
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,proof['manifest'],objects):
        with connect() as connection,connection.cursor() as cur:
            cur.execute('SELECT ticker,koers FROM selecties')
            assert cur.fetchall()==[('A',10)]
        assert logger.log_selecties_bulk([row])==0
        assert logger.log_selectie(**row)


def test_commit_failure_evidence_excludes_exception_text_and_row_values():
    from common.project_commit import failure_details
    error=ValueError('password=private-secret; SELECT * FROM sensitive')
    details=failure_details(error,'journal_publish',[dict(old='private-old',new='private-new')])
    assert details==dict(phase='journal_publish',error_type='ValueError',change_count=1,captured_characters=22)
    assert 'private' not in str(details)
    assert failure_details(ValueError('Backtest object exceeds raw size limit'),'journal_publish')['reason']=='object_raw_size_limit'
