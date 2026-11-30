"""Transactional row capture for isolated project migration tests only.

No production connection or R2 backend is enabled by this module. DDL and
sequence-state capture still require separate integration before cutover.
"""
from psycopg2 import sql
from psycopg2.extensions import parse_dsn


DDL = r'''
CREATE SCHEMA IF NOT EXISTS project_r2_internal;
CREATE TABLE IF NOT EXISTS project_r2_internal.changes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    schema_name text NOT NULL,
    table_name text NOT NULL,
    operation text NOT NULL CHECK(operation IN ('INSERT','UPDATE','DELETE')),
    old_row text,
    new_row text
);
CREATE TABLE IF NOT EXISTS project_r2_internal.runtime_state (
    id boolean PRIMARY KEY CHECK(id), poisoned boolean NOT NULL
);
INSERT INTO project_r2_internal.runtime_state VALUES(true,false) ON CONFLICT(id) DO NOTHING;
CREATE OR REPLACE FUNCTION project_r2_internal.capture_row() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,project_r2_internal AS $$
BEGIN
    INSERT INTO project_r2_internal.changes(schema_name,table_name,operation,old_row,new_row)
    VALUES(TG_TABLE_SCHEMA,TG_TABLE_NAME,TG_OP,
           CASE WHEN TG_OP IN ('UPDATE','DELETE') THEN row_to_json(OLD)::text END,
           CASE WHEN TG_OP IN ('INSERT','UPDATE') THEN row_to_json(NEW)::text END);
    RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION project_r2_internal.reject_truncate() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Project R2 capture does not support TRUNCATE';
END $$;
'''


def install(conn):
    """Install transactional capture on existing ordinary public tables.

    Reject production endpoints before issuing any SQL. Reinstallation must not
    clear an existing journal. Partitioned/foreign tables are not supported.
    """
    params = parse_dsn(conn.dsn)
    if (params.get('host') not in ('localhost', '127.0.0.1', '::1')
            or params.get('dbname') != 'project_r2_verify'
            or params.get('hostaddr') not in (None, '127.0.0.1', '::1')):
        raise ValueError('Capture requires isolated localhost/project_r2_verify')
    with conn.cursor() as cur:
        cur.execute("SELECT c.relname,c.relkind FROM pg_class c JOIN pg_namespace n "
                    "ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p','f')")
        tables = cur.fetchall()
        if any(kind != 'r' for _, kind in tables):
            raise ValueError('Partitioned and foreign project tables are unsupported')
        cur.execute(DDL)
        for table, _ in tables:
            target = sql.Identifier('public', table)
            cur.execute(sql.SQL('DROP TRIGGER IF EXISTS project_r2_capture ON {}').format(target))
            cur.execute(sql.SQL('DROP TRIGGER IF EXISTS {} ON {}').format(sql.Identifier('!project_r2_capture'),target))
            cur.execute('SELECT tgname FROM pg_trigger WHERE tgrelid=%s::regclass '
                        'AND (tgtype & 1)=1 AND (tgtype & 2)=0', (target.as_string(conn),))
            if any(name < '!project_r2_capture' for (name,) in cur.fetchall()):
                raise ValueError('A row trigger sorts before project capture')
            cur.execute(sql.SQL('CREATE TRIGGER {} AFTER INSERT OR UPDATE OR DELETE '
                                'ON {} FOR EACH ROW EXECUTE FUNCTION project_r2_internal.capture_row()').format(
                                    sql.Identifier('!project_r2_capture'),target))
            cur.execute(sql.SQL('DROP TRIGGER IF EXISTS project_r2_no_truncate ON {}').format(target))
            cur.execute(sql.SQL('CREATE TRIGGER project_r2_no_truncate BEFORE TRUNCATE '
                                'ON {} FOR EACH STATEMENT EXECUTE FUNCTION project_r2_internal.reject_truncate()').format(target))


def pending(conn):
    """Return exact PostgreSQL JSON text, without Python float conversion."""
    with conn.cursor() as cur:
        cur.execute('SELECT id,schema_name,table_name,operation,old_row,new_row '
                    'FROM project_r2_internal.changes ORDER BY id')
        return [dict(zip(('id','schema','table','operation','old','new'), row))
                for row in cur.fetchall()]
