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


def test_v4_registration_survives_r2_recovery_and_preserves_old_trials(native,monkeypatch):
    import psycopg2
    from analyses.paper_versions import register,ACTIVE_TRIAL,engine
    from psycopg2.extras import Json
    source_dsn,local_dsn=native
    frozen_v3={**engine(3).PROTOCOL,'implementation_hash':'a'*64}
    with psycopg2.connect(source_dsn) as source,source.cursor() as cur:
        cur.execute('CREATE TABLE public.paper_trials(id text PRIMARY KEY, '
                    'started_at timestamptz NOT NULL DEFAULT clock_timestamp(),protocol jsonb NOT NULL)')
        cur.execute("INSERT INTO public.paper_trials(id,protocol) VALUES ('old','{\"frozen\":true}')")
        cur.execute("INSERT INTO public.paper_trials(id,protocol,started_at) VALUES (%s,%s,'2026-12-01T00:00:00Z')",
                    ('paper_10d_usd_v3',Json(frozen_v3)))
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    snapshot=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(snapshot['manifest'][MARKER]['sha256'],snapshot['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects) as runtime:
        with runtime.connect() as conn:
            assert register(conn)['registered_now'] is True
            assert register(conn)['registered_now'] is False
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects) as runtime:
        with runtime.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT protocol FROM public.paper_trials WHERE id=%s',(ACTIVE_TRIAL,))
            protocol=cur.fetchone()[0]
            assert protocol['version']==4 and protocol['top_n']==10
            cur.execute("SELECT protocol FROM public.paper_trials WHERE id='old'")
            assert cur.fetchone()[0]=={'frozen':True}
            cur.execute("SELECT protocol,started_at FROM public.paper_trials WHERE id='paper_10d_usd_v3'")
            frozen,started=cur.fetchone()
            assert frozen==frozen_v3 and started.isoformat().startswith('2026-12-01')
