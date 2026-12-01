from types import SimpleNamespace
import psycopg2
import pytest
from common.project_source_freeze import freeze,unfreeze
from common import project_checkpoint as checkpoint
from test_project_checkpoint import native,objects


def test_source_freeze_requires_explicit_authorization_before_any_sql():
    with pytest.raises(ValueError,match='authorization'):freeze(object())
    with pytest.raises(ValueError,match='explicit transaction'):
        freeze(SimpleNamespace(autocommit=True),authorized=True)
    with pytest.raises(ValueError,match='prepared R2'):
        freeze(SimpleNamespace(autocommit=False),source_database='project_r2_verify',authorized=True)


def test_freeze_blocks_source_dml_but_verified_r2_copy_remains_writable(native,objects):
    source_dsn,local_dsn=native
    conn=psycopg2.connect(source_dsn)
    try:
        before=checkpoint.fingerprint(conn,'parent');conn.rollback()
        receipt=freeze(conn,source_database='project_r2_source',authorized=True);conn.commit()
        for statement in ['INSERT INTO parent(id) VALUES(99)', 'UPDATE parent SET precise=7 WHERE id=1',
                          'DELETE FROM child WHERE id=1','TRUNCATE empty_table']:
            with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
                with conn.cursor() as cur:cur.execute(statement)
            conn.rollback()
        assert checkpoint.fingerprint(conn,'parent')==before;conn.rollback()
        proof=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
        assert proof['tables']['parent']==before
        target=psycopg2.connect(local_dsn)
        try:
            with target,target.cursor() as cur:cur.execute('UPDATE parent SET precise=7 WHERE id=1')
        finally:target.close()
        wrong=dict(receipt,token='stale-receipt')
        with pytest.raises(ValueError,match='receipt or trigger'):unfreeze(conn,wrong,authorized=True)
        conn.rollback()
        unfreeze(conn,receipt,authorized=True);conn.commit()
        with conn,conn.cursor() as cur:
            cur.execute('UPDATE parent SET precise=8 WHERE id=1')
            cur.execute('SELECT precise FROM parent WHERE id=1');assert cur.fetchone()[0]==8
    finally:conn.close()


def test_uncommitted_freeze_is_fully_reversible(native):
    source_dsn,_=native;conn=psycopg2.connect(source_dsn)
    try:
        freeze(conn,source_database='project_r2_source',authorized=True);conn.rollback()
        with conn,conn.cursor() as cur:cur.execute('UPDATE parent SET precise=9 WHERE id=1')
    finally:conn.close()
