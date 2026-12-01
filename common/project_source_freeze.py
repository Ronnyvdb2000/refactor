"""Explicit reversible source DML fence; does not activate R2 or restore any data.

The caller must drain old jobs, verify a fresh checkpoint, and commit explicitly.
Restored guards permit the differently named isolated R2 database. Administrative
DDL/sequence calls are outside this DML fence and still require drained jobs.
"""
from uuid import uuid4
from psycopg2 import sql

FUNCTION='project_r2_cutover_source_guard'
TRIGGER='project_r2_cutover_source_guard'
BODY="""BEGIN
    IF current_database() = TG_ARGV[0] THEN
        RAISE EXCEPTION 'Source writes are frozen for the R2 cutover' USING ERRCODE='25006';
    END IF;
    RETURN NULL;
END"""


def _source(conn,source_database,authorized):
    if authorized is not True:raise ValueError('Explicit source freeze authorization required')
    if conn.autocommit:raise ValueError('Source freeze requires an explicit transaction')
    if source_database in ('project_r2_verify','project_r2_compact_verify'):
        raise ValueError('Cannot freeze a prepared R2 database')
    with conn.cursor() as cur:
        cur.execute('SELECT current_database()')
        if cur.fetchone()[0]!=source_database:raise ValueError('Source database identity differs')
        cur.execute("SET LOCAL lock_timeout='2s'")
        cur.execute("SET LOCAL statement_timeout='20s'")
        cur.execute('SELECT pg_try_advisory_xact_lock(741206,85)')
        if not cur.fetchone()[0]:raise RuntimeError('Another source cutover operation is active')
        cur.execute("SELECT EXISTS(SELECT 1 FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid "
                    "JOIN pg_class p ON p.oid=i.inhparent WHERE c.relnamespace='public'::regnamespace "
                    "OR p.relnamespace='public'::regnamespace)")
        if cur.fetchone()[0]:raise ValueError('Inherited/partitioned source tables require explicit support')
        cur.execute("SELECT relname,relkind,relispartition FROM pg_class WHERE relnamespace='public'::regnamespace "
                    "AND relkind IN ('r','p','f') ORDER BY relname")
        rows=cur.fetchall()
        if not rows or any(kind!='r' or partition for _,kind,partition in rows):
            raise ValueError('Source freeze requires nonempty plain public tables')
        tables=[name for name,_,_ in rows]
        cur.execute(sql.SQL('LOCK TABLE {} IN SHARE MODE NOWAIT').format(
            sql.SQL(',').join(sql.Identifier('public',name) for name in tables)))
    return tables


def freeze(conn,*,source_database='postgres',authorized=False):
    """Install the fence atomically; the caller owns commit/rollback and receipt."""
    tables=_source(conn,source_database,authorized)
    token=str(uuid4())
    with conn.cursor() as cur:
        cur.execute('SELECT to_regprocedure(%s)',('public.'+FUNCTION+'()',))
        if cur.fetchone()[0] is not None:raise ValueError('Existing source guard requires inspection')
        cur.execute('SELECT EXISTS(SELECT 1 FROM pg_trigger WHERE tgname=%s)',(TRIGGER,))
        if cur.fetchone()[0]:raise ValueError('Existing trigger name must not be overwritten')
        cur.execute(sql.SQL('CREATE FUNCTION public.{}() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER '
                            'SET search_path=pg_catalog AS %s').format(sql.Identifier(FUNCTION)),(BODY,))
        cur.execute(sql.SQL('REVOKE ALL ON FUNCTION public.{}() FROM PUBLIC').format(sql.Identifier(FUNCTION)))
        for table in tables:
            cur.execute(sql.SQL('CREATE TRIGGER {} BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON {} '
                                'FOR EACH STATEMENT EXECUTE FUNCTION public.{}(%s,%s)').format(
                sql.Identifier(TRIGGER),sql.Identifier('public',table),sql.Identifier(FUNCTION)),(source_database,token))
    return dict(version=1,source_database=source_database,tables=tables,token=token)


def unfreeze(conn,receipt,*,authorized=False):
    """Remove only the exact owned fence; never erase an unrelated/replaced guard."""
    if receipt.get('version')!=1:raise ValueError('Unknown source fence receipt')
    tables=_source(conn,receipt.get('source_database'),authorized)
    if tables!=receipt.get('tables'):raise ValueError('Source table inventory changed')
    with conn.cursor() as cur:
        cur.execute("SELECT p.prosrc,p.prosecdef,p.prorettype::regtype::text,l.lanname,p.proconfig "
                    "FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
                    "JOIN pg_language l ON l.oid=p.prolang "
                    "WHERE n.nspname='public' AND p.proname=%s AND p.pronargs=0",(FUNCTION,))
        row=cur.fetchone()
        if row!=(BODY,False,'trigger','plpgsql',['search_path=pg_catalog']):
            raise ValueError('Source guard implementation changed')
        cur.execute("SELECT c.relname,t.tgargs,t.tgenabled,t.tgtype FROM pg_trigger t "
                    "JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace f ON f.oid=p.pronamespace "
                    "WHERE n.nspname='public' AND t.tgname=%s AND f.nspname='public' AND p.proname=%s "
                    "ORDER BY c.relname",(TRIGGER,FUNCTION))
        guards=cur.fetchall()
        expected=(receipt['source_database']+'\0'+receipt['token']+'\0').encode()
        # BEFORE + INSERT + DELETE + UPDATE + TRUNCATE, statement level.
        if ([r[0] for r in guards]!=tables or any(bytes(args)!=expected or enabled!='O' or kind!=62
                                               for _,args,enabled,kind in guards)):
            raise ValueError('Source fence receipt or trigger state differs')
        for table in tables:
            cur.execute(sql.SQL('DROP TRIGGER {} ON {}').format(sql.Identifier(TRIGGER),sql.Identifier('public',table)))
        cur.execute(sql.SQL('DROP FUNCTION public.{}()').format(sql.Identifier(FUNCTION)))
