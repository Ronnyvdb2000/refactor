"""Guarded row replay on isolated migration databases, never production.

Replay suppresses ordinary triggers because their recorded side effects are
already in the journal, then independently validates all foreign keys.
"""
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
from uuid import uuid4


def _rows(conn, changes):
    params = parse_dsn(conn.dsn)
    if (params.get('host') not in ('localhost', '127.0.0.1', '::1')
            or params.get('dbname') != 'project_r2_verify'
            or params.get('hostaddr') not in (None, '127.0.0.1', '::1')):
        raise ValueError('Replay requires isolated localhost/project_r2_verify')
    if conn.autocommit:
        raise ValueError('Replay requires an explicit transaction')
    # The caller commits this recorded transaction only after row/FK checks
    # and its sequence/boundary state verify. The application stays unbound
    # until the entire recovery chain has succeeded.
    catalogue={}
    with conn.cursor() as cur:
        for change in changes:
            schema, table, operation = change['schema'], change['table'], change['operation']
            old, new = change['old'], change['new']
            if (schema != 'public' or operation not in ('INSERT','UPDATE','DELETE')
                    or (old is None) != (operation == 'INSERT')
                    or (new is None) != (operation == 'DELETE')):
                raise ValueError('Invalid replay operation')
            target = sql.Identifier(schema, table)
            key=(schema,table)
            if key not in catalogue:
                cur.execute('SELECT c.oid,c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace '
                            'WHERE n.nspname=%s AND c.relname=%s', key)
                relation = cur.fetchone()
                if relation is None or relation[1] != 'r':
                    raise ValueError('Replay target must be an ordinary existing table')
                oid = relation[0]
                cur.execute("SELECT attname,attidentity FROM pg_attribute WHERE attrelid=%s AND attnum>0 "
                            "AND NOT attisdropped AND attgenerated='' ORDER BY attnum", (oid,))
                attributes=cur.fetchall()
                cur.execute('SELECT a.attname FROM pg_index i JOIN pg_attribute a '
                            'ON a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey) '
                            'WHERE i.indrelid=%s AND i.indisprimary ORDER BY a.attnum',(oid,))
                primary=[row[0] for row in cur.fetchall()]
                catalogue[key]=(attributes,primary)
            attributes,primary=catalogue[key]
            columns = [r[0] for r in attributes]
            names = sql.SQL(',').join(map(sql.Identifier, columns))
            selected = sql.SQL(',').join(sql.SQL('r.{}').format(sql.Identifier(c)) for c in columns)
            if old is not None:
                if primary:
                    # Restrict by the native primary key before comparing the
                    # entire old row. Full-row equality remains mandatory, while
                    # large refresh replay avoids a table scan per change.
                    predicates=sql.SQL(' AND ').join(sql.SQL('t.{}=r.{}').format(
                        sql.Identifier(column),sql.Identifier(column)) for column in primary)
                    cur.execute(sql.SQL('SELECT t.ctid FROM {} t CROSS JOIN '
                        'json_populate_record(NULL::{},%s::json) r WHERE {} AND '
                        'row_to_json(t)::jsonb=%s::jsonb LIMIT 2 FOR UPDATE OF t').format(
                            target,target,predicates),(old,old))
                else:
                    cur.execute(sql.SQL('SELECT ctid FROM {} t WHERE row_to_json(t)::jsonb=%s::jsonb LIMIT 2 FOR UPDATE').format(target), (old,))
                matches = cur.fetchall()
                if len(matches) != 1:
                    raise ValueError('Replay old row must match exactly once')
                location = matches[0][0]
            if operation == 'INSERT':
                cur.execute(sql.SQL('INSERT INTO {} ({}) OVERRIDING SYSTEM VALUE '
                                    'SELECT {} FROM json_populate_record(NULL::{},%s::json) r '
                                    'RETURNING row_to_json({}.*)::jsonb=%s::jsonb').format(
                                        target,names,selected,target,sql.Identifier(table)), (new,new))
            elif operation == 'UPDATE':
                mutable = [name for name, identity in attributes if identity != 'a']
                if not mutable:
                    cur.execute('SELECT %s::jsonb=%s::jsonb', (old,new))
                    if not cur.fetchone()[0]:
                        raise ValueError('Cannot change an always-generated identity')
                    continue
                names = sql.SQL(',').join(map(sql.Identifier, mutable))
                selected = sql.SQL(',').join(sql.SQL('r.{}').format(sql.Identifier(c)) for c in mutable)
                cur.execute(sql.SQL('UPDATE {} t SET ({})=(SELECT {} FROM json_populate_record(NULL::{},%s::json) r) '
                                    'WHERE ctid=%s RETURNING row_to_json(t)::jsonb=%s::jsonb').format(
                                        target,names,selected,target), (new,location,new))
            else:
                cur.execute(sql.SQL('DELETE FROM {} WHERE ctid=%s').format(target), (location,))
                continue
            # Compare the complete stored row, including generated columns, in
            # the DML response. Avoid a second SQL round trip and retransmission
            # of the actual row for every journal change.
            if not cur.fetchone()[0]:
                raise ValueError('Replay generated row differs from journal')


def replay(conn, changes):
    """Apply one committed transaction; any error rolls row changes back.

    Sequence restoration is separate: PostgreSQL setval is nontransactional.
    Callers must discard the working database after any sequence restore error.
    """
    # Validate the endpoint before even creating a savepoint.
    params = parse_dsn(conn.dsn)
    if (params.get('host') not in ('localhost', '127.0.0.1', '::1')
            or params.get('dbname') != 'project_r2_verify'
            or params.get('hostaddr') not in (None, '127.0.0.1', '::1')):
        raise ValueError('Replay requires isolated localhost/project_r2_verify')
    if conn.autocommit:
        raise ValueError('Replay requires an explicit transaction')
    point = sql.Identifier('r2_replay_' + uuid4().hex)
    with conn.cursor() as cur:
        cur.execute(sql.SQL('SAVEPOINT {}').format(point))
        try:
            cur.execute("SELECT current_setting('session_replication_role')")
            previous_role = cur.fetchone()[0]
            cur.execute("SELECT EXISTS(SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
                        "JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' "
                        "AND t.tgenabled IN ('A','R'))")
            if cur.fetchone()[0]:
                raise ValueError('Always/replica triggers require explicit replay support')
            cur.execute("SET LOCAL session_replication_role = replica")
            cur.execute('SET CONSTRAINTS ALL DEFERRED')
            _rows(conn, changes)
            cur.execute("SELECT set_config('session_replication_role',%s,true)", (previous_role,))
            # Validate the actual rows even though normal FK triggers were
            # suppressed. A fresh NOT VALID copy forces a complete native scan,
            # including composite keys, MATCH FULL and custom equality operators.
            cur.execute("SELECT n.nspname,c.relname,pg_get_constraintdef(k.oid) "
                        "FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid "
                        "JOIN pg_namespace n ON n.oid=c.relnamespace "
                        "WHERE n.nspname='public' AND k.contype='f'")
            constraints = cur.fetchall()
            for schema, table, definition in constraints:
                name = sql.Identifier('r2_validate_' + uuid4().hex)
                target = sql.Identifier(schema, table)
                definition = definition.removesuffix(' NOT VALID')
                cur.execute(sql.SQL('ALTER TABLE {} ADD CONSTRAINT {} {} NOT VALID').format(
                    target,name,sql.SQL(definition)))
                cur.execute(sql.SQL('ALTER TABLE {} VALIDATE CONSTRAINT {}').format(target,name))
                cur.execute(sql.SQL('ALTER TABLE {} DROP CONSTRAINT {}').format(target,name))
            cur.execute('SET CONSTRAINTS ALL IMMEDIATE')
        except BaseException:
            cur.execute(sql.SQL('ROLLBACK TO SAVEPOINT {}').format(point))
            cur.execute(sql.SQL('RELEASE SAVEPOINT {}').format(point))
            raise
        cur.execute(sql.SQL('RELEASE SAVEPOINT {}').format(point))
