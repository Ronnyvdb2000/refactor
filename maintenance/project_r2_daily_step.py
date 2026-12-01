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
        if env.get('GITHUB_EVENT_NAME')=='schedule':arguments.append('--require-sources')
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
            operations.append(('maintenance.score_once',['a_meta']))
        return operations
    if step=='xgboost-score':
        return [('maintenance.resolve_feature_manifest',[]),('maintenance.score_once',['xgboost'])]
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
        for module,arguments in operations:
            stage=dict(module=module,status='running')
            report['stages'].append(stage)
            path.write_text(json.dumps(report,indent=2)+'\n')
            stage_started=time.monotonic()
            execute(module,arguments,runtime.dsn)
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
                        'meta','xgboost-score','xgboost-train','meta-walk','xgboost-v4','lightgbm','meta-label'))
    run(parser.parse_args().step)


if __name__=='__main__':main()
