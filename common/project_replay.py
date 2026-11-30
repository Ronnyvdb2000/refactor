"""Guarded row replay on isolated migration databases, never production.

This first replay implementation rejects foreign keys and business triggers.
They require explicit integration before a project storage cutover.
"""
from psycopg2 import sql
from psycopg2.extensions import parse_dsn


def replay(conn, changes):
    params = parse_dsn(conn.dsn)
    if (params.get('host') not in ('localhost', '127.0.0.1', '::1')
            or params.get('dbname') != 'project_r2_verify'
            or params.get('hostaddr') not in (None, '127.0.0.1', '::1')):
        raise ValueError('Replay requires isolated localhost/project_r2_verify')
    if conn.autocommit:
        raise ValueError('Replay requires an explicit transaction')
    # The caller commits only after the entire chain and resulting state verify.
    with conn.cursor() as cur:
        for change in changes:
            schema, table, operation = change['schema'], change['table'], change['operation']
            old, new = change['old'], change['new']
            if (schema != 'public' or operation not in ('INSERT','UPDATE','DELETE')
                    or (old is None) != (operation == 'INSERT')
                    or (new is None) != (operation == 'DELETE')):
                raise ValueError('Invalid replay operation')
            target = sql.Identifier(schema, table)
            cur.execute('SELECT c.oid,c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace '
                        'WHERE n.nspname=%s AND c.relname=%s', (schema, table))
            relation = cur.fetchone()
            if relation is None or relation[1] != 'r':
                raise ValueError('Replay target must be an ordinary existing table')
            oid = relation[0]
            cur.execute("SELECT EXISTS(SELECT 1 FROM pg_constraint WHERE (conrelid=%s OR confrelid=%s) AND contype='f') "
                        "OR EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid=%s AND NOT tgisinternal "
                        "AND tgname NOT IN ('project_r2_capture','project_r2_no_truncate'))", (oid,oid,oid))
            if cur.fetchone()[0]:
                raise ValueError('Foreign keys and business triggers require verified replay support')
            cur.execute("SELECT attname FROM pg_attribute WHERE attrelid=%s AND attnum>0 "
                        "AND NOT attisdropped AND attgenerated='' ORDER BY attnum", (oid,))
            columns = [r[0] for r in cur.fetchall()]
            names = sql.SQL(',').join(map(sql.Identifier, columns))
            selected = sql.SQL(',').join(sql.SQL('r.{}').format(sql.Identifier(c)) for c in columns)
            if old is not None:
                cur.execute(sql.SQL('SELECT ctid FROM {} t WHERE row_to_json(t)::jsonb=%s::jsonb LIMIT 2 FOR UPDATE').format(target), (old,))
                matches = cur.fetchall()
                if len(matches) != 1:
                    raise ValueError('Replay old row must match exactly once')
                location = matches[0][0]
            if operation == 'INSERT':
                cur.execute(sql.SQL('INSERT INTO {} ({}) OVERRIDING SYSTEM VALUE '
                                    'SELECT {} FROM json_populate_record(NULL::{},%s::json) r RETURNING row_to_json({}.*)::text').format(
                                        target,names,selected,target,sql.Identifier(table)), (new,))
            elif operation == 'UPDATE':
                cur.execute(sql.SQL('UPDATE {} t SET ({})=(SELECT {} FROM json_populate_record(NULL::{},%s::json) r) '
                                    'WHERE ctid=%s RETURNING row_to_json(t)::text').format(target,names,selected,target), (new,location))
            else:
                cur.execute(sql.SQL('DELETE FROM {} WHERE ctid=%s').format(target), (location,))
                continue
            actual = cur.fetchone()[0]
            cur.execute('SELECT %s::jsonb=%s::jsonb', (actual,new))
            if not cur.fetchone()[0]:
                raise ValueError('Replay generated row differs from journal')
