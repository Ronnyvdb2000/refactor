"""Real paper operations on an isolated R2 copy; no external messages or promotion."""
import argparse
import json
import os
from pathlib import Path
import time

from common.backtest_storage import MARKER,R2Store,store
from common.project_checkpoint import export_and_verify,fingerprint,validate_local
from common.project_db import connect
from common.project_journal import Journal

TABLES = ('paper_trials','paper_batches','paper_prices','paper_nav','paper_reports','paper_notices')
REPORT = Path('results/project_r2_paper_probe.json')
CONFIG = Path('results/project-r2-paper-probe-config.json')


def save(report):
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')


def snapshot():
    save(dict(status='snapshot_started',production_acceptance=False,source_modified=False,
              production_head_modified=False,external_notifications_sent=0))
    objects=store()
    request=json.loads(Path('config/project_r2_paper_probe_request.json').read_text())
    if request.get('checkpoint_reference'):
        reference=request['checkpoint_reference']
        checkpoints=R2Store(objects.client,objects.bucket,'project/v1/manifests')
        manifest=checkpoints.read(reference)
        if manifest.get('phase')!='shadow_verified':raise ValueError('Probe reuse requires a verified checkpoint')
        proof=dict(manifest=reference,tables=manifest['tables'])
        snapshot_origin='verified_checkpoint_reuse'
    else:
        proof=export_and_verify(os.environ['SUPABASE_DB_URL'],os.environ['LOCAL_PROJECT_VERIFY_DB_URL'])
        snapshot_origin='fresh_readonly_source_snapshot'
    reference=proof['manifest']
    namespace=request.get('resume_namespace') or 'project/v1/probes/'+os.environ['GITHUB_RUN_ID']
    import re
    if not re.fullmatch(r'project/v1/probes/[0-9]+',namespace):raise ValueError('Probe namespace required')
    journal=Journal(R2Store(objects.client,objects.bucket,namespace+'/transactions'),namespace)
    if request.get('mode')=='recover':
        if not request.get('resume_namespace') or journal.read()[0]['checkpoint']!=reference[MARKER]['sha256']:
            raise ValueError('Recovery probe must follow the existing checkpoint')
    else:journal.initialize(reference[MARKER]['sha256'],reference)
    CONFIG.parent.mkdir(parents=True,exist_ok=True)
    CONFIG.write_text(json.dumps(dict(backend='r2',namespace=namespace,checkpoint_reference=reference)))
    save(dict(status='snapshot_verified',production_acceptance=False,production_head_modified=False,
              source_modified=False,external_notifications_sent=0,namespace=namespace,
              checkpoint=reference,stages=[],tables=proof['tables'],snapshot_origin=snapshot_origin))
    if request.get('mode')=='recover':
        report=json.loads(REPORT.read_text())
        report.update(status='paper_cycle_stored_waiting_restart',paper_state=request['expected_paper_state'],
                      previous_write_run=request['previous_write_run'])
        save(report)


def discard():
    import psycopg2
    dsn=os.environ['LOCAL_PROJECT_VERIFY_DB_URL']
    validate_local(dsn)
    conn=psycopg2.connect(dsn)
    try:
        with conn,conn.cursor() as cur:
            cur.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public; '
                        'DROP SCHEMA IF EXISTS project_r2_internal CASCADE')
    finally:conn.close()


def state():
    connection=connect()
    try:
        connection.set_session(readonly=True)
        return {name:fingerprint(connection,name) for name in TABLES}
    finally:connection.close()


def notifications():
    from analyses.paper_telegram import notify
    seen=[]
    def capture(text,token,chat_id):
        # Do not store financial messages in the acceptance artifact. Exercise
        # the ordinary claim/acknowledgement logic only inside the copied DB.
        seen.append(True)
        return 'sent',str(len(seen))
    connection=connect()
    try:count=notify(connection,'isolated-no-transport','isolated-no-chat',sender=capture)
    finally:connection.close()
    if count != len(seen):raise ValueError('Captured paper notification count differs')
    return count


def worker(mode):
    from common.project_db import current_runtime
    runtime=current_runtime()
    expected='project/v1/probes/'+os.environ['GITHUB_RUN_ID']+'/head.json'
    if mode=='verify':
        request=json.loads(Path('config/project_r2_paper_probe_request.json').read_text())
        if request.get('mode')=='recover':
            import re
            namespace=request.get('resume_namespace','')
            if not re.fullmatch(r'project/v1/probes/[0-9]+',namespace):raise ValueError('Probe namespace required')
            expected=namespace+'/head.json'
    if runtime is None or runtime.journal.key != expected:
        raise RuntimeError('Paper probe requires this run isolated prepared runtime')
    report=json.loads(REPORT.read_text())
    stage='startup'
    started=time.monotonic()
    try:
        if mode=='write':
            from analyses import paper_legacy_follow,paper_dispatch
            from analyses import paper_trial,paper_trial_legacy
            connection=connect()
            try:
                differences={}
                with connection.cursor() as cur:
                    for engine in (paper_trial_legacy,paper_trial):
                        cur.execute('SELECT protocol FROM public.paper_trials WHERE id=%s',(engine.TRIAL,))
                        row=cur.fetchone()
                        if not row:differences[engine.TRIAL]=['missing_protocol']
                        else:differences[engine.TRIAL]=sorted(k for k in set(row[0])|set(engine.PROTOCOL)
                            if row[0].get(k)!=engine.PROTOCOL.get(k))
                report['protocol_difference_fields']=differences
                save(report)
            finally:connection.close()
            before=runtime.journal.read()[0]['sequence']
            for stage,operation in [('legacy_follow',paper_legacy_follow.main),
                                    ('paper_dispatch',paper_dispatch.main),
                                    ('captured_notification',notifications)]:
                result=operation()
                report['stages'].append(dict(stage=stage,status='completed',
                    captured_count=result if stage=='captured_notification' else None))
                save(report)
            report.update(status='paper_cycle_stored_waiting_restart',paper_state=state(),
                          transactions_before=before,transactions_after=runtime.journal.read()[0]['sequence'])
        else:
            stage='restart_state'
            if report.get('status')!='paper_cycle_stored_waiting_restart':
                raise ValueError('A successful stored paper cycle is required before restart verification')
            if state()!=report['paper_state']:raise ValueError('Paper state changed after R2 recovery')
            stage='notification_idempotence'
            if notifications()!=0:raise ValueError('A restored paper notice would be sent twice')
            if state()!=report['paper_state']:raise ValueError('Notice replay modified paper rows')
            report['stages'].append(dict(stage='restart_state_and_notice_idempotence',status='completed'))
            report.update(status='verified_isolated_paper_cycle',full_daily_chain_verified=False)
        report['last_phase_seconds']=round(time.monotonic()-started,3)
        save(report)
    except BaseException as error:
        report.update(status='failed',failed_stage=stage,error=type(error).__name__)
        if isinstance(error,ValueError):report['reason']=str(error)
        save(report)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('snapshot','discard','write','verify'))
    mode=parser.parse_args().mode
    if mode=='snapshot':
        try:snapshot()
        except BaseException as error:
            save(dict(status='snapshot_failed',error=type(error).__name__,
                      production_acceptance=False,source_modified=False,
                      production_head_modified=False,external_notifications_sent=0))
            raise
    elif mode=='discard':discard()
    else:worker(mode)


if __name__=='__main__':main()
