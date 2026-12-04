import base64
import hashlib
import json
from pathlib import Path
from unittest.mock import MagicMock

import psycopg2
import pytest
import yaml
from common import project_privileges as privileges
from common import project_checkpoint as checkpoint
from maintenance import project_r2_privilege_probe as probe
from test_project_checkpoint import native,objects


def signature():
    return dict(schemas=[['public','owner',[['owner','PUBLIC','USAGE',False]]]],
                relations=[['items','r','owner',[['owner','reader','SELECT',True]]]],
                columns=[['items','id',[['owner','column reader','SELECT',False]]]],
                routines=[['f()','f','function owner',[]]],types=[['enum','type owner',[]]],
                defaults=[['default owner','public','r',[['default owner','reader','SELECT',False]]]],views=[])


def test_required_roles_cover_owners_grantors_grantees_column_grants_and_defaults():
    assert privileges.required_roles(signature())==[
        'column reader','default owner','function owner','owner','reader','type owner']


@pytest.mark.parametrize('bad',['size','checksum','encoding','body'])
def test_archive_rejects_bad_encoding_size_and_digest(bad):
    raw=b'PGDMP-test';value=dict(encoding='base64',body=base64.b64encode(raw).decode(),
                               bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    assert privileges.archive_bytes(value)==raw
    value[dict(size='bytes',checksum='sha256',encoding='encoding',body='body')[bad]]={
        'size':len(raw)+1,'checksum':'0'*64,'encoding':'other','body':'%%%'}[bad]
    with pytest.raises(ValueError):privileges.archive_bytes(value)


def test_schema_acl_repair_refuses_remote_connection():
    class Remote:dsn='host=remote.example dbname=project_r2_verify'
    with pytest.raises(ValueError,match='localhost'):privileges.restore_public_schema_acl(Remote(),[])


@pytest.mark.parametrize('url',[
    'postgresql://writer:secret@remote.example/project_r2_verify',
    'postgresql://writer:secret@localhost/postgres',
    'host=localhost hostaddr=203.0.113.1 dbname=project_r2_verify'])
def test_role_setup_rejects_nonisolated_targets_before_connect(monkeypatch,url):
    connect=MagicMock();monkeypatch.setattr(privileges.psycopg2,'connect',connect)
    with pytest.raises(ValueError):privileges.prepare_local_roles(url,['anything'])
    connect.assert_not_called()


def test_role_setup_rejects_existing_objects_without_drop_or_create(monkeypatch):
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value=(True,)
    monkeypatch.setattr(privileges.psycopg2,'connect',lambda *a,**kw:conn)
    with pytest.raises(ValueError,match='pristine'):
        privileges.prepare_local_roles('host=localhost dbname=project_r2_verify',['role'])
    assert len(cur.execute.call_args_list)==1


def test_role_placeholders_have_no_login_or_admin_capabilities(monkeypatch):
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect=[(False,),(True,),None]
    monkeypatch.setattr(privileges.psycopg2,'connect',lambda *a,**kw:conn)
    privileges.prepare_local_roles('host=localhost dbname=project_r2_verify',['quoted role'])
    statements=[str(call.args[0]) for call in cur.execute.call_args_list]
    create=next(s for s in statements if 'CREATE ROLE' in s)
    for constraint in ['NOLOGIN','NOSUPERUSER','NOCREATEDB','NOCREATEROLE','NOBYPASSRLS']:
        assert constraint in create
    assert not any('ALTER ROLE' in s or 'PASSWORD' in s for s in statements)


def test_cold_recovery_never_receives_source_secret(monkeypatch,tmp_path):
    monkeypatch.setattr(probe, 'backend', lambda *a, **k: 'supabase')
    path=tmp_path/'request.json';path.write_text(json.dumps(dict(mode='verify',production_activation=False,external_notifications=False)))
    monkeypatch.setattr(probe,'REQUEST',path)
    monkeypatch.setenv('LOCAL_PROJECT_VERIFY_DB_URL','host=localhost dbname=project_r2_verify')
    monkeypatch.setenv('SUPABASE_DB_URL','private-source')
    recover=MagicMock();monkeypatch.setattr(probe,'recover',recover)
    with pytest.raises(ValueError,match='source DSN'):probe.run('recover')
    recover.assert_not_called()


def test_workflow_limits_source_to_schema_capture_and_publishes_no_raw_dump():
    root=Path(__file__).resolve().parents[1]
    value=yaml.load((root/'.github/workflows/project_r2_privilege_probe.yml').read_text(),Loader=yaml.BaseLoader)
    job=value['jobs']['verify'];assert 'SUPABASE_DB_URL' not in job['env']
    steps=[s for s in job['steps'] if 'SUPABASE_DB_URL' in s.get('env',{})]
    assert len(steps)==1 and steps[0]['run'].endswith(' capture')
    artifact=next(s for s in job['steps'] if s.get('uses','').startswith('actions/upload-artifact'))
    assert '.dump' not in artifact['with']['path']
    assert job['concurrency']['group']=='project-r2-writer'


def test_native_original_owner_column_grants_default_acl_and_view_restore(native,objects):
    source,target=native
    conn=psycopg2.connect(source)
    try:
        with conn,conn.cursor() as cur:
            cur.execute('CREATE ROLE "privilege reader" NOLOGIN')
            cur.execute('CREATE ROLE "privilege owner" NOLOGIN')
            cur.execute('GRANT SELECT(precise) ON public.parent TO "privilege reader" WITH GRANT OPTION')
            cur.execute('CREATE VIEW public.visible WITH (security_invoker=true) AS SELECT id FROM public.parent')
            cur.execute('ALTER VIEW public.visible OWNER TO "privilege owner"')
            cur.execute('ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO "privilege reader"')
        reference=privileges.capture(source,target,objects=objects)
        value=objects.read(reference)
        assert value['phase']=='public_privileges_unverified'
        assert 'privilege reader' in value['required_roles']
        result=privileges.recover(reference,target,objects=objects)
        assert result['status']=='verified_public_ownership_and_grants'
        assert result['role_attributes_restored'] is False
        assert result['latest_r2_rows_restored'] is False
        with checkpoint.snapshot_connection(target) as recovered:
            assert privileges.privilege_signature(recovered)==value['privileges']
            with recovered.cursor() as cur:
                cur.execute('SELECT count(*) FROM public.parent');assert cur.fetchone()==(0,)
        with checkpoint.snapshot_connection(source) as unchanged:
            with unchanged.cursor() as cur:
                cur.execute('SELECT count(*) FROM public.parent');assert cur.fetchone()==(1,)
    finally:
        conn.close()
        cleanup=psycopg2.connect(target)
        with cleanup,cleanup.cursor() as cur:cur.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
        cleanup.close()
