"""Real R2 commit/restart proof on a read-only project copy; no source writes."""
import json
import os
from pathlib import Path
import re
import secrets

import psycopg2
from psycopg2.extensions import make_dsn

from common.backtest_storage import R2Store,store,MARKER
from common.project_checkpoint import export_and_verify,recover_and_verify,snapshot_connection,fingerprint
from common.project_changes import install
from common.project_access import configure,ROLE
from common.project_commit import RecoveryTestConnection
from common.project_journal import Journal
from common.project_lease import Lease
from common.project_recovery import recover
from common.project_sequences import snapshot


def rows(conn):
    result = {}
    with conn.cursor() as cur:
        for table in ('r2_probe_parent','r2_probe_child','r2_probe_audit'):
            cur.execute('SELECT row_to_json(t)::text FROM public.'+table+' t ORDER BY id')
            result[table] = [r[0] for r in cur.fetchall()]
    return result


def main():
    run = os.environ['GITHUB_RUN_ID']
    if not re.fullmatch('[0-9]+',run):
        raise ValueError('Numeric workflow run identity required')
    dsn = os.environ['LOCAL_PROJECT_VERIFY_DB_URL']
    print('Runtime proof: verified read-only source copy',flush=True)
    request = json.loads(Path('config/project_r2_runtime_probe_request.json').read_text())
    if request.get('staged_reference'):
        report = recover_and_verify(request['staged_reference'],dsn)
    else:
        report = export_and_verify(os.environ['SUPABASE_DB_URL'],dsn)
    checkpoint = report['manifest'][MARKER]['sha256']
    namespace = 'project/v1/probes/'+run
    existing = store()
    objects = R2Store(existing.client,existing.bucket,namespace+'/transactions')
    journal = Journal(objects,namespace)
    initial = journal.initialize(checkpoint)
    admin = psycopg2.connect(dsn,options='-c timezone=UTC -c extra_float_digits=3')
    lease = None
    try:
        print('Runtime proof: create isolated fixtures and application role',flush=True)
        with admin.cursor() as cur:
            cur.execute('''
                CREATE TABLE r2_probe_parent(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    value numeric, doubled numeric GENERATED ALWAYS AS (value*2) STORED);
                CREATE TABLE r2_probe_child(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    parent_id bigint REFERENCES r2_probe_parent(id),note text);
                CREATE TABLE r2_probe_audit(id bigint PRIMARY KEY REFERENCES r2_probe_parent(id),note text);
                CREATE FUNCTION r2_probe_audit_write() RETURNS trigger LANGUAGE plpgsql AS $$
                    BEGIN INSERT INTO r2_probe_audit VALUES(NEW.id,'created'); RETURN NEW; END $$;
                CREATE TRIGGER business_audit AFTER INSERT ON r2_probe_parent
                    FOR EACH ROW EXECUTE FUNCTION r2_probe_audit_write();
            ''')
        install(admin)
        password = secrets.token_urlsafe(32)
        configure(admin,password)
        admin.commit()
        lease = Lease(objects).acquire()
        owned = journal.fence(*initial,lease.owner)
        app = psycopg2.connect(make_dsn(dsn,user=ROLE,password=password),
                              connection_factory=RecoveryTestConnection,
                              options='-c timezone=UTC -c extra_float_digits=3')
        try:
            print('Runtime proof: two real R2 commit acknowledgements',flush=True)
            app.attach(journal,*owned,lease=lease)
            with app:
                with app.cursor() as cur:
                    cur.execute('INSERT INTO r2_probe_parent(value) '
                                'VALUES(0.123456789012345678901234567890) RETURNING id')
                    ident = cur.fetchone()[0]
                    cur.execute("INSERT INTO r2_probe_child(parent_id,note) VALUES(%s,'é中')",(ident,))
            with app:
                with app.cursor() as cur:
                    cur.execute('UPDATE r2_probe_parent SET value=value+1 WHERE id=%s',(ident,))
            expected = rows(admin)
            expected_sequences = snapshot(admin)
            admin.commit()
        finally:
            app.close()
        print('Runtime proof: reset isolated fixtures and recover twice',flush=True)
        tip = journal.read()
        if tip[0]['sequence'] != 2:
            raise ValueError('Expected exactly two durably confirmed transactions')
        # Recreate the unchanged empty fixture boundary. Only isolated probe rows
        # are removed; every original project table is checked again afterwards.
        with admin.cursor() as cur:
            cur.execute('SET LOCAL session_replication_role=replica')
            cur.execute('DELETE FROM r2_probe_child; DELETE FROM r2_probe_audit; DELETE FROM r2_probe_parent')
            cur.execute('SET LOCAL session_replication_role=origin')
            cur.execute('DELETE FROM project_r2_internal.changes')
            cur.execute("SELECT setval('r2_probe_parent_id_seq',100000,true)")
        admin.commit()
        if recover(admin,journal,checkpoint) != tip:
            raise ValueError('Recovered project boundary differs')
        if rows(admin) != expected or snapshot(admin) != expected_sequences:
            raise ValueError('Recovered rows or sequence states differ')
        admin.commit()
        if recover(admin,journal,checkpoint) != tip or rows(admin) != expected:
            raise ValueError('Second recovery applied transactions twice')
        admin.commit()
        print('Runtime proof: recheck every original copied table',flush=True)
        with snapshot_connection(dsn) as comparison:
            for table, expected_hash in report['tables'].items():
                if fingerprint(comparison,table) != expected_hash:
                    raise ValueError('Original copied project rows changed: '+table)
        report.update(status='real_r2_commit_recovery_verified',namespace=namespace,
                      confirmed_transactions=2,recovery_restarts=2,
                      original_tables_unchanged=True,source_modified=False,
                      production_backend='supabase')
        target = Path('results/project_r2_runtime_probe.json')
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
        print(json.dumps({k:v for k,v in report.items() if k != 'tables'},sort_keys=True),flush=True)
    finally:
        admin.close()
        if lease is not None:
            lease.release()


if __name__ == '__main__':
    try:
        main()
    except BaseException as error:
        import traceback
        frames = traceback.extract_tb(error.__traceback__)
        location = Path(frames[-1].filename).name+':'+str(frames[-1].lineno) if frames else 'unknown'
        code = getattr(error,'pgcode',None)
        safe_code = code if isinstance(code,str) and re.fullmatch('[A-Z0-9]{5}',code) else 'none'
        print('R2 runtime proof failed: '+type(error).__name__+' at '+location+' SQLSTATE='+safe_code,flush=True)
        raise SystemExit(1) from None
