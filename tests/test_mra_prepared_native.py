"""Real durable batch publication and fresh R2 restart, without providers."""
from pathlib import Path
import psycopg2
from common import project_checkpoint as checkpoint
from common.backtest_storage import R2Store,MARKER
from common.project_journal import Journal
from common.project_runtime import prepared
from common.project_db import connect
from test_project_checkpoint import native
from test_project_runtime import FilesS3,clear_runner
from test_mra_prepared import prepared_fixture


def test_native_prepared_mra_batches_restart_and_exact_observed_inputs(native,tmp_path,monkeypatch):
    from maintenance import mra_prepared as mra
    from research import filter_ab as ab
    source_dsn,local_dsn=native
    schema=Path('maintenance/sql/filter_ab.sql').read_text().replace(',anon,authenticated','')
    with psycopg2.connect(source_dsn) as source:
        with source.cursor() as cur:cur.execute(schema)
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    report=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'],report['manifest'])
    prepared_fixture(tmp_path,monkeypatch)
    _,cycles=mra.read('prepared')
    observation=cycles[0]['observations'][0]
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setenv('SUPABASE_DB_URL','never-contact-source.invalid')
    monkeypatch.setattr(ab,'project_connect',connect)
    def forbidden(*a,**kw):raise AssertionError('Provider/calculation under writer')
    monkeypatch.setattr(ab,'paired_observation',forbidden)
    monkeypatch.setattr(mra.native.yf,'Ticker',forbidden)
    monkeypatch.setattr(mra.native.yf,'download',forbidden)
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects):
        mra.publish('prepared')
        assert journal.read()[0]['sequence']==3  # Cycle + two observations together + result.
        # Retry exactly the same observations; immutable rows remain untouched.
        mra.publish('prepared')
        assert journal.read()[0]['sequence']==3
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,report['manifest'],objects):
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT observation FROM research_filter_ab_observations WHERE ticker=%s',('A',))
                assert cur.fetchone()[0]==observation
                cur.execute('SELECT status FROM research_filter_ab_cycles')
                assert cur.fetchone()[0]=='complete'
