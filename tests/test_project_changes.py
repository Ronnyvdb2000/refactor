import os
from types import SimpleNamespace

import psycopg2
import pytest

from common.project_changes import install, pending


def test_capture_rejects_source_before_sql():
    def fail():
        pytest.fail('production SQL was attempted')
    with pytest.raises(ValueError, match='isolated'):
        install(SimpleNamespace(dsn='host=production dbname=postgres', cursor=fail))


@pytest.fixture
def db():
    dsn = os.getenv('LOCAL_PROJECT_VERIFY_DB_URL')
    if not dsn:
        pytest.skip('isolated native PostgreSQL required')
    conn = psycopg2.connect(dsn)
    with conn.cursor() as cur:
        cur.execute('DROP TABLE IF EXISTS public.capture_probe')
        cur.execute('DROP SCHEMA IF EXISTS project_r2_internal CASCADE')
        cur.execute('CREATE TABLE public.capture_probe(id integer PRIMARY KEY, amount numeric, note text)')
    install(conn)
    conn.commit()
    yield conn
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute('DROP TABLE public.capture_probe')
        cur.execute('DROP SCHEMA project_r2_internal CASCADE')
    conn.commit()
    conn.close()


def test_native_capture_is_transactional_and_preserves_numeric_text(db):
    with db.cursor() as cur:
        cur.execute("INSERT INTO capture_probe VALUES(1,0.123456789012345678901234567890,'é中')")
    changes = pending(db)
    assert len(changes) == 1 and changes[0]['old'] is None
    assert '0.123456789012345678901234567890' in changes[0]['new']
    assert 'é中' in changes[0]['new']
    db.rollback()
    assert pending(db) == []
    with db.cursor() as cur:
        cur.execute("INSERT INTO capture_probe VALUES(1,3,'first')")
    db.commit()
    with db.cursor() as cur:
        cur.execute("UPDATE capture_probe SET amount=4 WHERE id=1")
        cur.execute('DELETE FROM capture_probe WHERE id=1')
    changes = pending(db)
    assert [r['operation'] for r in changes] == ['INSERT','UPDATE','DELETE']
    assert changes[1]['old'] == changes[0]['new']
    assert changes[2]['old'] == changes[1]['new']
    assert changes[2]['new'] is None
    db.rollback()
    assert len(pending(db)) == 1


def test_native_capture_rejects_untracked_truncate(db):
    with pytest.raises(psycopg2.Error, match='TRUNCATE'):
        with db.cursor() as cur:
            cur.execute('TRUNCATE capture_probe')
    db.rollback()
    assert pending(db) == []


def test_native_reinstall_keeps_pending_history(db):
    with db.cursor() as cur:
        cur.execute("INSERT INTO capture_probe VALUES(1,3,'first')")
    db.commit()
    before = pending(db)
    install(db)
    assert pending(db) == before
