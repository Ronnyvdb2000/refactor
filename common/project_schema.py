"""Verify already migrated application tables inside a prepared R2 runtime."""
import os
from common.project_db import current_runtime


def prepared_table(cur, table, columns, primary):
    """Return False for the existing Supabase setup path; never perform DDL on R2."""
    if os.getenv('PROJECT_DB_BACKEND')!='r2':return False
    if current_runtime() is None:raise RuntimeError('Schema verification requires a prepared R2 runtime')
    cur.execute("SELECT c.oid,c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='public' AND c.relname=%s",(table,))
    relation=cur.fetchone()
    if relation is None or relation[1]!='r':
        raise ValueError('Migrate '+table+' before R2 activation')
    cur.execute('SELECT attname,format_type(atttypid,atttypmod) FROM pg_attribute '
                'WHERE attrelid=%s AND attnum>0 AND NOT attisdropped',(relation[0],))
    actual=dict(cur.fetchall())
    if any(actual.get(name)!=kind for name,kind in columns.items()):
        raise ValueError('Incompatible '+table+' schema before R2 activation')
    cur.execute('SELECT a.attname FROM pg_index i JOIN pg_attribute a '
                'ON a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey) '
                'WHERE i.indrelid=%s AND i.indisprimary',(relation[0],))
    if {row[0] for row in cur.fetchall()}!=set(primary):
        raise ValueError('Incompatible '+table+' primary key before R2 activation')
    return True
