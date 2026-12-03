import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import psycopg2
import pytest
import yaml

from maintenance import project_r2_cutover_probe as probe

LOCAL='postgresql://postgres:runner-only@127.0.0.1:55432/project_r2_verify'


@pytest.fixture
def isolated(monkeypatch,tmp_path):
    request=tmp_path/'request.json'
    request.write_text(json.dumps(dict(mode='verify',production_activation=False,external_notifications=False)))
    monkeypatch.setattr(probe,'REQUEST',request)
    monkeypatch.setattr(probe,'REPORT',tmp_path/'report.json')
    monkeypatch.setattr(probe,'PRIVATE',tmp_path/'private.json')
    monkeypatch.setattr(probe,'LOCALE_REPORT',tmp_path/'locale.json')
    monkeypatch.setattr(probe,'configured_backend',lambda:'supabase')
    monkeypatch.setattr(probe,'current_runtime',lambda:None)
    monkeypatch.setenv('GITHUB_RUN_ID','123')
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','1')
    monkeypatch.setenv('LOCAL_PROJECT_VERIFY_DB_URL',LOCAL)
    for key in ('SUPABASE_DB_URL','PROJECT_DB_BACKEND','TELEGRAM_TOKEN','TELEGRAM_CHAT_ID',
                'EMAIL_USER','EMAIL_PASS','EMAIL_RECEIVER'):
        monkeypatch.delenv(key,raising=False)
    return tmp_path


def test_retry_uses_new_head_and_cannot_alias_production(isolated,monkeypatch):
    first,cycle=probe.identity()
    assert first=='project/v1/probes/123001' and cycle=='r2-cutover-probe:123:1'
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','2')
    assert probe.identity()[0]!=first
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','1000')
    with pytest.raises(ValueError):probe.identity()


@pytest.mark.parametrize('mismatch',[False,True])
def test_snapshot_checks_real_source_locale_before_freezing_copy(isolated,monkeypatch,mismatch):
    monkeypatch.setenv('SUPABASE_DB_URL','readonly-source')
    source=dict(encoding='UTF8',provider='i',locale='en-US',recorded_version='74',actual_version='74')
    target=dict(source,locale='nl-BE' if mismatch else 'en-US')
    tables={name:{} for name in ('source_bot_cycles','source_bot_items','source_bot_events')}
    monkeypatch.setattr(probe,'export_and_verify',lambda *a:dict(tables=tables,database_locale=source))
    snapshot=MagicMock();monkeypatch.setattr(probe,'snapshot_connection',lambda *a:snapshot)
    monkeypatch.setattr(probe,'database_locale',lambda *a:target)
    schema=MagicMock(return_value={});monkeypatch.setattr(probe,'schema_signature',schema)
    if mismatch:
        with pytest.raises(ValueError,match='sort contract'):probe.run('snapshot')
        schema.assert_not_called()
        assert not probe.PRIVATE.exists()
    else:
        probe.run('snapshot')
        report=json.loads(probe.REPORT.read_text())
        assert report['source_locale']==report['runner_locale']==source


@pytest.mark.parametrize('url',[
    'postgresql://postgres:secret@production.example/project_r2_verify',
    'postgresql://postgres:secret@127.0.0.1/postgres',
    'postgresql://postgres:secret@127.0.0.1/project_r2_compact_verify',
    'host=localhost hostaddr=203.0.113.1 dbname=project_r2_verify',
])
def test_bad_destination_rejected_before_connection(isolated,monkeypatch,url):
    monkeypatch.setenv('LOCAL_PROJECT_VERIFY_DB_URL',url)
    connect=MagicMock();monkeypatch.setattr(probe.psycopg2,'connect',connect)
    with pytest.raises(ValueError):probe.run('freeze-copy')
    connect.assert_not_called()


def test_source_and_delivery_credentials_never_reach_local_mutation(isolated,monkeypatch):
    monkeypatch.setenv('SUPABASE_DB_URL','private-production-dsn')
    with pytest.raises(ValueError,match='read-only snapshot'):probe.guard('freeze-copy')
    monkeypatch.delenv('SUPABASE_DB_URL')
    monkeypatch.setenv('TELEGRAM_TOKEN','private')
    with pytest.raises(ValueError,match='delivery credentials'):probe.guard('snapshot')


def test_r2_worker_requires_own_attempt_and_bound_dsn(isolated,monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    runtime=SimpleNamespace(journal=SimpleNamespace(key='project/v1/head.json'),dsn='local-app')
    monkeypatch.setattr(probe,'current_runtime',lambda:runtime)
    with pytest.raises(RuntimeError,match='isolated prepared'):probe.guard('write')
    runtime.journal.key=probe.identity()[0]+'/head.json'
    monkeypatch.setenv('SUPABASE_DB_URL','unexpected-source')
    with pytest.raises(ValueError,match='own local DSN'):probe.guard('write')
    monkeypatch.setenv('SUPABASE_DB_URL','local-app')
    assert probe.guard('write')[0]==LOCAL


def test_writable_source_fails_without_committing_canary(isolated):
    conn=MagicMock()
    with pytest.raises(ValueError,match='did not reject'):probe.require_blocked(conn)
    conn.rollback.assert_called_once();conn.commit.assert_not_called()
    conn.reset_mock()
    conn.cursor.return_value.__enter__.return_value.execute.side_effect=psycopg2.errors.ReadOnlySqlTransaction()
    probe.require_blocked(conn)
    conn.rollback.assert_called_once();conn.commit.assert_not_called()


def test_existing_databases_are_never_overwritten(isolated,monkeypatch):
    conn=MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value=[(probe.SOURCE,)]
    monkeypatch.setattr(probe.psycopg2,'connect',lambda *a,**kw:conn)
    with pytest.raises(ValueError,match='inventory differs'):probe.rename_source(LOCAL)
    assert conn.cursor.return_value.__enter__.return_value.execute.call_count==1


def test_native_return_requires_verified_recovery_before_any_connection(isolated,monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','supabase')
    probe.save(probe.REPORT,dict(namespace=probe.identity()[0],status='r2_canary_stored'))
    probe.save(probe.PRIVATE,{})
    connection=MagicMock();monkeypatch.setattr(probe.psycopg2,'connect',connection)
    with pytest.raises(ValueError,match='Verified latest R2 restart'):probe.run('native-fallback')
    connection.assert_not_called()


def test_native_return_rejects_changed_frozen_copy_before_rename(isolated,monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','supabase')
    probe.save(probe.REPORT,dict(namespace=probe.identity()[0],status='verified_r2_restart'))
    probe.save(probe.PRIVATE,dict(original_tables={'example':{'rows':1}},receipt={}))
    conn=MagicMock();monkeypatch.setattr(probe.psycopg2,'connect',lambda *a,**kw:conn)
    monkeypatch.setattr(probe,'hashes',lambda *a:{'example':{'rows':2}})
    rename=MagicMock();monkeypatch.setattr(probe,'rename_source',rename)
    with pytest.raises(ValueError,match='Frozen copied source changed'):probe.run('native-fallback')
    rename.assert_not_called();conn.commit.assert_not_called()


@pytest.mark.parametrize('values',[
    [('paused',1,1),(1,),(2,)],
    [('paused',1,1),(1,),(3,)],
    [('running',1,1)],
])
def test_canary_detects_lost_or_duplicated_business_events(isolated,monkeypatch,values):
    conn=MagicMock()
    conn.__enter__.return_value=conn
    conn.cursor.return_value.__enter__.return_value.fetchone.side_effect=values
    monkeypatch.setattr(probe,'connect',lambda:conn)
    if len(values)==3 and values[-1]==(2,):probe.require_canary('cycle')
    else:
        with pytest.raises(ValueError,match='canary'):probe.require_canary('cycle')


def test_workflow_only_exposes_source_secret_to_snapshot_and_excludes_private_state():
    root=Path(__file__).resolve().parents[1]
    workflow=yaml.load((root/'.github/workflows/project_r2_cutover_probe.yml').read_text(),Loader=yaml.BaseLoader)
    job=workflow['jobs']['verify']
    assert job['concurrency']['group']=='project-r2-writer'
    assert 'SUPABASE_DB_URL' not in job['env']
    source_steps=[s for s in job['steps'] if 'SUPABASE_DB_URL' in s.get('env',{})]
    assert {s['run'].split()[-1] for s in source_steps}=={'snapshot','locale-check'}
    for step in source_steps:
        expected="== 'true'" if step['run'].endswith('locale-check') else "!= 'true'"
        assert 'locale_only '+expected in step['if']
    for step in job['steps']:
        command=step.get('run','')
        if 'python -m maintenance.project_r2_' in command and not command.endswith('locale-check'):
            assert "locale_only != 'true'" in step['if']
    artifacts=next(s for s in job['steps'] if s.get('uses','').startswith('actions/upload-artifact'))
    assert 'private' not in artifacts['with']['path']
    assert 'TELEGRAM_TOKEN' not in json.dumps(workflow)


@pytest.mark.parametrize('bad_schema',[False,True])
def test_native_return_preserves_latest_rows_and_requires_original_schema(isolated,monkeypatch,bad_schema):
    monkeypatch.setenv('PROJECT_DB_BACKEND','supabase')
    before={'table':{'rows':1}};after={'table':{'rows':2}};schema={'columns':[['table','id']]}
    probe.save(probe.REPORT,dict(namespace=probe.identity()[0],status='verified_r2_restart',after=after,stages=[]))
    receipt={'token':'owned'}
    probe.save(probe.PRIVATE,dict(original_tables=before,original_schema=schema,receipt=receipt))
    old,native=MagicMock(),MagicMock()
    native.__enter__.return_value=native
    native.cursor.return_value.__enter__.return_value.rowcount=1
    native.cursor.return_value.__enter__.return_value.fetchone.return_value=('native fallback confirmed',)
    monkeypatch.setattr(probe.psycopg2,'connect',lambda *a,**kw:old)
    monkeypatch.setattr(probe,'connect',lambda *a,**kw:native)
    snapshot=MagicMock();monkeypatch.setattr(probe,'snapshot_connection',lambda *a:snapshot)
    expected=iter([before,after,after]);monkeypatch.setattr(probe,'hashes',lambda *a:next(expected))
    monkeypatch.setattr(probe,'schema_signature',lambda *a:{} if bad_schema else schema)
    events=[]
    monkeypatch.setattr(probe,'unfreeze',lambda conn,r,**kw:events.append(('unfreeze',conn,r)))
    monkeypatch.setattr(probe,'require_blocked',lambda conn:events.append(('blocked',conn)))
    monkeypatch.setattr(probe,'rename_source',lambda *a,**kw:events.append(('rename',kw)))
    if bad_schema:
        with pytest.raises(ValueError,match='Original public schema'):probe.run('native-fallback')
        assert not any('UPDATE' in str(call.args[0]) for call in native.cursor.return_value.__enter__.return_value.execute.call_args_list)
    else:
        probe.run('native-fallback')
        result=json.loads(probe.REPORT.read_text())
        assert result['status']=='verified_isolated_cutover_roundtrip'
        assert result['latest_r2_rows_restored_to_native'] and result['native_write_committed']
        assert result['production_acl_restore_tested'] is False
        native.commit.assert_called()
    assert events[0]==('unfreeze',old,receipt)
    assert events[1]==('rename',{'returning':True})
    assert events[2]==('blocked',native) and events[3]==('unfreeze',native,receipt)
    old.rollback.assert_called()
    old.commit.assert_not_called()


@pytest.mark.parametrize('mismatch',[False,True])
def test_locale_only_reads_metadata_and_never_copies_or_mutates(isolated,monkeypatch,mismatch):
    monkeypatch.setenv('SUPABASE_DB_URL','readonly-source')
    source=dict(encoding='UTF8',provider='i',locale='en-US',recorded_version='74',actual_version='74')
    target=dict(source,locale='nl-BE' if mismatch else 'en-US')
    snapshot=MagicMock();monkeypatch.setattr(probe,'snapshot_connection',snapshot)
    locales=iter([source,target]);monkeypatch.setattr(probe,'database_locale',lambda *a:next(locales))
    def forbidden(*a,**kw):raise AssertionError('metadata check must not mutate or copy')
    for name in ('export_and_verify','rename_source','freeze','store','connect'):
        monkeypatch.setattr(probe,name,forbidden)
    if mismatch:
        with pytest.raises(ValueError,match='sort contract'):probe.run('locale-check')
        assert not probe.LOCALE_REPORT.exists()
    else:
        probe.run('locale-check')
        report=json.loads(probe.LOCALE_REPORT.read_text())
        assert report['status']=='verified_source_locale_compatibility'
        assert report['full_roundtrip_executed'] is False
        assert report['source_modified'] is False
    assert snapshot.call_count==2
    assert not probe.PRIVATE.exists() and not probe.REPORT.exists()
