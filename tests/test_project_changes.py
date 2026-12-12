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
        cur.execute('DROP TABLE IF EXISTS public.capture_probe, public.capture_audit, public.capture_child, public.capture_parent CASCADE')
        cur.execute('DROP FUNCTION IF EXISTS public.capture_audit_write()')
        cur.execute('DROP FUNCTION IF EXISTS public.capture_reinsert()')
        cur.execute('DROP SCHEMA IF EXISTS project_r2_internal CASCADE')
        cur.execute('CREATE TABLE public.capture_probe(id integer PRIMARY KEY, amount numeric, note text)')
    install(conn)
    conn.commit()
    yield conn
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute('DROP TABLE IF EXISTS public.capture_probe, public.capture_audit, public.capture_child, public.capture_parent CASCADE')
        cur.execute('DROP FUNCTION IF EXISTS public.capture_audit_write()')
        cur.execute('DROP FUNCTION IF EXISTS public.capture_reinsert()')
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


def test_native_r2_roundtrip_replays_exact_rows_and_rejects_wrong_base(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_replay import replay
    from test_project_journal import MemoryS3
    from uuid import uuid4
    with db.cursor() as cur:
        cur.execute("INSERT INTO capture_probe VALUES(1,0.123456789012345678901234567890,'é中')")
        cur.execute("UPDATE capture_probe SET note='changed' WHERE id=1")
        cur.execute("INSERT INTO capture_probe VALUES(2,4,'delete me')")
        cur.execute('DELETE FROM capture_probe WHERE id=2')
        cur.execute('SELECT row_to_json(t)::text FROM capture_probe t ORDER BY id')
        expected = cur.fetchall()
    changes = pending(db)
    journal = Journal(R2Store(MemoryS3(), 'private-test', 'project/v1/transactions'))
    initial = journal.initialize('a'*64)
    published, _ = journal.append(*initial, str(uuid4()), {'changes': changes})
    restored = journal.transaction(published)['payload']['changes']
    db.rollback()  # Simulates restoring the unchanged empty checkpoint.
    assert pending(db) == []
    replay(db, restored)
    with db.cursor() as cur:
        cur.execute('SELECT row_to_json(t)::text FROM capture_probe t ORDER BY id')
        assert cur.fetchall() == expected
    with pytest.raises((ValueError, psycopg2.Error)):
        replay(db, restored)  # A chain cannot be blindly applied twice.
    db.rollback()
    assert pending(db) == []


def test_native_replay_business_side_effects_are_applied_once(db):
    from common.project_replay import replay
    with db.cursor() as cur:
        cur.execute('CREATE TABLE capture_audit(id integer PRIMARY KEY, message text)')
        cur.execute("CREATE FUNCTION capture_audit_write() RETURNS trigger LANGUAGE plpgsql AS $$ "
                    "BEGIN INSERT INTO capture_audit VALUES(NEW.id,'created'); RETURN NEW; END $$")
        cur.execute('CREATE TRIGGER business_audit AFTER INSERT ON capture_probe '
                    'FOR EACH ROW EXECUTE FUNCTION capture_audit_write()')
    install(db)
    db.commit()
    with db.cursor() as cur:
        cur.execute("INSERT INTO capture_probe VALUES(1,3,'first')")
    changes = pending(db)
    assert {c['table'] for c in changes} == {'capture_audit','capture_probe'}
    db.rollback()
    replay(db, changes)
    assert pending(db) == []  # Restored rows must not be captured again.
    with db.cursor() as cur:
        cur.execute('SELECT * FROM capture_audit')
        assert cur.fetchall() == [(1,'created')]
        cur.execute("SELECT current_setting('session_replication_role')")
        assert cur.fetchone()[0] == 'origin'


def test_native_replay_validates_foreign_keys_and_rolls_back_failure(db):
    from common.project_replay import replay
    with db.cursor() as cur:
        cur.execute('CREATE TABLE capture_parent(a integer,b integer,PRIMARY KEY(a,b))')
        cur.execute('CREATE TABLE capture_child(id integer PRIMARY KEY,a integer,b integer, '
                    'FOREIGN KEY(a,b) REFERENCES capture_parent(a,b) MATCH FULL)')
    install(db)
    db.commit()
    changes = [dict(schema='public',table='capture_child',operation='INSERT',old=None,
                    new='{"id":1,"a":2,"b":3}'),
               dict(schema='public',table='capture_parent',operation='INSERT',old=None,
                    new='{"a":2,"b":3}')]
    # Child precedes parent, as can happen with captured trigger effects.
    replay(db, changes)
    db.rollback()
    with pytest.raises(psycopg2.Error):
        replay(db, changes[:1])
    with db.cursor() as cur:
        cur.execute('SELECT count(*) FROM capture_child')
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT current_setting('session_replication_role')")
        assert cur.fetchone()[0] == 'origin'
    with pytest.raises(psycopg2.Error):
        replay(db, [dict(schema='public',table='capture_child',operation='INSERT',old=None,
                         new='{"id":1,"a":2,"b":null}')])


def test_native_identity_generated_columns_and_sequence_restore(db):
    from common.project_replay import replay
    from common.project_sequences import snapshot,restore
    with db.cursor() as cur:
        cur.execute('CREATE TABLE capture_parent(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, '
                    'v integer, doubled integer GENERATED ALWAYS AS (v*2) STORED)')
    install(db)
    db.commit()
    with db.cursor() as cur:
        cur.execute('INSERT INTO capture_parent(v) VALUES(3) RETURNING id')
        ident = cur.fetchone()[0]
        cur.execute('UPDATE capture_parent SET v=4 WHERE id=%s', (ident,))
    changes = pending(db)
    states = snapshot(db)
    db.rollback()
    replay(db, changes)
    with db.cursor() as cur:
        cur.execute("SELECT setval('capture_parent_id_seq',100,true)")
    restore(db, states)
    with db.cursor() as cur:
        cur.execute('SELECT * FROM capture_parent')
        assert cur.fetchall() == [(ident,4,8)]
        cur.execute('INSERT INTO capture_parent(v) VALUES(5) RETURNING id')
        assert cur.fetchone()[0] == ident+1


@pytest.mark.parametrize('operation', ['INSERT', 'UPDATE'])
def test_native_replay_checks_generated_row_in_dml_and_rolls_back(db, operation):
    from psycopg2.extensions import cursor
    from common.project_replay import replay

    with db.cursor() as cur:
        cur.execute('CREATE TABLE capture_parent(id integer PRIMARY KEY, v integer, '
                    'doubled integer GENERATED ALWAYS AS (v*2) STORED)')
        cur.execute('INSERT INTO capture_parent(id,v) VALUES(1,3)')
    db.commit()
    statements = []

    class ObservedCursor(cursor):
        def execute(self, query, vars=None):
            statements.append(query.as_string(self.connection) if hasattr(query, 'as_string') else query)
            return super().execute(query, vars)

    db.cursor_factory = ObservedCursor
    change = dict(schema='public', table='capture_parent', operation=operation,
                  old=None if operation == 'INSERT' else '{"id":1,"v":3,"doubled":6}',
                  new='{"id":%d,"v":4,"doubled":999}' % (2 if operation == 'INSERT' else 1))
    with pytest.raises(ValueError, match='generated row differs'):
        replay(db, [change])
    # The generated value is checked in the modifying statement, with no
    # separate round trip carrying the actual stored row back to PostgreSQL.
    assert any('RETURNING row_to_json(' in query and '::jsonb=%s::jsonb' in query
               for query in statements)
    assert not any(query.startswith('SELECT %s::jsonb=%s::jsonb') for query in statements)
    with db.cursor() as cur:
        cur.execute('SELECT * FROM capture_parent')
        assert cur.fetchall() == [(1, 3, 6)]


def test_native_commit_and_context_exit_are_acknowledged_in_r2(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_commit import RecoveryTestConnection
    from test_project_journal import MemoryS3
    journal = Journal(R2Store(MemoryS3(), 'private-test', 'project/v1/transactions'))
    state, etag = journal.initialize('a'*64)
    conn = psycopg2.connect(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'], connection_factory=RecoveryTestConnection)
    try:
        conn.attach(journal,state,etag)
        with conn:
            with conn.cursor() as cur:
                assert cur.connection is conn
                cur.execute("INSERT INTO capture_probe VALUES(1,3,'durable')")
        assert journal.read()[0]['sequence'] == 1
        payload = journal.transaction(journal.read()[0])['payload']
        assert len(payload['changes']) == 1
        with conn.cursor() as cur:
            cur.execute("UPDATE capture_probe SET note='rolled back'")
        conn.rollback()
        assert journal.read()[0]['sequence'] == 1
        conn.commit()  # Empty/read-only transaction publishes nothing.
        assert journal.read()[0]['sequence'] == 1
        with pytest.raises(ValueError, match='Autocommit'):
            conn.autocommit = True
    finally:
        conn.close()


def test_native_failed_r2_commit_poisoning_cannot_be_caught_as_normal_error(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_commit import RecoveryTestConnection,DurabilityFailure
    from test_project_journal import MemoryS3
    journal = Journal(R2Store(MemoryS3(), 'private-test', 'project/v1/transactions'))
    state, etag = journal.initialize('a'*64)
    conn = psycopg2.connect(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'], connection_factory=RecoveryTestConnection)
    try:
        conn.attach(journal,state,etag)
        journal.objects.client.fail_head = True
        with conn.cursor() as cur:
            cur.execute("INSERT INTO capture_probe VALUES(1,3,'not acknowledged')")
        with pytest.raises(DurabilityFailure):
            conn.commit()
        assert journal.read() == (state,etag)
        for action in (conn.commit,conn.rollback,conn.cursor):
            with pytest.raises(DurabilityFailure):
                action()
        assert not issubclass(DurabilityFailure,Exception)
    finally:
        conn.close()


def test_native_sql_commit_and_retained_cursor_cannot_bypass_durability(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_commit import RecoveryTestConnection,DurabilityFailure
    from test_project_journal import MemoryS3
    journal = Journal(R2Store(MemoryS3(), 'private-test', 'project/v1/transactions'))
    initial = journal.initialize('a'*64)
    conn = psycopg2.connect(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'], connection_factory=RecoveryTestConnection)
    try:
        conn.attach(journal,*initial)
        cur = conn.cursor()
        for statement in ('COMMIT','CREATE TABLE bypass(id integer)',
                          'DELETE FROM project_r2_internal.changes'):
            with pytest.raises(ValueError): cur.execute(statement)
        cur.execute("INSERT INTO capture_probe VALUES(1,3,'pending')")
        journal.objects.client.fail_head = True
        with pytest.raises(DurabilityFailure): conn.commit()
        with pytest.raises(DurabilityFailure): cur.execute('SELECT 1')
        with pytest.raises(DurabilityFailure): cur.fetchone()
    finally:
        conn.close()


def test_native_recovery_restarts_and_resumes_verified_chain(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_recovery import recover
    from common.project_sequences import snapshot
    from test_project_journal import MemoryS3
    from uuid import uuid4
    journal = Journal(R2Store(MemoryS3(), 'private-test', 'project/v1/transactions'))
    first = journal.initialize('a'*64)
    with db.cursor() as cur:
        cur.execute("INSERT INTO capture_probe VALUES(1,3,'first')")
    second = journal.append(*first,str(uuid4()),dict(changes=pending(db),sequences=snapshot(db)))
    db.rollback()
    assert recover(db,journal,'a'*64) == second
    assert recover(db,journal,'a'*64) == second  # Restart does not apply twice.
    second = journal.fence(*second,str(uuid4()))
    assert recover(db,journal,'a'*64) == second  # Ownership changes do not replay rows.
    with db.cursor() as cur:
        cur.execute("UPDATE capture_probe SET note='second'")
    third = journal.append(*second,str(uuid4()),dict(changes=pending(db),sequences=snapshot(db)))
    db.rollback()
    assert recover(db,journal,'a'*64) == third
    with db.cursor() as cur:
        cur.execute('SELECT note FROM capture_probe')
        assert cur.fetchall() == [('second',)]


def test_native_expired_writer_cannot_commit_after_new_head_fence(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_lease import Lease
    from common.project_commit import RecoveryTestConnection,DurabilityFailure
    from test_project_journal import MemoryS3
    objects = R2Store(MemoryS3(), 'private-test', 'project/v1/transactions')
    journal = Journal(objects)
    initial = journal.initialize('a'*64)
    now = [1000]
    old_lease = Lease(objects,ttl=60,clock=lambda:now[0]).acquire()
    owned = journal.fence(*initial,old_lease.owner)
    conn = psycopg2.connect(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],connection_factory=RecoveryTestConnection)
    try:
        conn.attach(journal,*owned,lease=old_lease)
        with conn.cursor() as cur:
            cur.execute("INSERT INTO capture_probe VALUES(1,3,'stale writer')")
        now[0]+=61
        new_lease = Lease(objects,ttl=60,clock=lambda:now[0]).acquire()
        newer = journal.fence(*owned,new_lease.owner)
        with pytest.raises(DurabilityFailure): conn.commit()
        assert journal.read() == newer
        with pytest.raises(DurabilityFailure): conn.cursor()
    finally:
        conn.close()


def test_native_application_role_can_capture_but_cannot_change_schema(db):
    import secrets
    from psycopg2.extensions import make_dsn
    from common.project_access import configure,ROLE
    password = secrets.token_urlsafe(32)
    configure(db,password)
    db.commit()
    dsn = make_dsn(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],user=ROLE,password=password)
    app = psycopg2.connect(dsn)
    try:
        with app.cursor() as cur:
            cur.execute("INSERT INTO capture_probe VALUES(1,3,'restricted writer')")
            cur.execute('SELECT count(*) FROM project_r2_internal.changes')
            assert cur.fetchone()[0] == 1
        app.rollback()
        for query in ('CREATE TABLE public.bypass(id integer)',
                      'ALTER TABLE capture_probe DISABLE TRIGGER ALL',
                      'SET session_replication_role=replica'):
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                with app.cursor() as cur:
                    cur.execute(query)
            app.rollback()
    finally:
        app.close()


def test_native_capture_preserves_delete_trigger_reinsert_order(db):
    from common.project_replay import replay
    with db.cursor() as cur:
        cur.execute("CREATE FUNCTION capture_reinsert() RETURNS trigger LANGUAGE plpgsql AS $$ "
                    "BEGIN INSERT INTO capture_probe VALUES(OLD.id,OLD.amount,'replaced'); RETURN OLD; END $$")
        cur.execute('CREATE TRIGGER business_reinsert AFTER DELETE ON capture_probe '
                    'FOR EACH ROW EXECUTE FUNCTION capture_reinsert()')
    install(db)
    with db.cursor() as cur:
        cur.execute("INSERT INTO capture_probe VALUES(1,3,'original')")
        cur.execute('DELETE FROM project_r2_internal.changes')
    db.commit()
    with db.cursor() as cur:
        cur.execute('DELETE FROM capture_probe WHERE id=1')
    changes = pending(db)
    assert [c['operation'] for c in changes] == ['DELETE','INSERT']
    db.rollback()
    replay(db,changes)
    with db.cursor() as cur:
        cur.execute('SELECT note FROM capture_probe')
        assert cur.fetchall() == [('replaced',)]


def test_native_multiple_connections_share_latest_confirmed_head(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_lease import Lease
    from common.project_commit import RecoveryTestConnection
    from test_project_journal import MemoryS3
    objects = R2Store(MemoryS3(),'private-test','project/v1/transactions')
    journal = Journal(objects)
    initial = journal.initialize('a'*64)
    lease = Lease(objects).acquire()
    owned = journal.fence(*initial,lease.owner)
    connections = [psycopg2.connect(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],
                                   connection_factory=RecoveryTestConnection) for _ in range(2)]
    try:
        for conn in connections: conn.attach(journal,*owned,lease=lease)
        for ident,conn in enumerate(connections,1):
            with conn.cursor() as cur:
                cur.execute('INSERT INTO capture_probe VALUES(%s,3,%s)',(ident,'writer'+str(ident)))
            conn.commit()
        tip = journal.read()[0]
        assert tip['sequence'] == 2
        assert journal.transaction(tip)['payload']['changes'][0]['new'].endswith('"note":"writer2"}')
        connections[0].commit()  # Stale but idle connection refreshes, no duplicate publication.
        assert journal.read()[0]['sequence'] == 2
    finally:
        for conn in connections: conn.close()


def test_native_storage_failure_invalidates_other_open_connections(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_commit import RecoveryTestConnection,DurabilityFailure
    from test_project_journal import MemoryS3
    objects = R2Store(MemoryS3(),'private-test','project/v1/transactions')
    journal = Journal(objects)
    initial = journal.initialize('a'*64)
    connections = [psycopg2.connect(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],
                                   connection_factory=RecoveryTestConnection) for _ in range(2)]
    try:
        for conn in connections: conn.attach(journal,*initial)
        retained = connections[1].cursor()
        with connections[0].cursor() as cur:
            cur.execute("INSERT INTO capture_probe VALUES(1,3,'unconfirmed')")
        objects.client.fail_head = True
        with pytest.raises(DurabilityFailure): connections[0].commit()
        with pytest.raises(DurabilityFailure): retained.execute('SELECT 1')
        with pytest.raises(DurabilityFailure): connections[1].commit()
    finally:
        for conn in connections: conn.close()


def test_native_connection_context_can_be_used_again_after_commit(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_commit import RecoveryTestConnection
    from test_project_journal import MemoryS3
    journal = Journal(R2Store(MemoryS3(),'private-test','project/v1/transactions'))
    initial = journal.initialize('a'*64)
    conn = psycopg2.connect(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],connection_factory=RecoveryTestConnection)
    try:
        conn.attach(journal,*initial)
        for ident in (1,2):
            with conn:
                with conn.cursor() as cur:
                    cur.execute('INSERT INTO capture_probe VALUES(%s,3,%s)',(ident,'context'))
        assert journal.read()[0]['sequence'] == 2
        with conn:
            with pytest.raises(psycopg2.ProgrammingError,match='recursively'):
                with conn: pass
        assert journal.read()[0]['sequence'] == 2
    finally:
        conn.close()


def test_native_prepared_runtime_factory_preserves_default_dict_cursor(db,monkeypatch):
    from psycopg2.extras import RealDictCursor
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_lease import Lease
    from common.project_runtime import Runtime
    from common.project_db import runtime_session,connect
    from test_project_journal import MemoryS3
    objects = R2Store(MemoryS3(),'private-test','project/v1/transactions')
    journal = Journal(objects)
    first = journal.initialize('a'*64)
    lease = Lease(objects).acquire()
    journal.fence(*first,lease.owner)
    import secrets
    from psycopg2.extensions import make_dsn
    from common.project_access import configure,ROLE
    password = secrets.token_urlsafe(32)
    configure(db,password)
    db.commit()
    runtime = Runtime(make_dsn(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],user=ROLE,password=password),journal,lease)
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    try:
        with runtime_session(runtime):
            with connect('postgresql://unused-source.invalid/db',cursor_factory=RealDictCursor) as conn:
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO capture_probe VALUES(1,3,'runtime') RETURNING id")
                    assert cur.fetchone()['id'] == 1
            with connect() as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT count(*) FROM capture_probe')
                    assert cur.fetchone()[0] == 1
        assert journal.read()[0]['sequence'] == 1
    finally:
        runtime.close()
        lease.release()


def test_native_large_row_values_recover_from_shared_objects(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_commit import RecoveryTestConnection
    from common.project_recovery import recover
    from test_project_journal import MemoryS3
    client = MemoryS3()
    journal = Journal(R2Store(client,'private-test','project/v1/transactions'))
    initial = journal.initialize('a'*64)
    conn = psycopg2.connect(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],connection_factory=RecoveryTestConnection)
    value = 'large copied value é中 '*10000
    try:
        conn.attach(journal,*initial)
        with conn:
            with conn.cursor() as cur:
                cur.execute('INSERT INTO capture_probe VALUES(1,3,%s)',(value,))
        assert journal.transaction(journal.read()[0],hydrate=False)['payload']['encoding'] == 'project-row-parts-v1'
    finally:
        conn.close()
    with db.cursor() as cur:
        cur.execute('SET LOCAL session_replication_role=replica')
        cur.execute('DELETE FROM capture_probe')
        cur.execute('SET LOCAL session_replication_role=origin')
        cur.execute('DELETE FROM project_r2_internal.changes')
    db.commit()
    recover(db,journal,'a'*64)
    with db.cursor() as cur:
        cur.execute('SELECT note FROM capture_probe')
        assert cur.fetchone()[0] == value


def test_native_long_recovery_chain_does_not_exhaust_fk_lock_memory(db):
    from common.backtest_storage import R2Store
    from common.project_journal import Journal
    from common.project_recovery import recover
    from common.project_sequences import snapshot
    from test_project_journal import MemoryS3
    from uuid import uuid4
    from psycopg2 import sql
    with db.cursor() as cur:
        cur.execute('CREATE TABLE capture_parent(id integer PRIMARY KEY)')
        cur.execute('CREATE TABLE capture_child(id integer PRIMARY KEY,parent_id integer)')
        for number in range(32):
            cur.execute(sql.SQL('ALTER TABLE capture_child ADD CONSTRAINT {} FOREIGN KEY(parent_id) REFERENCES capture_parent(id)').format(sql.Identifier('lock_fk_'+str(number))))
    db.commit()
    journal=Journal(R2Store(MemoryS3(),'private-test','project/v1/transactions'))
    head=journal.initialize('a'*64)
    sequences=snapshot(db)
    db.rollback()
    for number in range(180):
        # Use the actual capture_probe definition rather than guessing columns.
        with db.cursor() as cur:
            cur.execute('INSERT INTO capture_probe VALUES(%s,3,%s)',(number+1,'recorded'))
        changes=pending(db)
        db.rollback()
        head=journal.append(*head,str(uuid4()),dict(changes=changes,sequences=sequences))
    assert recover(db,journal,'a'*64)==head
    assert recover(db,journal,'a'*64)==head
    with db.cursor() as cur:
        cur.execute('SELECT count(*) FROM capture_probe')
        assert cur.fetchone()[0]==180


def test_native_primary_key_lookup_still_requires_exact_complete_old_row(db):
    from common.project_replay import replay
    with db.cursor() as cur:
        cur.execute("INSERT INTO capture_probe VALUES(1,3,'original')")
    db.commit()
    change=dict(schema='public',table='capture_probe',operation='UPDATE',
                old='{"id":1,"amount":4,"note":"original"}',
                new='{"id":1,"amount":5,"note":"new"}')
    with pytest.raises(ValueError,match='match exactly once'):replay(db,[change])
    with db.cursor() as cur:
        cur.execute('SELECT amount,note FROM capture_probe WHERE id=1')
        assert cur.fetchone()==(3,'original')
