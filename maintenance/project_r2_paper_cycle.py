"""Run paper follow-up, calculation and notification inside one prepared runtime."""
import json
import os
from pathlib import Path


def measurement_report(conn):
    """Read stored outcomes; do not rerun or alter frozen paper calculations."""
    from psycopg2.extras import RealDictCursor
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT DISTINCT ON (trial_id) trial_id,report FROM public.paper_reports '
                    'ORDER BY trial_id,id DESC')
        trials = [{**row['report'], 'trial':row['trial_id']} for row in cur.fetchall()]
        cur.execute("SELECT id,trial_id,status,result FROM public.paper_batches "
                    "WHERE status IN ('missing_prices','corporate_action_review') ORDER BY created_at,id")
        blockers = [dict(batch_id=str(row['id']),trial=row['trial_id'],status=row['status'],
                         ticker=(row['result'] or {}).get('ticker'),
                         day=(row['result'] or {}).get('day')) for row in cur.fetchall()]
    state = 'blocked' if blockers else ('waiting' if not trials or any(
        trial.get('status')=='insufficient_history' for trial in trials) else 'reported')
    return dict(status='paper_cycle_blocked' if blockers else 'paper_cycle_completed',
                backend='r2', execution_status='completed', measurement_status=state,
                trials=trials, blockers=blockers, notification_status='pending')


def write_report(report):
    path=Path('results/project_r2_paper_cycle.json')
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report,indent=2)+'\n')
    summary=os.getenv('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary,'a') as stream:
            stream.write('## Paper: uitvoering en meetstatus\n\n```json\n'+json.dumps(report,indent=2)+'\n```\n')
    print('Paper cycle outcome: '+json.dumps(report),flush=True)


def main():
    if os.getenv('PROJECT_DB_BACKEND')!='r2':
        raise RuntimeError('Prepared R2 paper cycle requires explicit R2 backend')
    from common.project_db import connect
    conn=connect(connect_timeout=20)
    try:
        with conn,conn.cursor() as cur:
            for name in ('paper_trials','paper_batches','paper_prices','paper_nav','paper_reports','paper_notices'):
                cur.execute('SELECT to_regclass(%s)',('public.'+name,))
                if cur.fetchone()[0] is None:raise ValueError('Paper schema must be migrated before R2 activation')
    finally:
        conn.close()
    from analyses import paper_legacy_follow,paper_dispatch,paper_telegram
    from analyses.paper_versions import register
    conn=connect(connect_timeout=20)
    try:
        activation=register(conn)
    finally:
        conn.close()
    # Every stage shares the prepared factory and writer lease. Any stage
    # failure stops the cycle; durable confirmed progress survives a restart.
    paper_legacy_follow.main()
    paper_legacy_follow.follow_v2()
    paper_legacy_follow.follow_v3()
    decision_gate=paper_dispatch.main()
    conn=connect(connect_timeout=20)
    try:
        conn.set_session(readonly=True)
        report=measurement_report(conn)
        from datetime import datetime,timedelta,timezone
        from maintenance.project_r2_health import inspect_followup
        cutoff=(datetime.now(timezone.utc)-timedelta(days=1)).date()
        report['input_diagnostics']=inspect_followup(conn,cutoff)
        conn.rollback()
    finally:
        conn.close()
    report['activation']=activation
    report['new_decision_gate']=decision_gate
    if decision_gate and decision_gate.get('exclusions'):
        report.update(status='paper_cycle_blocked', measurement_status='blocked')
    write_report(report)  # Keep the exact blockers even if external delivery fails.
    try:
        report['notifications_sent']=paper_telegram.main()
    except BaseException:
        report.update(execution_status='failed',notification_status='failed')
        write_report(report)
        raise
    report['notification_status']='completed'
    write_report(report)
    if report['measurement_status']=='blocked':
        print('::warning::Paperberekening geblokkeerd; zie ticker/datum in het rapport. Gegevens behouden.')


if __name__=='__main__':main()
