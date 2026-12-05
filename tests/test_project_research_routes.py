"""Research results retain their own R2 head; project inputs require a runtime."""
import json
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import pytest
import yaml
from common.project_db import runtime_session
from common.project_commit import DurabilityFailure
from maintenance import project_r2_research_step as research
from maintenance import recover_sel_par as recovery

SPECS = {
    'analyse_correlaties_weeklytop': 'correlatie-analyse',
    'backtest_parameter': 'backtest', 'backtest_ml': 'comparison',
    'backtest_extra_trees': 'comparison', 'backtest_elastic_net': 'comparison',
    'backtest_europe': 'europe', 'backtest_europe_ml': 'comparison',
    'backtest_europe_horizons': 'comparison', 'factor_evaluation': 'evaluate',
    'sel_par_recovery': 'recover',
}

@pytest.mark.parametrize('name,jobid', SPECS.items())
def test_routes_are_exclusive_and_never_give_supabase_secret_to_r2(name,jobid):
    d=yaml.load((Path('.github/workflows')/(name+'.yml')).read_text(),Loader=yaml.BaseLoader)
    old=d['jobs'][jobid];r2=d['jobs'][jobid+'-r2']
    assert old['needs']==r2['needs']=='backend'
    assert old['if'].replace("'supabase'","'r2'")==r2['if']
    assert r2['env']['PROJECT_DB_BACKEND']=='r2'
    assert r2['concurrency']['group']=='project-r2-writer'
    assert 'secrets.SUPABASE_DB_URL' not in json.dumps([d.get('env',{}),r2])
    assert any(s.get('uses')=='./.github/actions/project-backend' for s in d['jobs']['backend']['steps'])
    assert old.get('strategy')==r2.get('strategy')
    assert old.get('services')==r2.get('services')
    assert '.github/workflows/'+name+'.yml' not in d['on'].get('push',{}).get('paths',[])
    if name=='sel_par_recovery':
        assert 'feature-build-manifest' not in json.dumps(r2)
        assert d['on']['push']['paths']==['config/sel_par_recovery_request.json']


def test_notifications_follow_computation_and_do_not_hide_failure(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setenv('TELEGRAM_TOKEN','test-token')
    monkeypatch.setenv('TELEGRAM_CHAT_ID','test-chat')
    calls=[]
    def execute(module,args,dsn):
        import os
        calls.append(module)
        assert dsn=='local-only'
        if module=='analyses.backtest_parameter':
            assert 'TELEGRAM_TOKEN' not in os.environ
            raise ValueError('calculation failed')
        if module=='analyses.backtest_telegram':assert os.environ['TELEGRAM_TOKEN']=='test-token'
    monkeypatch.setattr(research,'execute',execute)
    with runtime_session(SimpleNamespace(dsn='local-only')),pytest.raises(ValueError,match='calculation failed'):
        research.run('backtest-parameter')
    assert calls==['analyses.backtest_parameter','analyses.backtest_telegram','maintenance.migrate_research_tables']


def test_fatal_durability_failure_stops_notice_and_compaction(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    calls=[]
    def execute(module,*args):
        calls.append(module)
        raise DurabilityFailure('discard working database')
    monkeypatch.setattr(research,'execute',execute)
    with runtime_session(SimpleNamespace(dsn='local-only')),pytest.raises(DurabilityFailure):
        research.run('backtest-europe-horizons')
    assert calls==['analyses.backtest_europe']


def test_europe_ml_waits_for_successful_parameter_source(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    calls=[]
    def execute(module,*args):
        calls.append(module)
        if module=='analyses.backtest_europe':raise SystemExit(7)
    monkeypatch.setattr(research,'execute',execute)
    with runtime_session(SimpleNamespace(dsn='local-only')),pytest.raises(SystemExit) as exc:
        research.run('backtest-europe-horizons')
    assert exc.value.code==7
    assert calls==['analyses.backtest_europe','analyses.backtest_europe_telegram','maintenance.migrate_research_tables']


def test_research_rejects_unprepared_runtime(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    with pytest.raises(RuntimeError,match='prepared R2'):research.run('backtest-parameter')


@pytest.mark.parametrize('code',[0,7])
def test_historical_refresh_stays_in_bound_runtime_and_keeps_stage_flags(monkeypatch,code):
    from maintenance import project_r2_run
    calls=[]
    command=[sys.executable,'-m','maintenance.refresh_sel_par','--stage-only','--seed-only','--cutoff','2026-12-02']
    def execute(module,args,dsn):
        calls.append((module,args,dsn))
        raise SystemExit(code)
    monkeypatch.setattr(project_r2_run,'execute',execute)
    monkeypatch.setattr(recovery.subprocess,'run',lambda *a,**k:pytest.fail('No subprocess may lose the runtime'))
    with runtime_session(SimpleNamespace(dsn='local-only')):
        if code:
            with pytest.raises(subprocess.CalledProcessError) as exc:recovery.run_refresh(command,check=True)
            assert exc.value.returncode==code
        else:assert recovery.run_refresh(command,check=True).returncode==0
    assert calls==[(command[2],command[3:],'local-only')]


def test_historical_recovery_refuses_unprepared_r2(monkeypatch):
    monkeypatch.setattr('common.project_db.configured_backend',lambda:'r2')
    with pytest.raises(RuntimeError,match='prepared R2'):
        recovery.run_refresh([sys.executable,'-m','maintenance.refresh_sel_par'],check=True)


@pytest.mark.parametrize('prepared',[False,True])
def test_research_input_cannot_escape_prepared_r2_to_legacy_dsn(monkeypatch,prepared):
    from unittest.mock import MagicMock
    from common import research_r2
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    conn=object.__new__(research_r2.ResearchConnection)
    conn.remote=None;conn.dsn='postgresql://legacy.invalid/source';conn.kwargs={'connect_timeout':20}
    native=MagicMock()
    monkeypatch.setattr(research_r2.psycopg2,'connect',native)
    if prepared:
        with runtime_session(SimpleNamespace(dsn='local-only')):
            assert conn.source() is native.return_value
        native.assert_called_once_with('local-only',connect_timeout=20)
        native.return_value.set_session.assert_called_once_with(readonly=True)
    else:
        with pytest.raises(RuntimeError,match='prepared R2'):
            conn.source()
        native.assert_not_called()


def test_failed_readonly_setup_closes_input_connection(monkeypatch):
    from unittest.mock import MagicMock
    from common import research_r2
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    conn=object.__new__(research_r2.ResearchConnection)
    conn.remote=None;conn.dsn='unused';conn.kwargs={}
    remote=MagicMock();remote.set_session.side_effect=ValueError('readonly failed')
    monkeypatch.setattr(research_r2.psycopg2,'connect',lambda *a,**k:remote)
    with runtime_session(SimpleNamespace(dsn='local-only')),pytest.raises(ValueError):
        conn.source()
    remote.close.assert_called_once()
    assert conn.remote is None
