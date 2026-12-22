from unittest.mock import Mock
from pathlib import Path
import pytest
from maintenance import pipeline_alerts as alerts


def report():
    return dict(queue_warning=[42],source_status=dict(active=[dict(id=42,workflow='bot.yml')]),
                skipped=[dict(run_id=43,workflow='other.yml',attempts=3)])


def test_delivered_warnings_are_not_repeated(monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GITHUB_RUN_ID','99')
    ledger={};sender=Mock(return_value=(True,'delivered'))
    assert alerts.notify(report(),'success',ledger,sender)['sent']==2
    message=sender.call_args.args[0]
    assert 'bot.yml' in message and 'drie pogingen' in message and '/actions/runs/99' in message
    assert alerts.notify(report(),'success',ledger,sender)['status']=='no_new_alerts'
    assert sender.call_count==1


def test_unconfirmed_delivery_can_be_retried(monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GITHUB_RUN_ID','99')
    ledger={};sender=Mock(return_value=(False,'TimeoutError'))
    assert alerts.notify(report(),'success',ledger,sender)['sent']==0
    assert ledger=={}
    sender.return_value=(True,'delivered')
    assert alerts.notify(report(),'success',ledger,sender)['sent']==2


def test_failure_before_report_still_alerts_and_controller_is_deduplicated(monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GITHUB_RUN_ID','99')
    ledger={};sender=Mock(return_value=(True,'delivered'))
    assert alerts.notify({},'failure',ledger,sender)['sent']==1
    assert 'STURING GEBLOKKEERD' in sender.call_args.args[0]
    assert alerts.notify({},'failure',ledger,sender)['sent']==0


def test_missing_credentials_and_token_errors_are_sanitized(monkeypatch,capsys):
    monkeypatch.delenv('TELEGRAM_TOKEN',raising=False)
    assert alerts.send('test')==(False,'missing_credentials')
    monkeypatch.setenv('TELEGRAM_TOKEN','secret-token');monkeypatch.setenv('TELEGRAM_CHAT_ID','private-chat')
    def fail(*args,**kwargs):raise RuntimeError('https://api.telegram.org/botsecret-token/sendMessage')
    monkeypatch.setattr(alerts,'urlopen',fail)
    assert alerts.send('test')==(False,'RuntimeError')
    assert 'secret-token' not in capsys.readouterr().out


def test_no_alerts_does_not_send_and_workflow_saves_receipts_always(monkeypatch):
    sender=Mock()
    assert alerts.notify({},'success',{},sender)['status']=='no_new_alerts'
    sender.assert_not_called()
    import yaml
    workflow=yaml.load(Path('.github/workflows/pipeline_control.yml').read_text(),Loader=yaml.BaseLoader)
    steps=workflow['jobs']['control']['steps']
    telegram=next(s for s in steps if s.get('name')=='Meld blokkades via Telegram')
    assert telegram['if']=='always()'
    assert telegram['env']['TELEGRAM_TOKEN']=='${{ secrets.TELEGRAM_TOKEN }}'
    assert any(s.get('uses', '').split('@')[0] == 'actions/cache/restore' for s in steps)
    assert any(s.get('uses', '').split('@')[0] == 'actions/cache/save' and 'always()' in s['if'] for s in steps)


def test_read_only_plan_detects_old_active_run_without_dispatching():
    from maintenance.pipeline_control import plan
    from datetime import date,datetime,timezone
    row=dict(id=42,path='.github/workflows/bot.yml',head_branch='main',status='in_progress',conclusion=None,event='workflow_dispatch',created_at='2026-12-05T05:00:00Z')
    result=plan({'bot.yml':['0 5 * * *']},[row],date(2026,12,5),datetime(2026,12,5,7,tzinfo=timezone.utc))
    assert result['queue_warning']==[42] and result['dispatch']==[]
    assert any(key=='long:42' for key,_ in alerts.alerts(result,'success'))


def test_expired_slot_warning_is_deduplicated_by_source_and_slot(monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GITHUB_RUN_ID','99')
    item=dict(workflow='source.yml',slot='2026-12-17T20:00:00+00:00',status='not_started')
    ledger={};sender=Mock(return_value=(True,'delivered'))
    data=dict(expired_slots=[item])
    assert alerts.notify(data,'success',ledger,sender)['sent']==1
    assert 'Brondeadline verlopen' in sender.call_args.args[0]
    assert alerts.notify(data,'success',ledger,sender)['sent']==0
    item['slot']='2026-12-18T20:00:00+00:00'
    assert alerts.notify(data,'success',ledger,sender)['sent']==1


def test_exhausted_features_alert_even_when_controller_is_green(monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY','owner/repo');monkeypatch.setenv('GITHUB_RUN_ID','99')
    feature=dict(selection_cutoff='2026-12-21',state='exhausted',
                 reason='Featureherstelpogingen uitgeput',sources={})
    data=dict(feature_recovery=feature)
    ledger={};sender=Mock(return_value=(True,'delivered'))
    assert alerts.notify(data,'success',ledger,sender)['sent']==1
    message=sender.call_args.args[0]
    assert 'FEATUREKETEN GEBLOKKEERD voor 2026-12-21' in message
    assert 'Modellen wachten' in message
    assert alerts.notify(data,'success',ledger,sender)['sent']==0
    feature['state']='completed_unverified'
    assert alerts.notify(data,'success',ledger,sender)['sent']==0


def test_missing_sources_alert_after_collection_window_not_before(monkeypatch):
    from datetime import datetime, timezone
    clock=Mock()
    monkeypatch.setattr(alerts,'datetime',clock)
    data=dict(feature_recovery=dict(selection_cutoff='2026-12-21',state='blocked_sources',
              reason='Volledige broncyclus ontbreekt',sources=dict(missing=['bot.yml@slot'])))
    clock.now.return_value=datetime(2026,12,22,2,59,tzinfo=timezone.utc)
    assert alerts.alerts(data,'success')==[]
    clock.now.return_value=datetime(2026,12,22,3,0,tzinfo=timezone.utc)
    found=alerts.alerts(data,'success')
    assert len(found)==1 and 'Ontbrekende bronstarts: 1' in found[0][1]
