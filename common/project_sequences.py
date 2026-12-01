"""Exact sequence state for isolated project recovery; setval is not rollbackable."""
from psycopg2 import sql
from psycopg2.extensions import parse_dsn


def _guard(conn):
    params = parse_dsn(conn.dsn)
    if (params.get('host') not in ('localhost','127.0.0.1','::1')
            or params.get('dbname') != 'project_r2_verify'
            or params.get('hostaddr') not in (None,'127.0.0.1','::1')):
        raise ValueError('Sequence recovery requires isolated localhost/project_r2_verify')


def snapshot(conn):
    _guard(conn)
    result = []
    with conn.cursor() as cur:
        cur.execute("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname='public' AND c.relkind='S' ORDER BY c.relname")
        names = [r[0] for r in cur.fetchall()]
        for name in names:
            cur.execute(sql.SQL('SELECT last_value,is_called FROM {}').format(sql.Identifier('public',name)))
            value, called = cur.fetchone()
            result.append(dict(schema='public',name=name,last_value=value,is_called=called))
    return result


def restore(conn, states):
    """Requires exclusive writer ownership; discard database on any failure."""
    _guard(conn)
    for state in states:
        if (set(state) != {'schema','name','last_value','is_called'}
                or state['schema'] != 'public' or not isinstance(state['name'],str)
                or type(state['last_value']) is not int or type(state['is_called']) is not bool):
            raise ValueError('Invalid sequence state')
    actual = {(s['schema'],s['name']) for s in snapshot(conn)}
    expected = {(s['schema'],s['name']) for s in states}
    if expected != actual or len(expected) != len(states):
        raise ValueError('Sequence inventory differs from checkpoint')
    with conn.cursor() as cur:
        for state in states:
            name = sql.Identifier(state['schema'],state['name']).as_string(conn)
            cur.execute('SELECT setval(%s::regclass,%s,%s)',
                        (name,state['last_value'],state['is_called']))
    if snapshot(conn) != sorted(states,key=lambda s:s['name']):
        raise ValueError('Sequence restore readback differs; discard working database')
