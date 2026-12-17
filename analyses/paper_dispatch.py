"""Operational date gate; the immutable paper execution and protocol stay intact."""
from common.project_db import connect as project_connect
from common.paper_quotes import optional_quotes
from datetime import datetime, timezone
import os
import json


def calculate(engine):
    """Use the prepared connection boundary without changing the frozen engine."""
    conn = project_connect(os.environ['SUPABASE_DB_URL'],connect_timeout=20)
    try:
        with conn:
            report = engine.run(conn,fetch=optional_quotes(engine.provider))
    finally:
        conn.close()
    print(json.dumps(report,sort_keys=True,allow_nan=False))
    summary = os.getenv('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary,'a') as f:
            f.write('## Vaste paperproef 10d\n\n```json\n'+json.dumps(report,indent=2)+'\n```\n')
    return report


def waiting_for_entry(conn, trial, today):
    with conn.cursor() as cur:
        cur.execute("SELECT status,snapshot->'sessions'->>0 FROM public.paper_batches "
                    "WHERE trial_id=%s AND status<>'complete' ORDER BY created_at,id LIMIT 1", (trial,))
        row = cur.fetchone()
    return bool(row and row[0]=='pending' and row[1] and row[1]>=today.isoformat())


def follow_frozen_protocol(engine, stored):
    """Changed training guards must not rewrite or strand the existing paper trial.

    Only training/eligibility provenance changes are allowed here. The paper execution
    engine and every investment assumption must still match the frozen protocol.
    Such a trial can finish existing baskets, but never start a new basket.
    """
    current = engine.PROTOCOL
    if stored == current:
        return False
    provenance_fields={'implementation_hash','corporate_event_policy_hash','entry_eligibility_hash'}
    if {k:v for k,v in stored.items() if k not in provenance_fields} != {
            k:v for k,v in current.items() if k not in provenance_fields}:
        raise ValueError('Paper-uitvoering gewijzigd; afzonderlijke proefversie vereist')
    if not isinstance(stored.get('implementation_hash'), str) or len(stored['implementation_hash']) != 64:
        raise ValueError('Bevroren trainingsherkomst ontbreekt')
    for field in provenance_fields - {'implementation_hash'}:
        if field in current or field in stored:
            if not isinstance(stored.get(field),str) or len(stored[field])!=64:
                raise ValueError('Bevroren paper-herkomst ontbreekt: '+field)
    engine.PROTOCOL = dict(stored)
    engine.freeze_batch = lambda *args, **kwargs: None
    print('Paperproef volgt bestaande mandjes met het bevroren protocol; nieuwe beslissingen vereisen een afzonderlijke proefversie.')
    return True


def main():
    import psycopg2
    from analyses.paper_versions import engine as load_engine,register
    engine=load_engine()
    TRIAL = engine.TRIAL
    with project_connect(os.environ['SUPABASE_DB_URL'],connect_timeout=20) as conn:
        register(conn)
        with conn.cursor() as cur:
            cur.execute('SELECT protocol FROM public.paper_trials WHERE id=%s', (TRIAL,))
            row = cur.fetchone()
        if not row:
            raise ValueError('Paperprotocol ontbreekt')
        requested_hash = engine.digest(engine.PROTOCOL)
        follow_only = follow_frozen_protocol(engine, row[0])
        identity = dict(trial=TRIAL, protocol_hash=engine.digest(row[0]),
                        requested_protocol_hash=requested_hash, follow_only=follow_only)
        waiting = waiting_for_entry(conn, TRIAL, datetime.now(timezone.utc).date())
    if waiting:
        text='Paperproef wacht op een afgesloten instapsessie; nog geen uitvoeringskoersen nodig.'
        print(text)
        summary=os.getenv('GITHUB_STEP_SUMMARY')
        if summary:
            with open(summary,'a') as f:
                f.write('## Paperproef wacht op instap\n\n'+text+'\n')
        return dict(identity,status='waiting_for_entry')
    from common.paper_entry_gate import guard_new_decisions
    with guard_new_decisions(engine, enabled=not follow_only) as decision_gate:
        decision_gate.update(identity)
        calculate(engine)
    return decision_gate


if __name__=='__main__':
    main()
