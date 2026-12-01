"""Exercise real refresh seeding on a fresh isolated copy and verify recovery.

This never manufactures source readiness, releases incomplete input or scores it.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time

from common.backtest_storage import MARKER, R2Store, store
from common.project_checkpoint import export_and_verify, fingerprint
from common.project_db import connect, current_runtime
from common.project_journal import Journal
from maintenance.project_r2_run import execute
from maintenance.project_r2_paper_probe import discard

REPORT=Path('results/project_r2_refresh_probe.json')
CONFIG=Path('results/project-r2-refresh-probe-config.json')
TABLES=('selecties','sel_par','sel_par_runs')


def save(report):
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,indent=2,default=str)+'\n')
    print(json.dumps(report,default=str),flush=True)


def snapshot():
    started=time.monotonic()
    save(dict(status='snapshot_started',source_modified=False,production_head_modified=False,
              notifications_sent=0,full_daily_chain_verified=False))
    objects=store()
    request=json.loads(Path('config/project_r2_refresh_probe_request.json').read_text())
    if request.get('checkpoint_reference'):
        reference=json.loads(json.dumps(request['checkpoint_reference']))
        reference[MARKER].setdefault('bucket',objects.bucket)
        manifest=R2Store(objects.client,objects.bucket,'project/v1/manifests').read(reference)
        if manifest.get('phase')!='shadow_verified':raise ValueError('Verified checkpoint required')
        origin='verified_checkpoint_reuse'
    else:
        proof=export_and_verify(os.environ['SUPABASE_DB_URL'],os.environ['LOCAL_PROJECT_VERIFY_DB_URL'])
        reference=proof['manifest']
        origin='fresh_readonly_source_snapshot'
    namespace='project/v1/probes/'+os.environ['GITHUB_RUN_ID']
    journal=Journal(R2Store(objects.client,objects.bucket,namespace+'/transactions'),namespace)
    journal.initialize(reference[MARKER]['sha256'],reference)
    CONFIG.write_text(json.dumps(dict(backend='r2',namespace=namespace,checkpoint_reference=reference)))
    save(dict(status='fresh_snapshot_verified',namespace=namespace,checkpoint=reference,
              stages=[],source_modified=False,production_head_modified=False,
              notifications_sent=0,full_daily_chain_verified=False,
              cutoff=request.get('cutoff') or (datetime.now(timezone.utc).date()-timedelta(days=1)).isoformat(),
              snapshot_origin=origin,
              snapshot_seconds=round(time.monotonic()-started,3)))


def state():
    conn=connect()
    try:
        conn.set_session(readonly=True)
        return {name:fingerprint(conn,name) for name in TABLES}
    finally:conn.close()


def worker(mode):
    runtime=current_runtime()
    expected='project/v1/probes/'+os.environ['GITHUB_RUN_ID']+'/head.json'
    if runtime is None or runtime.journal.key!=expected:
        raise RuntimeError('Refresh probe requires this run isolated prepared runtime')
    report=json.loads(REPORT.read_text());started=time.monotonic()
    try:
        if mode=='write':
            execute('maintenance.refresh_sel_par',['--wait-minutes','0','--stage-only','--seed-only',
                    '--force','--cutoff',report['cutoff']],runtime.dsn)
            refresh=json.loads(Path('results/sel_par_refresh.json').read_text())
            if refresh.get('input_released') is not False or refresh.get('data_ready') is not False:
                raise ValueError('Historical seeding must never release input')
            report['refresh']=refresh
            report['stages'].append(dict(stage='real_refresh_seed',status='completed'))
            from common.run_manifest import sources_ready
            source_report=refresh['bronruns']
            if not sources_ready(source_report):
                from maintenance.refresh_sel_par import release_input
                conn=connect()
                try:
                    try:
                        with conn:release_input(conn,datetime.fromisoformat(report['cutoff']).date())
                    except RuntimeError:
                        report['release_refused_for_incomplete_sources']=True
                    else:raise ValueError('Incomplete sources were incorrectly released')
                finally:conn.close()
            report['table_state']=state()
            report['transactions']=runtime.journal.read()[0]['sequence']
            if report['transactions']<1:raise ValueError('Refresh proof must publish actual changes')
            report['status']='refresh_stored_waiting_restart'
        else:
            if report.get('status')!='refresh_stored_waiting_restart':
                raise ValueError('Successful stored refresh required before restart')
            if state()!=report['table_state']:raise ValueError('Recovered refresh differs')
            report['status']='verified_isolated_refresh_seed_and_recovery'
            report['stages'].append(dict(stage='fresh_restart_exact_tables',status='completed'))
        report[mode+'_seconds']=round(time.monotonic()-started,3)
        save(report)
    except BaseException as error:
        report.update(status='failed',failed_mode=mode,error_type=type(error).__name__)
        if hasattr(error,'details'):report['commit_failure']=error.details
        save(report)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('snapshot','discard','write','verify'))
    mode=parser.parse_args().mode
    if mode=='snapshot':snapshot()
    elif mode=='discard':discard()
    else:worker(mode)


if __name__=='__main__':main()
