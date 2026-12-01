"""One clearly labelled migration message; isolated R2 claim/recovery and native fallback rehearsal."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from common.project_checkpoint import fingerprint,validate_local
from common.project_db import connect,current_runtime
from maintenance.project_r2_paper_probe import TABLES,CONFIG

REPORT=Path('results/project_r2_delivery_probe.json')
EVENT='migration-transport-check-20261201'
TEXT=('R2-migratiecontrole: dit is één technisch testbericht. '
      'De bezorgregistratie wordt in de geïsoleerde R2-proef opgeslagen en na herstart gecontroleerd. '
      'Dit is geen paperresultaat en geen bevestiging van de productieomschakeling.')


def require_runtime():
    runtime=current_runtime()
    config=json.loads(CONFIG.read_text())
    import re
    namespace=config['namespace']
    if not re.fullmatch(r'project/v1/probes/[0-9]+',namespace):
        raise ValueError('Delivery probe requires an isolated namespace')
    if runtime is None or runtime.journal.key!=namespace+'/head.json':
        raise RuntimeError('Delivery probe requires its prepared isolated runtime')


def save(report):
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,indent=2)+'\n')


def paper_state(conn):
    return {name:fingerprint(conn,name) for name in TABLES}


def send_once(conn,token,chat,*,sender=None):
    from analyses.paper_trial_legacy import TRIAL
    from analyses.paper_telegram import deliver
    if not token or not chat:raise ValueError('Telegram credentials are required before claiming')
    sender=sender or deliver
    digest=hashlib.sha256(TEXT.encode()).hexdigest()
    with conn.cursor() as cur:
        cur.execute('SELECT status,message_hash,message_id FROM public.paper_notices WHERE trial_id=%s AND event_key=%s',
                    (TRIAL,EVENT))
        previous=cur.fetchone()
        if previous:
            if previous[0]=='sent' and previous[1]==digest and previous[2]:
                return previous[2],False
            raise RuntimeError('Existing migration delivery is uncertain; no automatic resend')
        cur.execute('''INSERT INTO public.paper_notices(trial_id,event_key,batch_id,message,message_hash)
            SELECT %s,%s,id,%s,%s FROM public.paper_batches WHERE trial_id=%s ORDER BY created_at,id LIMIT 1
            ON CONFLICT(trial_id,event_key) DO NOTHING RETURNING event_key''',(TRIAL,EVENT,TEXT,digest,TRIAL))
        if cur.fetchone() is None:raise RuntimeError('Missing batch or competing claim; no delivery')
    conn.commit()  # A failed durable claim must prevent the external request.
    status,ident=sender(TEXT,token,chat)
    with conn.cursor() as cur:
        cur.execute('''UPDATE public.paper_notices SET status=%s,message_id=%s,updated_at=clock_timestamp()
            WHERE trial_id=%s AND event_key=%s''',(status,ident,TRIAL,EVENT))
    conn.commit()
    if status!='sent':raise RuntimeError('Delivery not confirmed; no automatic resend')
    return ident,True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('send','verify','native-fallback'))
    mode=parser.parse_args().mode
    request=json.loads(Path('config/project_r2_paper_probe_request.json').read_text())
    if request.get('send_migration_test') is not True:raise RuntimeError('Explicit migration transport request required')
    if mode=='native-fallback':
        if current_runtime() is not None:raise RuntimeError('Native fallback cannot use an R2 context')
        dsn=os.environ['LOCAL_PROJECT_VERIFY_DB_URL'];validate_local(dsn)
        if os.environ.get('PROJECT_DB_BACKEND')!='supabase':raise RuntimeError('Explicit native adapter required')
        report=json.loads(REPORT.read_text())
        if report['status']!='verified_r2_delivery_recovery':raise RuntimeError('Verify R2 recovery before fallback rehearsal')
        conn=connect(dsn,connect_timeout=20,options='-c timezone=UTC -c extra_float_digits=3')
    else:
        require_runtime()
        report=dict(status='incomplete',production_acceptance=False,production_fallback_tested=False,
                    source_modified=False,production_head_modified=False,external_notifications_sent=0)
        if REPORT.exists():report=json.loads(REPORT.read_text())
        conn=connect()
    try:
        if mode=='send':
            if paper_state(conn)!=request['expected_paper_state']:
                raise ValueError('Paper baseline differs; inspect existing delivery claims before any send')
            ident,sent=send_once(conn,os.environ.get('TELEGRAM_TOKEN'),os.environ.get('TELEGRAM_CHAT_ID'))
            report.update(status='delivery_stored_waiting_restart',message_id=ident,
                          external_notifications_sent=report['external_notifications_sent']+int(sent),
                          event_key=EVENT,paper_state=paper_state(conn))
        else:
            conn.set_session(readonly=True)
            if paper_state(conn)!=report['paper_state']:raise ValueError('Recovered paper/notice state differs')
            report['status']='verified_r2_delivery_recovery' if mode=='verify' else 'verified_isolated_native_fallback'
            if mode=='native-fallback':
                report['fallback_scope']='native_adapter_reads_exact_r2_recovered_state_on_disposable_local_database'
                report['production_fallback_tested']=False
        save(report)
        print('Migration delivery/recovery check: '+report['status'],flush=True)
    finally:conn.close()


if __name__=='__main__':main()
