"""Daily workflow entrypoints sharing one prepared R2 database and writer lease."""
import argparse
import json
import os
from pathlib import Path
import time

from common.project_db import current_runtime
from maintenance.project_r2_run import execute


def parameter_arguments(env):
    arguments=[]
    for key,flag,default in (
        ('INPUT_HORIZONS','--horizons','5d,10d,20d,30d,60d'),
        ('INPUT_TOP_N','--top-n','10'), ('INPUT_MIN_IC','--min-ic','0.02'),
        ('INPUT_ROLLING','--rolling-dagen','28'),
        ('INPUT_FALLBACK','--fallback-dagen','90'),
        ('INPUT_EMBARGO','--embargo-dagen','25')):
        arguments.extend((flag,env.get(key) or default))
    for key,flag in (('INPUT_GEEN_DB','--geen-db-write'),('INPUT_GEEN_NOTIFY','--geen-notify')):
        if env.get(key)=='true':arguments.append(flag)
    return arguments


def plan(step,env):
    if step=='refresh':
        arguments=['--wait-minutes',env.get('SOURCE_WAIT') or '0']
        from maintenance.source_repair_policy import manual_partial_repair
        if not manual_partial_repair(env):arguments.append('--require-sources')
        if env.get('FORCE_REFRESH')=='true':arguments.append('--force')
        return [('maintenance.refresh_sel_par',arguments)]
    if step=='parameter':
        return [('maintenance.resolve_feature_manifest',[]),
                ('maintenance.score_once',['a_par',*parameter_arguments(env)])]
    if step=='meta':
        operations=[('maintenance.resolve_feature_manifest',[])]
        if env.get('INPUT_RETRAIN')=='true' or env.get('EVENT_SCHEDULE')=='0 22 * * 0':
            operations.append(('maintenance.run_ready',[
                'meta_models.a_meta_model_train','--alpha','1.0','--notities','auto-train']))
        if env.get('GITHUB_EVENT_NAME')!='schedule':
            arguments = ['a_meta']
            if env.get('RECOVERY_INPUT_RUN'):
                arguments.extend(('--recover-input-failure-run', env['RECOVERY_INPUT_RUN']))
            operations.append(('maintenance.score_once',arguments))
        return operations
    if step=='xgboost-score':
        arguments = ['xgboost']
        if env.get('RECOVERY_INPUT_RUN'):
            arguments.extend(('--recover-input-failure-run', env['RECOVERY_INPUT_RUN']))
        return [('maintenance.resolve_feature_manifest',[]),('maintenance.score_once',arguments)]
    if step=='xgboost-train':
        return [('maintenance.resolve_feature_manifest',[]),('maintenance.run_ready',['models.xgboostV3'])]
    if step=='meta-walk':
        return [('maintenance.resolve_feature_manifest',[]),('maintenance.run_ready',[
            'meta_models.a_meta_model','--min-train-datums',env.get('INPUT_MIN_TRAIN_DATUMS') or '10'])]
    if step in ('xgboost-v4','lightgbm'):
        module={'xgboost-v4':'models.xgboostV4','lightgbm':'models.xLightgbmV2'}[step]
        return [('maintenance.resolve_feature_manifest',[]),('maintenance.run_ready',[module])]
    if step=='meta-label':
        arguments=['meta_models.a_meta_label_classifier','--horizon',env.get('INPUT_HORIZON') or '10',
                   '--threshold',env.get('INPUT_THRESHOLD') or '3.0',
                   '--model',env.get('INPUT_MODEL') or 'logreg',
                   '--strategieen',env.get('INPUT_STRATEGIEEN') or 'bot_01kasstr',
                   '--min-train','100','--min-test','5']
        if env.get('INPUT_TRAIN_TOT'):arguments.extend(('--train-tot',env['INPUT_TRAIN_TOT']))
        for key,flag in (('INPUT_GEEN_DB','--geen-db-write'),('INPUT_GEEN_NOTIFY','--geen-notify')):
            if env.get(key)=='true':arguments.append(flag)
        return [('maintenance.resolve_feature_manifest',[]),('maintenance.run_ready',arguments)]
    if step=='parameter-correlation':
        arguments=[]
        for key,flag,default in [('INPUT_MIN_N','--min-n','50'),('INPUT_MIN_PER_DATUM','--min-per-datum','15'),
                                  ('INPUT_MIN_DAGEN','--min-dagen','10'),('INPUT_MIN_STRATEGIEEN','--min-strategieen','3')]:
            arguments.extend((flag,env.get(key) or default))
        if env.get('INPUT_USE_WHITELIST')=='true':arguments.append('--use-whitelist')
        return [('analyses.analyse_parameter_correlatie',arguments)]
    if step=='catboost':
        return [('maintenance.resolve_feature_manifest',[]),('maintenance.run_ready',[
            'models.catboostV1','--horizons',env.get('CATBOOST_HORIZONS') or '10d,30d,60d',
            '--target',env.get('CATBOOST_TARGET') or 'excess','--telegram'])]
    if step=='model-evaluation':
        operations=[('maintenance.resolve_feature_manifest',[])]
        if env.get('GITHUB_EVENT_NAME')=='push':
            operations.extend([('maintenance.run_ready',['meta_models.a_par_model','--geen-notify']),
                ('maintenance.run_ready',['meta_models.a_meta_label_classifier','--horizon','10',
                                          '--strategieen','bot_01kasstr','--geen-notify'])])
        return [*operations,('analyses.evaluate_models',['--cost-bps',env.get('COST_BPS') or '20'])]
    if step=='filter-ab':
        operations=[] if env.get('GITHUB_EVENT_NAME')=='workflow_run' else [('research.filter_ab',['sample','--limit','60'])]
        return [*operations,('research.filter_ab',['notify'])]
    if step=='backtest-diagnostic':
        return [('analyses.backtest_diagnostic',[]),('maintenance.migrate_research_tables',['compact'])]
    if step=='bridge-input':
        operations=[('maintenance.resolve_feature_manifest',[])]
        if env.get('SOURCE','par')=='par':
            arguments=['meta_models.a_par_model','--horizons',env.get('HORIZON') or '10d',
                       '--top-n',env.get('TOP_N') or '5']
            if env.get('DATE_ARG'):arguments.extend(('--datum',env['DATE_ARG']))
            arguments.extend(('--geen-db-write','--geen-notify'))
            operations.append(('maintenance.run_ready',arguments))
        return operations
    checks={'lightgbm-controlled':'models.xLightgbmV2_gecontroleerd',
            'xgboost-controlled':'models.xgboostV3_gecontroleerd',
            'compare-10d':'meta_models.vergelijk_meta_par_10d',
            'compare-horizons':'meta_models.vergelijk_meta_par_horizons',
            'compare-diagnosis':'meta_models.vergelijk_meta_par_horizons_diagnose'}
    if step in checks:
        return [('maintenance.resolve_feature_manifest',[]),('maintenance.run_ready',[checks[step]])]
    if step=='source-controller':return [('maintenance.source_bot_dispatch',[])]
    if step in ('hoogl','beurssign'):
        return [('maintenance.source_bot',[step,'--cycle',env.get('SOURCE_CYCLE_ID') or ''])]
    raise ValueError('Unknown daily R2 step')


def run(step):
    runtime=current_runtime()
    if os.getenv('PROJECT_DB_BACKEND')!='r2' or runtime is None:
        raise RuntimeError('Daily R2 steps require a prepared runtime')
    operations=plan(step,os.environ)
    path=Path('results/project_r2_daily_'+step+'.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    report=dict(step=step,backend='r2',status='running',stages=[],
                full_daily_chain_verified=False)
    started=time.monotonic()
    try:
        for index,(module,arguments) in enumerate(operations):
            stage=dict(module=module,status='running')
            report['stages'].append(stage)
            path.write_text(json.dumps(report,indent=2)+'\n')
            stage_started=time.monotonic()
            try:execute(module,arguments,runtime.dsn)
            except Exception:
                stage['status']='failed'
                # Preserve the existing !cancelled() follow-up after an ordinary
                # sample/diagnostic error. Fatal durability failures bypass this
                # handler, so no poisoned working database can send a notice.
                if step in ('filter-ab','backtest-diagnostic') and index<len(operations)-1:
                    final_module,final_arguments=operations[-1]
                    execute(final_module,final_arguments,runtime.dsn)
                raise
            stage.update(status='completed',seconds=round(time.monotonic()-stage_started,3))
        report['status']='completed'
    except BaseException as error:
        report.update(status='failed',error_type=type(error).__name__)
        raise
    finally:
        report['seconds']=round(time.monotonic()-started,3)
        path.write_text(json.dumps(report,indent=2)+'\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step',choices=('refresh','parameter','source-controller','hoogl','beurssign',
                        'meta','xgboost-score','xgboost-train','meta-walk','xgboost-v4','lightgbm','meta-label',
                        'parameter-correlation','catboost','model-evaluation','filter-ab','backtest-diagnostic','bridge-input',
                        'lightgbm-controlled','xgboost-controlled','compare-10d','compare-horizons','compare-diagnosis'))
    run(parser.parse_args().step)


if __name__=='__main__':main()
