import json
import sys
from types import SimpleNamespace

import pytest
from maintenance import project_r2_paper_probe as probe


def test_probe_cannot_use_unprepared_or_production_runtime(monkeypatch):
    import common.project_db as database
    monkeypatch.setenv('GITHUB_RUN_ID','123')
    monkeypatch.setattr(database,'current_runtime',lambda:None)
    with pytest.raises(RuntimeError,match='isolated prepared'):probe.worker('write')
    monkeypatch.setattr(database,'current_runtime',lambda:SimpleNamespace(journal=SimpleNamespace(key='project/v1/head.json')))
    with pytest.raises(RuntimeError,match='isolated prepared'):probe.worker('verify')


def test_notice_probe_uses_explicit_capture_transport_and_closes_connection(monkeypatch):
    closed=[]
    monkeypatch.setattr(probe,'connect',lambda:SimpleNamespace(close=lambda:closed.append(True)))
    def notify(connection,token,chat_id,sender):
        assert token=='isolated-no-transport' and chat_id=='isolated-no-chat'
        assert sender('financial message must stay local',token,chat_id)==('sent','1')
        return 1
    monkeypatch.setitem(sys.modules,'analyses.paper_telegram',SimpleNamespace(notify=notify))
    assert probe.notifications()==1
    assert closed==[True]


def test_restart_probe_requires_completed_write_and_reports_failure(monkeypatch,tmp_path):
    import common.project_db as database
    monkeypatch.setenv('GITHUB_RUN_ID','123')
    runtime=SimpleNamespace(journal=SimpleNamespace(key='project/v1/probes/123/head.json'))
    monkeypatch.setattr(database,'current_runtime',lambda:runtime)
    report=tmp_path/'paper.json'
    report.write_text(json.dumps(dict(status='snapshot_verified',production_acceptance=False,stages=[])))
    monkeypatch.setattr(probe,'REPORT',report)
    with pytest.raises(ValueError,match='successful stored paper cycle'):probe.worker('verify')
    result=json.loads(report.read_text())
    assert result['status']=='failed' and result['failed_stage']=='restart_state'
    assert result['production_acceptance'] is False
