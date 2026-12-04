"""Retry only the reviewed meta attempt that failed before storing scores."""
import json
from datetime import datetime, timezone
from pathlib import Path

from psycopg2.extras import Json
from common.project_db import connect, current_runtime
from common.feature_pipeline import load_feature_context
from common.run_manifest import assert_ready
from maintenance.project_r2_run import execute

CUTOFF='2026-12-02'
FAILED_RUN='47229964783'


def reset_meta(conn, context):
    if context['selection_cutoff'] != CUTOFF:
        raise RuntimeError('Meta recovery is bound to the reviewed selection date')
    assert_ready(conn, context)
    with conn.cursor() as cur:
        cur.execute('SELECT resultaat FROM public.sel_par_runs WHERE selecties_tot=%s FOR UPDATE',(CUTOFF,))
        previous=cur.fetchone()[0].get('scoring',{}).get('a_meta',{})
        if previous.get('status')=='completed':
            return 'already_completed'
        if previous.get('status')!='needs_review' or previous.get('run_id')!=FAILED_RUN:
            raise RuntimeError('Meta registration differs from the reviewed input failure')
        cur.execute('SELECT count(*) FROM public.meta_model_scores WHERE datum::date=%s::date',(CUTOFF,))
        if cur.fetchone()[0]:
            raise RuntimeError('Meta scores already exist; registration retained for review')
        audit=dict(previous=previous,reviewed_run=FAILED_RUN,
                   reason='InputUnavailable before score calculation and writes; no stored scores',
                   recovered_at=datetime.now(timezone.utc).isoformat())
        cur.execute("UPDATE public.sel_par_runs SET resultaat=jsonb_set(resultaat #- '{scoring,a_meta}', "
                    "'{meta_recovery}', %s, true) WHERE selecties_tot=%s",(Json(audit),CUTOFF))
        if cur.rowcount!=1:
            raise RuntimeError('Daily registration changed')
    conn.commit()
    return 'reset_after_verified_no_output'


def main():
    runtime=current_runtime()
    if runtime is None:
        raise RuntimeError('Meta recovery requires a prepared R2 runtime')
    path=Path('results/project_r2_meta_recovery.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    report=dict(status='running')
    try:
        execute('maintenance.resolve_feature_manifest',[],runtime.dsn)
        context=load_feature_context()
        with connect() as conn:
            report['recovery']=reset_meta(conn,context)
        if report['recovery']!='already_completed':
            execute('maintenance.score_once',['a_meta'],runtime.dsn)
        report['status']='completed'
    except BaseException as error:
        report.update(status='failed',error_type=type(error).__name__)
        raise
    finally:
        path.write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':
    main()
