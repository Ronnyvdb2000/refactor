"""Read and compare database sort contracts; never changes database settings."""


def database_locale(conn):
    with conn.cursor() as cur:
        # PostgreSQL 17 renamed daticulocale to datlocale. JSON extraction keeps
        # this read compatible with both the 16 test runtime and PostgreSQL 17.
        cur.execute("SELECT pg_encoding_to_char(d.encoding),d.datlocprovider,d.datcollate,d.datctype,"
                    "coalesce(to_jsonb(d)->>'datlocale',to_jsonb(d)->>'daticulocale'),"
                    "d.datcollversion,pg_database_collation_actual_version(d.oid) "
                    "FROM pg_database d WHERE d.datname=current_database()")
        row = cur.fetchone()
    return dict(zip(('encoding','provider','collate','ctype','locale','recorded_version','actual_version'),row))


def require_compatible(expected, actual):
    if expected.get('provider') not in ('c','i') or actual.get('provider') not in ('c','i'):
        raise ValueError('Unsupported database locale provider')
    for value in (expected,actual):
        if value.get('recorded_version') != value.get('actual_version'):
            raise ValueError('Database collation version is stale; compatibility not proven')
    fields = ('encoding','provider','locale','actual_version')
    if expected['provider'] == 'c':fields += ('collate','ctype')
    if any(expected.get(key) != actual.get(key) for key in fields):
        raise ValueError('Database sort contract differs from verified source')
