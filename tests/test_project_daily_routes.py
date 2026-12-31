"""Daily routes preserve source/release guards and the prepared context."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from maintenance import project_r2_daily_step as daily
from common.project_db import runtime_session, current_runtime


def test_refresh_retains_schedule_source_gate_and_manual_zero_wait():
    assert daily.plan('refresh',{'GITHUB_EVENT_NAME':'schedule','FORCE_REFRESH':'true'}) == [
        ('maintenance.refresh_sel_par',['--wait-minutes','0','--require-sources','--force'])]
    assert daily.plan('refresh',{'SOURCE_WAIT':'120'}) == [
        ('maintenance.refresh_sel_par',['--wait-minutes','120','--require-sources'])]
    assert daily.plan('refresh',{'GITHUB_EVENT_NAME':'workflow_dispatch','ALLOW_PARTIAL_SOURCE_REPAIR':'true'}) == [
        ('maintenance.refresh_sel_par',['--wait-minutes','0'])]


def test_parameter_failure_stops_before_scoring_and_records_failed_stage(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    calls=[]
    runtime=SimpleNamespace(dsn='local-only')
    def fail(module,arguments,dsn):
        assert current_runtime() is runtime
        assert dsn=='local-only'
        calls.append(module)
        raise ValueError('Input not released')
    monkeypatch.setattr(daily,'execute',fail)
    with runtime_session(runtime),pytest.raises(ValueError,match='not released'):
        daily.run('parameter')
    assert calls==['maintenance.resolve_feature_manifest']
    report=json.loads(Path('results/project_r2_daily_parameter.json').read_text())
    assert report['status']=='failed'
    assert report['full_daily_chain_verified'] is False


def test_parameter_resolves_and_scores_inside_same_prepared_runtime(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setenv('INPUT_GEEN_NOTIFY','true')
    monkeypatch.setenv('INPUT_TOP_N','7')
    runtime=SimpleNamespace(dsn='local-only')
    calls=[]
    def execute(module,arguments,dsn):
        assert current_runtime() is runtime
        assert dsn=='local-only'
        calls.append((module,arguments))
    monkeypatch.setattr(daily,'execute',execute)
    with runtime_session(runtime):daily.run('parameter')
    assert calls[0]==('maintenance.resolve_feature_manifest',[])
    assert calls[1][0]=='maintenance.score_once'
    assert calls[1][1]==['a_par','--horizons','5d,10d,20d,30d,60d','--top-n','7',
                        '--min-ic','0.02','--rolling-dagen','28','--fallback-dagen','90',
                        '--embargo-dagen','25','--geen-notify']
    report=json.loads(Path('results/project_r2_daily_parameter.json').read_text())
    assert report['status']=='completed'
    assert [s['status'] for s in report['stages']]==['completed','completed']


def test_daily_worker_rejects_unprepared_r2_before_application(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setattr(daily,'execute',lambda *a:pytest.fail('Application must not run'))
    with pytest.raises(RuntimeError,match='prepared runtime'):daily.run('parameter')


@pytest.mark.parametrize('filename,job',[
    ('refresh_sel_par.yml','refresh'),
    ('a__parameter_model_production.yml','run-par-model'),
    ('run_01hoogl_full.yml','bot-01hoogl-full'),
    ('run_01beurssignfull.yml','bot-01beurssig-full'),
    ('source_bot_controller.yml','resume')])
def test_production_routes_are_exclusive_and_r2_never_receives_supabase_secret(filename,job):
    data=yaml.load((Path('.github/workflows')/filename).read_text(),Loader=yaml.BaseLoader)
    jobs=data['jobs']
    assert jobs[job]['needs']=='backend'
    expected='false' if filename=='run_01hoogl_full.yml' else "needs.backend.outputs.backend == 'supabase'"
    assert jobs[job]['if']==expected
    r2=jobs[job+'-r2']
    assert r2['if']=="needs.backend.outputs.backend == 'r2'"
    assert r2['needs']==({'refresh_sel_par.yml':['backend','source-preflight','prepare-r2'],
                           'run_01beurssignfull.yml':['backend','prepare-quotes']}.get(filename,'backend'))
    assert r2['concurrency']['group']=='project-r2-writer'
    assert r2['env']['PROJECT_DB_BACKEND']=='r2'
    assert 'SUPABASE_DB_URL' not in json.dumps(r2)
    assert any(step.get('uses')=='./.github/actions/project-backend' for step in jobs['backend']['steps'])
    if filename=='refresh_sel_par.yml':
        artifacts=[step for step in r2['steps'] if step.get('with',{}).get('name')=='feature-build-manifest']
        assert len(artifacts)==1
        assert 'if' not in artifacts[0] # A failed refresh must never publish an input manifest.
        assert artifacts[0]['with']['if-no-files-found']=='error'
    if filename.startswith('run_01'):
        assert r2['permissions']['actions']=='write'


def test_backend_selector_rejects_probes_for_production():
    text=Path('.github/actions/project-backend/action.yml').read_text()
    assert 'production=True' in text


def test_all_database_source_workflows_have_exclusive_r2_routes_and_preserve_timing_conditions():
    from maintenance.refresh_sel_par import sources
    for filename in sources():
        workflow=yaml.load((Path('.github/workflows')/filename).read_text(),Loader=yaml.BaseLoader)
        jobs=workflow['jobs']
        for name,job in jobs.items():
            if name=='backend' or name.endswith('-r2') or job.get('if')=='false':continue
            if 'secrets.SUPABASE_DB_URL' not in json.dumps(job):continue
            r2=jobs[name+'-r2']
            assert job['needs']=='backend'
            expected=['backend','prepare-source-r2'] if filename in ('run_01hoogl.yml','run_01beurssign.yml','run_00mrORB.yml','run_00cs.yml') else 'backend'
            if filename in ('run_00vcp.yml','run_00mrEOD.yml','run_00db.yml','run_00ultxxxV2.yml','run_00ms.yml','run_01marktsent.yml','run_01volatieledipscan.yml','run_00oshaughnessy.yml','run_01beurssignfull.yml') or (filename=='run_00supervar.yml' and name=='bot-00super-na'):
                expected=['backend','prepare-quotes']
                assert jobs['prepare-quotes']['needs']=='backend'
                assert jobs['prepare-quotes']['if']==r2['if']
            if filename=='run_01cointr.yml':
                expected=['backend','prepare-quotes']
                assert jobs['prepare-quotes']['needs']=='backend'
                assert jobs['prepare-quotes']['if']=="needs.backend.outputs.backend == 'r2' && inputs.mode != 'backtest'"
            if filename=='run_01beurssign.yml':
                assert jobs['prepare-source-r2']['needs']==['backend','prepare-quotes']
                assert jobs['prepare-quotes']['if']==r2['if']
            assert r2['needs']==expected
            assert "needs.backend.outputs.backend == 'supabase'" in job['if']
            assert "needs.backend.outputs.backend == 'r2'" in r2['if']
            assert r2['concurrency']['group']=='project-r2-writer'
            assert 'secrets.SUPABASE_DB_URL' not in json.dumps([workflow.get('env',{}),r2])
            assert r2['env']['PROJECT_DB_BACKEND']=='r2'
            # Original market-region timing must remain identical on both routes.
            if filename=='run_01cointr.yml':
                assert "!cancelled()" in r2['if']
                assert "inputs.mode == 'backtest' && needs.prepare-quotes.result == 'skipped'" in r2['if']
                assert "inputs.mode != 'backtest' && needs.prepare-quotes.result == 'success'" in r2['if']
            else:
                assert job['if'].replace("'supabase'","'r2'")==r2['if']


def test_module_action_executes_arguments_as_data_and_always_stops_local_server():
    data=yaml.load(Path('.github/actions/project-r2-module/action.yml').read_text(),Loader=yaml.BaseLoader)
    worker=next(s for s in data['runs']['steps'] if 'maintenance.project_r2_run' in s.get('run',''))
    assert '--module "$PROJECT_MODULE" --argv-json "$PROJECT_MODULE_ARGUMENTS"' in worker['run']
    assert worker['env']['PROJECT_MODULE']=='${{ inputs.module }}'
    stop=next(step for step in data['runs']['steps'] if step.get('name')=='Stop disposable PostgreSQL')
    assert stop['if']=='always()'


def test_meta_scheduled_training_and_manual_scoring_match_original_contract():
    resolver=('maintenance.resolve_feature_manifest',[])
    train=('maintenance.run_ready',['meta_models.a_meta_model_train','--alpha','1.0','--notities','auto-train'])
    assert daily.plan('meta',{'GITHUB_EVENT_NAME':'schedule','EVENT_SCHEDULE':'0 22 * * 0'})==[resolver,train]
    assert daily.plan('meta',{'GITHUB_EVENT_NAME':'workflow_dispatch','INPUT_RETRAIN':'true'})==[
        resolver,train,('maintenance.score_once',['a_meta'])]
    assert daily.plan('meta',{'GITHUB_EVENT_NAME':'workflow_run'})==[
        resolver,('maintenance.score_once',['a_meta'])]
    assert daily.plan('xgboost-score',{})==[resolver,('maintenance.score_once',['xgboost'])]
    assert daily.plan('xgboost-train',{})==[resolver,('maintenance.run_ready',['models.xgboostV3'])]


def test_model_routes_keep_source_trust_and_model_archive_guards():
    for filename,name in [('a__meta_model_production.yml','run'),('score_xgboost.yml','score-selecties'),
                          ('run_02xgboostV3.yml','train-and-update'),('a_meta_model.yml','run'),
                          ('run_02xgboostV4.yml','train-xgboostv4'),('run_02XLightGBM V2 Trading.yml','run-lightgbm')]:
        data=yaml.load((Path('.github/workflows')/filename).read_text(),Loader=yaml.BaseLoader)
        r2=data['jobs'][name+'-r2']
        assert data['jobs'][name]['needs']==r2['needs']=='backend'
        assert r2['concurrency']['group']=='project-r2-writer'
        assert 'SUPABASE_DB_URL' not in json.dumps(r2)
        assert sum(step.get('uses')=='./.github/actions/project-r2-module' for step in r2['steps'])==1
        if filename in ('a__meta_model_production.yml','score_xgboost.yml'):
            assert "conclusion == 'success'" in data['jobs']['backend']['if']
            assert 'head_repository.full_name == github.repository' in data['jobs']['backend']['if']
        if filename=='score_xgboost.yml':
            assert r2['env']['ML_ARCHIVE_REQUIRED']=='1'
            assert r2['env']['TOP_N']=='10'
            assert r2['env']['LOOKBACK_DAGEN']=='3'


def test_generated_r2_timeouts_are_numbers_in_workflow_schema():
    for path in Path('.github/workflows').glob('*.yml'):
        data=yaml.safe_load(path.read_text())
        for name,job in (data.get('jobs') or {}).items():
            if not name.endswith('-r2'):continue
            for value in [job,*job.get('steps',[])]:
                if 'timeout-minutes' in value:
                    timeout=value['timeout-minutes']
                    assert isinstance(timeout,int) or (isinstance(timeout,str) and '${{' in timeout),str(path)


def test_meta_label_arguments_preserve_optional_oos_and_notification_controls():
    resolver,run=daily.plan('meta-label',dict(INPUT_HORIZON='20',INPUT_THRESHOLD='2.5',
        INPUT_MODEL='xgb',INPUT_STRATEGIEEN='bot_A,bot_B',INPUT_TRAIN_TOT='2026-10-01',
        INPUT_GEEN_DB='true',INPUT_GEEN_NOTIFY='true'))
    assert resolver==('maintenance.resolve_feature_manifest',[])
    assert run==('maintenance.run_ready',['meta_models.a_meta_label_classifier','--horizon','20',
        '--threshold','2.5','--model','xgb','--strategieen','bot_A,bot_B',
        '--min-train','100','--min-test','5','--train-tot','2026-10-01',
        '--geen-db-write','--geen-notify'])


def test_every_automatic_database_workflow_has_a_guarded_r2_counterpart():
    for path in Path('.github/workflows').glob('*.yml'):
        workflow=yaml.load(path.read_text(),Loader=yaml.BaseLoader)
        triggers=workflow.get('on') or {}
        if not (triggers.get('schedule') or triggers.get('workflow_run')):continue
        jobs=workflow.get('jobs') or {}
        for name,job in jobs.items():
            if name=='backend' or name.endswith('-r2') or job.get('if','').strip() in ('false','${{ false }}'):continue
            if 'secrets.SUPABASE_DB_URL' not in json.dumps(job):continue
            r2=jobs[name+'-r2']
            assert job['needs']=='backend',str(path)
            expected_needs={
                'refresh_sel_par.yml':['backend','source-preflight','prepare-r2'],
                'run__filtertickersmungerV2.yml':['backend','prepare-r2'],
                'a_trade_combi.yml':['backend','prepare-combi-r2'],
                'tradingagentsbridge.yml':['backend','prepare-bridge-r2'],
            }.get(path.name,'backend')
            assert r2['needs']==expected_needs,str(path)
            assert "needs.backend.outputs.backend == 'supabase'" in job['if']
            assert r2['if']==job['if'].replace("'supabase'","'r2'")
            protected = r2
            if path.name == 'tradingagentsbridge.yml':
                protected = jobs['prepare-bridge-r2']
                assert protected['needs'] == 'backend'
                assert protected['if'] == r2['if']
                assert 'concurrency' not in r2
            assert protected['concurrency']['group']=='project-r2-writer'
            assert 'secrets.SUPABASE_DB_URL' not in json.dumps([workflow.get('env',{}),r2,protected])


def test_remaining_model_controls_keep_flags_and_input_gates():
    assert daily.plan('catboost',dict(CATBOOST_HORIZONS='30d',CATBOOST_TARGET='abs'))==[
        ('maintenance.resolve_feature_manifest',[]),
        ('maintenance.run_ready',['models.catboostV1','--horizons','30d','--target','abs','--telegram'])]
    assert daily.plan('model-evaluation',dict(GITHUB_EVENT_NAME='workflow_run',COST_BPS='35'))==[
        ('maintenance.resolve_feature_manifest',[]),('analyses.evaluate_models',['--cost-bps','35'])]
    push=daily.plan('model-evaluation',dict(GITHUB_EVENT_NAME='push'))
    assert push[0]==('maintenance.resolve_feature_manifest',[])
    assert [stage[0] for stage in push[1:]]==['maintenance.run_ready','maintenance.run_ready','analyses.evaluate_models']
    assert '--geen-notify' in push[1][1] and '--geen-notify' in push[2][1]
    assert daily.plan('bridge-input',dict(SOURCE='vcp'))==[('maintenance.resolve_feature_manifest',[])]
    assert daily.plan('bridge-input',dict(SOURCE='par',HORIZON='20d',TOP_N='3',DATE_ARG='2026-11-30'))[-1]==(
        'maintenance.run_ready',['meta_models.a_par_model','--horizons','20d','--top-n','3',
                                 '--datum','2026-11-30','--geen-db-write','--geen-notify'])


@pytest.mark.parametrize('fatal',[False,True])
def test_filter_followup_preserves_ordinary_error_notice_but_never_uses_poisoned_runtime(monkeypatch,tmp_path,fatal):
    from common.project_commit import DurabilityFailure
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setenv('GITHUB_EVENT_NAME','workflow_dispatch')
    calls=[]
    error=DurabilityFailure('unconfirmed') if fatal else ValueError('ordinary failure')
    def execute(module,arguments,dsn):
        calls.append(arguments[0])
        if arguments[0]=='sample':raise error
    monkeypatch.setattr(daily,'execute',execute)
    with runtime_session(SimpleNamespace(dsn='local-only')),pytest.raises(type(error)):
        daily.run('filter-ab')
    assert calls==(['sample'] if fatal else ['sample','notify'])


def test_manual_model_checks_require_the_same_live_release_inside_one_runtime():
    modules={'lightgbm-controlled':'models.xLightgbmV2_gecontroleerd',
             'xgboost-controlled':'models.xgboostV3_gecontroleerd',
             'compare-10d':'meta_models.vergelijk_meta_par_10d',
             'compare-horizons':'meta_models.vergelijk_meta_par_horizons',
             'compare-diagnosis':'meta_models.vergelijk_meta_par_horizons_diagnose'}
    for name,module in modules.items():
        assert daily.plan(name,{})==[('maintenance.resolve_feature_manifest',[]),('maintenance.run_ready',[module])]


def test_every_explicit_project_postgres_setup_has_always_cleanup():
    paths = list(Path('.github/workflows').glob('*.yml'))
    paths += [Path('.github/actions/project-r2-module/action.yml')]
    for path in paths:
        data = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        groups = [job.get('steps', []) for job in data.get('jobs', {}).values()]
        if 'runs' in data:
            groups.append(data['runs']['steps'])
        for steps in groups:
            for index, step in enumerate(steps):
                if step.get('uses') != './.github/actions/project-postgres':
                    continue
                cleanups = [s for s in steps[index+1:]
                            if s.get('uses') == './.github/actions/project-postgres-stop']
                assert cleanups, str(path)
                assert cleanups[0]['if'].startswith('always()'), str(path)


@pytest.mark.parametrize('cluster,stop_exit,expected', [
    ('unset', 0, 0), ('not_started', 0, 0), ('running', 0, 0), ('running', 7, 7),
])
def test_postgres_cleanup_skips_unstarted_clusters_and_propagates_stop_failure(
        tmp_path, cluster, stop_exit, expected):
    import os
    import subprocess
    action = yaml.load(Path('.github/actions/project-postgres-stop/action.yml').read_text(),
                       Loader=yaml.BaseLoader)
    script = action['runs']['steps'][0]['run']
    # Model sudo's existence check and stop command without touching a real server.
    sudo = tmp_path / 'sudo'
    sudo.write_text('''#!/bin/bash
if [ "$1" = test ]; then
  shift
  exec /usr/bin/test "$@"
fi
printf '%s\\n' "$@" > "$STOP_CALLS"
exit "$STOP_EXIT"
''')
    sudo.chmod(0o755)
    data = tmp_path / 'cluster with spaces'
    calls = tmp_path / 'stop_calls'
    env = dict(os.environ, PATH=str(tmp_path)+':'+os.environ['PATH'],
               STOP_CALLS=str(calls), STOP_EXIT=str(stop_exit))
    env.pop('PROJECT_PG_DATA', None)
    if cluster != 'unset':
        data.mkdir()
        env['PROJECT_PG_DATA'] = str(data)
    if cluster == 'running':
        (data / 'postmaster.pid').write_text('123\n')
    result = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', script], env=env,
                            capture_output=True, text=True)
    assert result.returncode == expected, result.stderr
    if cluster == 'running':
        assert calls.read_text().splitlines() == [
            '-u', 'postgres', '/usr/lib/postgresql/17/bin/pg_ctl',
            '-D', str(data), '-m', 'immediate', '-w', 'stop']
    else:
        assert not calls.exists()
