import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from maintenance import project_r2_source_probe as probe


def setup(monkeypatch,tmp_path,mode):
    monkeypatch.chdir(tmp_path)
    request=tmp_path/'request.json';request.write_text(json.dumps({'mode':'verify'}))
    report=tmp_path/'report.json';report.write_text(json.dumps({'status':'snapshot_verified'}))
    monkeypatch.setattr(probe,'REQUEST',request);monkeypatch.setattr(probe,'REPORT',report)
    monkeypatch.setenv('GITHUB_RUN_ID','123')
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setattr('sys.argv',['source-probe',mode])
    monkeypatch.setattr(probe,'current_runtime',lambda:SimpleNamespace(
        journal=SimpleNamespace(key='project/v1/probes/123/head.json')))
    for key in ('EMAIL_USER','EMAIL_PASS','EMAIL_RECEIVER','TELEGRAM_TOKEN','TELEGRAM_CHAT_ID'):
        monkeypatch.delenv(key,raising=False)
    return report


def test_source_probe_refuses_production_namespace_before_database(monkeypatch,tmp_path):
    setup(monkeypatch,tmp_path,'write')
    monkeypatch.setattr(probe,'current_runtime',lambda:SimpleNamespace(
        journal=SimpleNamespace(key='project/v1/head.json')))
    monkeypatch.setattr(probe,'state',lambda:pytest.fail('Production namespace must not read or write'))
    with pytest.raises(RuntimeError,match='isolated prepared'):probe.main()


def test_source_probe_refuses_delivery_credentials(monkeypatch,tmp_path):
    setup(monkeypatch,tmp_path,'write')
    monkeypatch.setenv('TELEGRAM_TOKEN','must-not-use')
    monkeypatch.setattr(probe,'state',lambda:pytest.fail('Credentials must stop execution'))
    with pytest.raises(ValueError,match='delivery credentials'):probe.main()


def test_actual_entrypoint_is_called_with_delivery_disabled_and_restored_state_checked(monkeypatch,tmp_path):
    from strats import bot_00vcp as vcp
    path=setup(monkeypatch,tmp_path,'write')
    states=[{'sel_par':'unchanged','selecties':'before'},{'sel_par':'unchanged','selecties':'after'}]
    monkeypatch.setattr(probe,'state',Mock(side_effect=states))
    def run(*,notify):
        assert notify is False
        (tmp_path/'vcp_signals.json').write_text(json.dumps({'notifications_enabled':False,
            'complete':False,'coverage':{'requested':10,'analysed':9},'database':{'saved':1,'requested':1}}))
    monkeypatch.setattr(vcp,'run_live_engine',run)
    probe.main()
    r=json.loads(path.read_text())
    assert r['status']=='source_stored_waiting_restart'
    assert r['source_result']['complete'] is False  # Partial input is never relabelled complete.
    monkeypatch.setattr('sys.argv',['source-probe','verify'])
    monkeypatch.setattr(probe,'state',lambda:states[1])
    probe.main()
    assert json.loads(path.read_text())['status']=='verified_isolated_source_execution'


def test_restore_mismatch_is_a_failure(monkeypatch,tmp_path):
    path=setup(monkeypatch,tmp_path,'verify')
    path.write_text(json.dumps({'status':'source_stored_waiting_restart','after':{'selecties':'expected'}}))
    monkeypatch.setattr(probe,'state',lambda:{'selecties':'changed'})
    with pytest.raises(RuntimeError,match='redacted report'):probe.main()
    assert json.loads(path.read_text())['status']=='failed'
