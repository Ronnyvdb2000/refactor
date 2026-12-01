"""Restrict the application role on the isolated runner PostgreSQL instance."""
from psycopg2 import sql
from common.project_sequences import _guard

ROLE = 'project_r2_app'


def configure(conn, password):
    """Bootstrap as admin; application connections must not own tables.

    BYPASSRLS retains the source postgres connection's row visibility, while
    SUPERUSER/CREATEDB/CREATEROLE and schema ownership remain unavailable.
    """
    _guard(conn)
    if not isinstance(password,str) or len(password)<24:
        raise ValueError('An ephemeral application password of at least 24 characters is required')
    with conn.cursor() as cur:
        cur.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (ROLE,))
        if not cur.fetchone():
            cur.execute(sql.SQL('CREATE ROLE {}').format(sql.Identifier(ROLE)))
        cur.execute(sql.SQL('ALTER ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
                            'NOREPLICATION NOINHERIT BYPASSRLS PASSWORD %s').format(sql.Identifier(ROLE)),
                    (password,))
        cur.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
        cur.execute(sql.SQL('REVOKE ALL ON SCHEMA public FROM {}').format(sql.Identifier(ROLE)))
        cur.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(sql.Identifier(ROLE)))
        cur.execute(sql.SQL('GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO {}').format(sql.Identifier(ROLE)))
        cur.execute(sql.SQL('GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO {}').format(sql.Identifier(ROLE)))
        cur.execute(sql.SQL('GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO {}').format(sql.Identifier(ROLE)))
        cur.execute(sql.SQL('GRANT USAGE ON SCHEMA project_r2_internal TO {}').format(sql.Identifier(ROLE)))
        cur.execute(sql.SQL('GRANT SELECT,DELETE ON project_r2_internal.changes TO {}').format(sql.Identifier(ROLE)))
        cur.execute(sql.SQL('GRANT SELECT,UPDATE ON project_r2_internal.runtime_state TO {}').format(sql.Identifier(ROLE)))
        cur.execute('SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace '
                    'JOIN pg_roles r ON r.oid=c.relowner WHERE n.nspname IN '
                    "('public','project_r2_internal') AND r.rolname=%s", (ROLE,))
        if cur.fetchone():
            raise ValueError('Application role must not own project relations')
