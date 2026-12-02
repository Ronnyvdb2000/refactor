import json
from types import SimpleNamespace
import pytest
from maintenance import project_r2_label_probe as probe


def test_explicit_resume_keeps_verified_isolated_namespace_and_bounded_budget():
    assert probe.settings(dict(resume_namespace='project/v1/probes/123',max_tickers=2000,budget_minutes=150),'456') == ('project/v1/probes/123',2000,150)
    assert probe.settings({},'456')==('project/v1/probes/456',20,5)


@pytest.mark.parametrize('repair_request',[
    dict(resume_namespace='project/v1'),dict(resume_namespace='project/v1/probes/not-a-run'),
    dict(max_tickers=2001),dict(max_tickers=True),dict(budget_minutes=151),dict(budget_minutes=0)])
def test_invalid_namespace_or_unbounded_work_is_rejected(repair_request):
    with pytest.raises(ValueError):probe.settings(repair_request,'123')


def test_wrong_runtime_is_rejected_before_connection(monkeypatch,tmp_path):
    request=tmp_path/'request.json';request.write_text(json.dumps(dict(mode='verify',resume_namespace='project/v1/probes/123')))
    monkeypatch.setattr(probe,'REQUEST',request)
    monkeypatch.setenv('GITHUB_RUN_ID','456')
    monkeypatch.setattr('sys.argv',['label-probe','write'])
    monkeypatch.setattr(probe,'current_runtime',lambda:SimpleNamespace(journal=SimpleNamespace(key='project/v1/head.json')))
    monkeypatch.setattr(probe,'connect',lambda:pytest.fail('Production runtime must never reach an application connection'))
    with pytest.raises(RuntimeError,match='isolated prepared'):probe.main()


def test_resume_fingerprint_mismatch_stops_before_provider_calls(monkeypatch,tmp_path):
    import maintenance.sel_par_direct as direct
    request=tmp_path/'request.json';request.write_text(json.dumps(dict(mode='verify',expected_before_sha256='expected')))
    report=tmp_path/'report.json';report.write_text(json.dumps(dict(status='snapshot_verified')))
    monkeypatch.setattr(probe,'REQUEST',request);monkeypatch.setattr(probe,'REPORT',report)
    monkeypatch.setenv('GITHUB_RUN_ID','123');monkeypatch.setattr('sys.argv',['label-probe','write'])
    monkeypatch.setattr(probe,'current_runtime',lambda:SimpleNamespace(journal=SimpleNamespace(key='project/v1/probes/123/head.json')))
    monkeypatch.setattr(probe,'connect',lambda:SimpleNamespace(commit=lambda:None,close=lambda:None))
    monkeypatch.setattr(probe,'state',lambda conn:dict(fingerprint=dict(sha256='different')))
    monkeypatch.setattr(direct,'enrich',lambda *a,**kw:pytest.fail('A changed resume baseline must not call the provider'))
    with pytest.raises(RuntimeError,match='redacted report'):probe.main()
    result=json.loads(report.read_text());assert result['status']=='failed' and result['error_type']=='ValueError'


def test_existing_repair_is_checked_and_recovered_without_provider_calls(monkeypatch, tmp_path):
    import maintenance.sel_par_direct as direct
    from common import project_candidate_equivalence as candidate
    request = tmp_path/'request.json'
    request.write_text(json.dumps(dict(mode='verify', operation='verify_existing',
        expected_before_sha256='saved', previous_repair_run='123', include_candidates=True)))
    report = tmp_path/'report.json'
    report.write_text(json.dumps(dict(status='snapshot_verified')))
    monkeypatch.setattr(probe,'REQUEST',request)
    monkeypatch.setattr(probe,'REPORT',report)
    monkeypatch.setattr(probe,'FROZEN',tmp_path/'frozen.pkl')
    monkeypatch.setenv('GITHUB_RUN_ID','456')
    monkeypatch.setattr(probe,'current_runtime',lambda:SimpleNamespace(
        journal=SimpleNamespace(key='project/v1/probes/456/head.json')))
    monkeypatch.setattr(probe,'connect',lambda:SimpleNamespace(
        commit=lambda:None, close=lambda:None, set_session=lambda **kw:None))
    monkeypatch.setattr(probe,'state',lambda conn:dict(fingerprint=dict(sha256='saved')))
    monkeypatch.setattr(direct,'enrich',lambda *a,**kw:pytest.fail('Stored repair must not refetch prices'))
    monkeypatch.setattr(candidate.CandidateObserver,'__call__',lambda self,conn:dict(frozen='scores'))
    monkeypatch.setattr('sys.argv',['label-probe','write'])
    probe.main()
    result=json.loads(report.read_text())
    assert result['status']=='label_repair_stored_waiting_restart'
    assert result['provider_calls_skipped'] is True
    assert result['observations']==dict(frozen='scores')
    monkeypatch.setattr('sys.argv',['label-probe','verify'])
    probe.main()
    assert json.loads(report.read_text())['status']=='verified_isolated_label_repair'
