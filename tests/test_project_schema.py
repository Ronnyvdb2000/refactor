from types import SimpleNamespace
import pytest
from common import project_schema as schema
from common.project_db import runtime_session
from test_project_checkpoint import native


def test_unprepared_schema_check_never_attempts_ddl_or_contacts_database(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    cur=SimpleNamespace(execute=lambda *a:pytest.fail('Unprepared database contact'))
    with pytest.raises(RuntimeError,match='prepared R2'):schema.prepared_table(cur,'table',{},())


def test_incompatible_prepared_schema_is_rejected_without_migration(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    queries=[]
    cur=SimpleNamespace(execute=lambda query,*a:queries.append(query),fetchone=lambda:(1,'r'),
                        fetchall=lambda:[('id','integer')])
    with runtime_session(object()),pytest.raises(ValueError,match='Incompatible'):
        schema.prepared_table(cur,'known',dict(id='text'),('id',))
    assert all(query.startswith('SELECT ') for query in queries)


def test_native_prediction_and_research_journals_use_existing_schema_and_survive_restart(native,monkeypatch):
    import psycopg2
    from common import project_checkpoint as checkpoint
    from common.backtest_storage import MARKER,R2Store
    from common.project_db import connect
    from common.project_journal import Journal
    from common.project_runtime import prepared
    from common import xgboost_evaluation as prediction
    from research import journal as baskets
    from test_project_runtime import FilesS3,clear_runner
    source_dsn,local_dsn=native
    with psycopg2.connect(source_dsn) as source,source.cursor() as cur:
        cur.execute(prediction.DDL)
        cur.execute(baskets.DDL)
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    proof=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(proof['manifest'][MARKER]['sha256'],proof['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    result=dict(run_id='isolated-test',manifest=dict(currency='USD',signals=[],policy={}),simulation=dict(positions=[]))
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,proof['manifest'],objects):
        with connect() as connection,connection.cursor() as cur:
            prediction.ensure_journal(cur)
            prediction.journal_record(cur,dict(ticker='TEST',datum='2026-11-30',horizon='10d',score=.5),
                dict(run_key='isolated',source_sha='a'*40,models={'10d':'b'*64}))
            baskets.record(connection,result)
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,proof['manifest'],objects):
        with connect() as connection,connection.cursor() as cur:
            prediction.ensure_journal(cur)
            cur.execute('SELECT ticker,score FROM xgboost_prediction_log')
            assert cur.fetchall()==[('TEST',.5)]
            assert baskets.record(connection,result)['new'] is False
