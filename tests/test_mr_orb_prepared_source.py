"""MR ORB scans never hold the writer or acknowledge uncommitted selections."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from maintenance import project_r2_source_live as source
from maintenance import project_r2_mr_orb_source as adapter
from common import project_db, db_logger


@pytest.fixture
def scan(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for key, value in dict(PROJECT_DB_BACKEND='r2',GITHUB_SHA='code',GITHUB_RUN_ID='42',GITHUB_RUN_ATTEMPT='1',CSV_EXPORT_ENABLED='0').items():
        monkeypatch.setenv(key,value)
    monkeypatch.setattr(source,'require_backend',lambda:None)
    monkeypatch.setattr(adapter.engine,'today_str',lambda:datetime.now(timezone.utc).date().isoformat())
    monkeypatch.setattr(source,'PATH',tmp_path/'prepared-source/result.json')
    monkeypatch.setattr(source,'RECEIPT',tmp_path/'published.json')
    monkeypatch.setattr(source,'CONFLICT',tmp_path/'conflict.json')
    monkeypatch.setattr(adapter.engine,'ORB_EXCHANGES',{'X':'x'})
    monkeypatch.setattr(adapter.engine,'load_tickers_from_file',lambda path:['SAFE'])
    monkeypatch.setattr(project_db,'current_runtime',lambda:None)
    monkeypatch.setattr(project_db,'connect',lambda **kw:pytest.fail('No database during preparation'))
    monkeypatch.setattr(adapter.engine,'log_selectie',lambda **kw:pytest.fail('No live storage during preparation'))
    mail=MagicMock(return_value=True)
    monkeypatch.setattr(adapter.engine,'send_email',mail)
    monkeypatch.setattr(adapter.engine,'send_telegram',lambda *a,**kw:pytest.fail('No added Telegram delivery'))
    monkeypatch.delenv('TELEGRAM_TOKEN',raising=False)
    def generate(tickers, exchange, diagnostics, cache, asof):
        diagnostics['SAFE']=('ok','analyzed')
        return [adapter.engine.ORBSignaal('SAFE',12.,10.,2.,True,12.5,10.,16.,1.5,exchange)]
    generator=MagicMock(side_effect=generate)
    monkeypatch.setattr(adapter.engine,'generate_orb_signals',generator)
    return mail, generator


def test_scan_publish_and_report_are_separate_and_require_durable_receipt(scan,monkeypatch):
    mail,generator=scan
    source.prepare('mr-orb')
    mail.assert_not_called()
    prepared=json.loads(source.PATH.read_text())
    assert prepared['payload']['scan_report']['database']['saved']==0
    assert prepared['payload']['scan_report']['publication_status']=='prepared_not_published'
    with pytest.raises(FileNotFoundError):source.notify('mr-orb')
    mail.assert_not_called()
    conn=MagicMock();conn.__enter__.return_value=conn
    cursor=conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value=[]
    monkeypatch.setattr(project_db,'connect',lambda **kw:conn)
    monkeypatch.setattr(project_db,'current_runtime',lambda:object())
    write=MagicMock(return_value=True);monkeypatch.setattr(db_logger,'_write_selectie',write)
    source.publish('mr-orb')
    write.assert_called_once()
    generator.assert_called_once()
    mail.assert_not_called()
    source.notify('mr-orb')
    mail.assert_called_once()
    report=json.loads(Path('mr_orb_scan.json').read_text())
    assert report['publication_status']=='published'
    assert report['database']==dict(saved=1,requested=1,inserted_or_repaired=1,
                                    retained=0,changed_observations_retained=0)
    assert 'eerste waarneming' in mail.call_args.args[1]
    assert report['publication_receipt']['sha256']==prepared['sha256']


def test_scan_error_is_preserved_in_prepared_report(scan,monkeypatch):
    def bad(tickers, exchange, diagnostics, cache, asof):
        diagnostics['SAFE']=('error','provider failed')
        return []
    monkeypatch.setattr(adapter.engine,'generate_orb_signals',bad)
    source.prepare('mr-orb')
    payload=json.loads(source.PATH.read_text())['payload']
    assert payload['scan_complete'] is False
    assert payload['scan_error']
    assert payload['scan_report']['coverage']['error']==1
    scan[0].assert_not_called()


def test_expired_intraday_preparation_is_rejected(scan):
    source.prepare('mr-orb')
    envelope=json.loads(source.PATH.read_text())
    now=datetime.now(timezone.utc).replace(hour=12,minute=0,second=0,microsecond=0)
    payload=envelope['payload']
    payload.update(day=str(now.date()),started_at=now.isoformat(),completed_at=now.isoformat())
    envelope['sha256']=source.digest(payload)
    with pytest.raises(ValueError,match='expired'):
        source.validate(envelope,'mr-orb',adapter,now+timedelta(minutes=91))


def test_workflow_only_publication_holds_writer_and_no_automatic_replay():
    root=Path(__file__).resolve().parents[1]
    workflow=yaml.load((root/'.github/workflows/run_00mrORB.yml').read_text(),Loader=yaml.BaseLoader)
    jobs=workflow['jobs']
    prepare=jobs['prepare-source-r2'];writer=jobs['bot-00mr-orb-r2'];report=jobs['report-source-r2']
    assert prepare['concurrency']['group']=='refactor-yahoo-timed'
    assert writer['concurrency']['group']=='project-r2-writer'
    assert writer['needs']==['backend','prepare-source-r2']
    assert report['needs']=='bot-00mr-orb-r2' and 'concurrency' not in report
    assert not any('R2_' in key or 'EMAIL_' in key for key in prepare['env'])
    assert not any('EMAIL_' in key for key in writer['env'])
    assert 'TELEGRAM_TOKEN' not in report['env']
    from maintenance.pipeline_control import PREPARED_SOURCE_WORKFLOWS
    assert 'run_00mrORB.yml' in PREPARED_SOURCE_WORKFLOWS


def test_changed_intraday_observation_uses_core_insert_once_and_reports_retention(scan,monkeypatch):
    mail,_=scan
    source.prepare('mr-orb')
    conn=MagicMock();conn.__enter__.return_value=conn
    cursor=conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value=[(True,)]
    monkeypatch.setattr(project_db,'connect',lambda **kw:conn)
    monkeypatch.setattr(project_db,'current_runtime',lambda:object())
    write=MagicMock(return_value=False);monkeypatch.setattr(db_logger,'_write_selectie',write)
    source.publish('mr-orb')
    write.assert_called_once()
    receipt=json.loads(source.RECEIPT.read_text())
    assert receipt['rows_written']==0 and receipt['rows_retained']==1
    assert receipt['changed_observations_retained']==1
    assert not source.CONFLICT.exists()
    source.notify('mr-orb')
    body=mail.call_args.args[1]
    assert 'Nieuw/hersteld: 0' in body and 'dagselecties behouden: 1' in body
    assert 'niet vervangen' in body
