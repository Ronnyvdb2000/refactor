"""Read public ownership/grants and verify a local schema-only recovery archive.

No production restore entry point and no role passwords or role-attribute changes.
The role placeholders are confined to a disposable localhost test cluster.
"""
import base64
import hashlib
import json
from pathlib import Path
import tempfile

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn

from common.project_checkpoint import run_pg, schema_signature, snapshot_connection, validate_local
from common.backtest_storage import R2Store,store
from common.project_locale import database_locale, require_compatible
from common.project_maintenance import coordinated_write

MAX_ARCHIVE=16*1024*1024


def object_store():
    base=store()
    # A self-contained recovery object lives outside the data checkpoint GC's
    # managed patterns; no unregistered dump dependency can expire underneath it.
    return R2Store(base.client,base.bucket,'project/v1/privileges')


def archive_bytes(value):
    size=value.get('bytes')
    if (value.get('encoding')!='base64' or type(size) is not int or not 0<size<=MAX_ARCHIVE
            or not isinstance(value.get('body'),str) or len(value['body'])>4*((MAX_ARCHIVE+2)//3)):
        raise ValueError('Invalid privilege archive encoding/size')
    raw=base64.b64decode(value['body'],validate=True)
    if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=value.get('sha256'):
        raise ValueError('Privilege archive checksum/size differs')
    return raw


def acl_expression(value):
    return "COALESCE((SELECT jsonb_agg(jsonb_build_array(pg_get_userbyid(a.grantor)," \
        "CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END," \
        "a.privilege_type,a.is_grantable) ORDER BY a.grantor::regrole::text," \
        "a.grantee::regrole::text,a.privilege_type,a.is_grantable) FROM aclexplode("+value+") a),'[]'::jsonb)"


def privilege_signature(conn):
    """Normalize effective ACL entries rather than their storage array order."""
    queries={
        'schemas': "SELECT nspname,pg_get_userbyid(nspowner),"+acl_expression(
            "coalesce(nspacl,acldefault('n',nspowner))")+" FROM pg_namespace WHERE nspname='public'",
        'relations': "SELECT relname,relkind,pg_get_userbyid(relowner),"+acl_expression(
            "coalesce(relacl,acldefault(CASE WHEN relkind='S' THEN 's'::\"char\" ELSE 'r'::\"char\" END,relowner))")+
            " FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind IN ('r','p','v','m','S','f')",
        'columns': "SELECT c.relname,a.attname,"+acl_expression('a.attacl')+
            " FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid WHERE c.relnamespace='public'::regnamespace "
            "AND c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped",
        'routines': "SELECT p.oid::regprocedure::text,p.prokind,pg_get_userbyid(p.proowner),"+acl_expression(
            "coalesce(p.proacl,acldefault('f',p.proowner))")+
            " FROM pg_proc p WHERE p.pronamespace='public'::regnamespace",
        'types': "SELECT t.typname,pg_get_userbyid(t.typowner),"+acl_expression(
            "coalesce(t.typacl,acldefault('T',t.typowner))")+
            " FROM pg_type t LEFT JOIN pg_class c ON c.oid=t.typrelid WHERE t.typnamespace='public'::regnamespace "
            "AND (t.typtype IN ('d','e','r','m') OR (t.typtype='c' AND c.relkind='c'))",
        'defaults': "SELECT pg_get_userbyid(d.defaclrole),coalesce(n.nspname,'<global>'),d.defaclobjtype,"+
            acl_expression('d.defaclacl')+" FROM pg_default_acl d LEFT JOIN pg_namespace n ON n.oid=d.defaclnamespace "
            "WHERE d.defaclnamespace IN (0,'public'::regnamespace)",
        'views': "SELECT c.relname,pg_get_viewdef(c.oid,true),c.reloptions FROM pg_class c "
            "WHERE c.relnamespace='public'::regnamespace AND c.relkind IN ('v','m')",
    }
    result={}
    with conn.cursor() as cur:
        # Regprocedure output and view definitions must not depend on session search_path.
        cur.execute('SET LOCAL search_path=public,pg_catalog')
        for key,query in queries.items():
            cur.execute(query);result[key]=[list(row) for row in cur.fetchall()]
    return {key:sorted(rows,key=lambda row:json.dumps(row)) for key,rows in result.items()}


def required_roles(signature):
    roles=set()
    for key in ('schemas','relations','routines','types','defaults'):
        for row in signature[key]:
            owner=row[0] if key=='defaults' else row[-2]
            roles.add(owner)
            for grantor,grantee,_,_ in row[-1]:roles.update((grantor,grantee))
    for _,_,acl in signature['columns']:
        for grantor,grantee,_,_ in acl:roles.update((grantor,grantee))
    # pg_policies formats its roles as an array; use PostgreSQL to discover role
    # identities separately in capture instead of parsing PostgreSQL array text.
    return sorted(roles-{'PUBLIC'})


def require_empty(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT EXISTS(SELECT 1 FROM pg_class WHERE relnamespace='public'::regnamespace) "
                    "OR EXISTS(SELECT 1 FROM pg_proc WHERE pronamespace='public'::regnamespace) "
                    "OR EXISTS(SELECT 1 FROM pg_type WHERE typnamespace='public'::regnamespace)")
        if cur.fetchone()[0]:raise ValueError('Privilege restore destination must be pristine')


def prepare_local_roles(dsn,roles):
    validate_local(dsn)
    conn=psycopg2.connect(dsn,connect_timeout=30)
    try:
        with conn,conn.cursor() as cur:
            require_empty(conn)
            cur.execute('SELECT rolsuper FROM pg_roles WHERE rolname=current_user')
            if cur.fetchone()!=(True,):raise ValueError('Disposable role setup requires local superuser')
            for role in roles:
                cur.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',(role,))
                if cur.fetchone() is None:
                    if role.startswith('pg_'):raise ValueError('Missing built-in role must not be emulated')
                    cur.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
                                        'NOINHERIT NOREPLICATION NOBYPASSRLS').format(sql.Identifier(role)))
            cur.execute('DROP SCHEMA public RESTRICT')
    finally:conn.close()


def restore_public_schema_acl(conn,expected):
    """pg_dump's special public-schema baseline must not lose PUBLIC USAGE.

    Replay the captured schema ACL, including its grantors, rather than assuming
    CREATE SCHEMA reproduces initdb's public-schema privileges. Local only;
    the caller compares the complete catalogue before committing this repair.
    """
    validate_local(conn.dsn)
    if len(expected)!=1 or expected[0][0]!='public':raise ValueError('One public schema ACL required')
    _,owner,entries=expected[0]
    if any(entry[2] not in ('USAGE','CREATE') or type(entry[3]) is not bool for entry in entries):
        raise ValueError('Unknown schema privilege')
    with conn.cursor() as cur:
        cur.execute(sql.SQL('ALTER SCHEMA public OWNER TO {}').format(sql.Identifier(owner)))
        cur.execute("SELECT DISTINCT a.grantee FROM pg_namespace n CROSS JOIN LATERAL "
                    "aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE n.nspname='public'")
        ids=[r[0] for r in cur.fetchall()]
        grantees={'PUBLIC'}
        for oid in ids:
            if oid:
                cur.execute('SELECT pg_get_userbyid(%s)',(oid,));grantees.add(cur.fetchone()[0])
        for name in sorted(grantees):
            principal=sql.SQL('PUBLIC') if name=='PUBLIC' else sql.Identifier(name)
            cur.execute(sql.SQL('REVOKE ALL ON SCHEMA public FROM {} CASCADE').format(principal))
        pending=list(entries)
        while pending:
            remaining=[]
            for grantor,grantee,privilege,option in pending:
                cur.execute('SELECT has_schema_privilege(%s,%s,%s)',
                            (grantor,'public',privilege+' WITH GRANT OPTION'))
                if cur.fetchone()!=(True,):
                    remaining.append((grantor,grantee,privilege,option));continue
                cur.execute('SAVEPOINT project_schema_acl')
                try:
                    cur.execute(sql.SQL('SET LOCAL ROLE {}').format(sql.Identifier(grantor)))
                    principal=sql.SQL('PUBLIC') if grantee=='PUBLIC' else sql.Identifier(grantee)
                    cur.execute(sql.SQL('GRANT {} ON SCHEMA public TO {}{}').format(
                        sql.SQL(privilege),principal,sql.SQL(' WITH GRANT OPTION' if option else '')))
                    cur.execute('SET LOCAL ROLE NONE')
                    cur.execute('RELEASE SAVEPOINT project_schema_acl')
                except psycopg2.Error:
                    cur.execute('ROLLBACK TO SAVEPOINT project_schema_acl')
                    cur.execute('RELEASE SAVEPOINT project_schema_acl')
                    remaining.append((grantor,grantee,privilege,option))
            if len(remaining)==len(pending):raise ValueError('Schema grantor chain cannot be restored')
            pending=remaining


@coordinated_write
def capture(source_dsn,local_dsn,*,objects=None):
    """Snapshot just the public schema, retaining owners, grants and default ACLs."""
    validate_local(local_dsn)
    with snapshot_connection(local_dsn) as target:require_empty(target)
    objects=objects or object_store()
    with tempfile.TemporaryDirectory() as temp:
        archive=Path(temp)/'public-privileges.dump'
        with snapshot_connection(source_dsn) as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT pg_export_snapshot()');snapshot=cur.fetchone()[0]
                cur.execute("SELECT DISTINCT pg_get_userbyid(r) FROM pg_policy p "
                            "JOIN pg_class c ON c.oid=p.polrelid CROSS JOIN unnest(p.polroles) AS roles(r) "
                            "WHERE c.relnamespace='public'::regnamespace AND r<>0")
                policy_roles=[row[0] for row in cur.fetchall()]
            schema=schema_signature(conn);signature=privilege_signature(conn);locale=database_locale(conn)
            with snapshot_connection(local_dsn) as target:require_compatible(locale,database_locale(target))
            roles=sorted(set(required_roles(signature)+policy_roles))
            with open(archive,'wb') as stream:
                run_pg(['pg_dump','--format=custom','--schema-only','--schema=public',
                        '--lock-wait-timeout=5s','--snapshot='+snapshot],source_dsn,readonly=True,stdout=stream)
        if not 0<archive.stat().st_size<=MAX_ARCHIVE:raise ValueError('Privilege schema archive exceeds limit')
        raw=archive.read_bytes()
        encoded=dict(encoding='base64',body=base64.b64encode(raw).decode('ascii'),
                     bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        value=dict(version=1,phase='public_privileges_unverified',archive=encoded,
                   privileges=signature,schema=schema,database_locale=locale,required_roles=roles,
                   source_modified=False,role_attributes_restored=False,role_memberships_restored=False)
        return objects.write(value)


@coordinated_write
def recover(reference,local_dsn,*,objects=None):
    """Restore an immutable archive with original ACLs only into empty localhost."""
    validate_local(local_dsn)
    objects=objects or object_store();value=objects.read(reference)
    if value.get('version')!=1 or value.get('phase')!='public_privileges_unverified':
        raise ValueError('Expected public privilege recovery archive')
    with snapshot_connection(local_dsn) as conn:
        require_empty(conn);require_compatible(value['database_locale'],database_locale(conn))
    with tempfile.TemporaryDirectory() as temp:
        archive=Path(temp)/'public-privileges.dump'
        archive.write_bytes(archive_bytes(value['archive']))
        prepare_local_roles(local_dsn,value['required_roles'])
        with open(archive,'rb') as stream:
            run_pg(['pg_restore','--exit-on-error','--single-transaction',
                    '--dbname='+parse_dsn(local_dsn)['dbname']],local_dsn,readonly=False,stdin=stream)
    with snapshot_connection(local_dsn) as conn:
        if schema_signature(conn)!=value['schema']:raise ValueError('Recovered public schema differs')
    repair=psycopg2.connect(local_dsn,connect_timeout=30)
    try:
        with repair:
            restore_public_schema_acl(repair,value['privileges']['schemas'])
            if privilege_signature(repair)!=value['privileges']:
                raise ValueError('Recovered public ownership/ACL differs before commit')
    finally:repair.close()
    with snapshot_connection(local_dsn) as conn:
        actual=privilege_signature(conn)
        if actual!=value['privileges']:
            fields=[key for key in actual if actual[key]!=value['privileges'].get(key)]
            raise ValueError('Recovered public ownership/ACL differs: '+','.join(fields))
    verified=objects.write({**value,'phase':'public_privileges_verified','recovered_from':reference})
    return dict(status='verified_public_ownership_and_grants',manifest=verified,
                relations=len(actual['relations']),routines=len(actual['routines']),
                default_acl_entries=len(actual['defaults']),required_role_count=len(value['required_roles']),
                source_modified=False,production_cutover_executed=False,
                latest_r2_rows_restored=False,role_attributes_restored=False,role_memberships_restored=False)
