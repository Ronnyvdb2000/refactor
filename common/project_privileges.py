"""Read public ownership/grants and verify a local schema-only recovery archive.

No production restore entry point and no role passwords or role-attribute changes.
The role placeholders are confined to a disposable localhost test cluster.
"""
import json
from pathlib import Path
import tempfile

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn

from common.project_checkpoint import (
    download, object_store, run_pg, schema_signature,
    snapshot_connection, upload, validate_local,
)
from common.project_locale import database_locale, require_compatible
from common.project_maintenance import coordinated_write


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
        reference=upload(objects,archive)
        value=dict(version=1,phase='public_privileges_unverified',dump=reference,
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
        download(objects,value['dump'],archive)
        prepare_local_roles(local_dsn,value['required_roles'])
        with open(archive,'rb') as stream:
            run_pg(['pg_restore','--exit-on-error','--single-transaction',
                    '--dbname='+parse_dsn(local_dsn)['dbname']],local_dsn,readonly=False,stdin=stream)
    with snapshot_connection(local_dsn) as conn:
        if schema_signature(conn)!=value['schema']:raise ValueError('Recovered public schema differs')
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
