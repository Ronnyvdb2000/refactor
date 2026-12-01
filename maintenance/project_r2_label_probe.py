"""Bounded real-provider repair on an isolated R2 copy; never releases production input."""
import argparse
from datetime import date
import json
import os
from pathlib import Path

from common.backtest_storage import MARKER,R2Store,store
from common.project_checkpoint import fingerprint
from common.project_db import connect,current_runtime
from common.project_journal import Journal
from maintenance.project_r2_paper_probe import discard

REQUEST=Path('config/project_r2_label_probe_request.json')
CONFIG=Path('results/project-r2-label-probe-config.json')
REPORT=Path('results/project_r2_label_probe.json')


def save(report):
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,indent=2)+'\n')


def state(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT count(*),count(NULLIF(koersdatums->>'10','')),count(NULLIF(koersdatums->>'30','')),count(NULLIF(koersdatums->>'60','')) FROM public.sel_par")
        rows,ten,thirty,sixty=cur.fetchone()
    return dict(rows=rows,dated_labels={'10d':ten,'30d':thirty,'60d':sixty},fingerprint=fingerprint(conn,'sel_par'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('snapshot','discard','write','verify'))
    mode=parser.parse_args().mode
    request=json.loads(REQUEST.read_text())
    if request['mode']!='verify':raise ValueError('Explicit label repair probe request required')
    if mode=='discard':discard();return
    namespace='project/v1/probes/'+os.environ['GITHUB_RUN_ID']
    if mode=='snapshot':
        objects=store();reference=request['checkpoint_reference']
        reference[MARKER].setdefault('bucket',objects.bucket)
        manifests=R2Store(objects.client,objects.bucket,'project/v1/manifests')
        manifest=manifests.read(reference)
        if manifest.get('phase')!='shadow_verified':raise ValueError('Verified checkpoint required')
        journal=Journal(R2Store(objects.client,objects.bucket,namespace+'/transactions'),namespace)
        journal.initialize(reference[MARKER]['sha256'],reference)
        CONFIG.parent.mkdir(parents=True,exist_ok=True)
        CONFIG.write_text(json.dumps(dict(backend='r2',namespace=namespace,checkpoint_reference=reference)))
        save(dict(status='snapshot_verified',namespace=namespace,source_modified=False,
                  production_head_modified=False,production_input_released=False,notifications_sent=0))
        return
    runtime=current_runtime()
    if runtime is None or runtime.journal.key!=namespace+'/head.json':
        raise RuntimeError('Label repair requires this run isolated prepared runtime')
    report=json.loads(REPORT.read_text());conn=connect()
    try:
        if mode=='write':
            from maintenance.sel_par_direct import enrich
            report['before']=state(conn);conn.commit()
            report['enrichment']=enrich(conn,date.fromisoformat(request['cutoff']),max_tickers=20,budget_minutes=5)
            report.update(status='label_repair_stored_waiting_restart',after=state(conn))
        else:
            if report['status']!='label_repair_stored_waiting_restart':raise ValueError('Stored repair required')
            conn.set_session(readonly=True)
            if state(conn)!=report['after']:raise ValueError('Restored repaired labels differ')
            report['status']='verified_isolated_label_repair'
        save(report)
        print('Isolated label repair: '+report['status'],flush=True)
    except BaseException as error:
        report.update(status='failed',failed_mode=mode,error_type=type(error).__name__)
        save(report)
        raise RuntimeError('Isolated label probe failed; inspect redacted report') from None
    finally:conn.close()


if __name__=='__main__':main()
