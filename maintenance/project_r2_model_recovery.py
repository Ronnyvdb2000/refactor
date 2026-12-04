"""Audited recovery of the one parameter attempt cancelled before scoring."""
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from psycopg2.extras import Json
from common.project_db import connect, current_runtime
from common.feature_pipeline import load_feature_context
from common.run_manifest import assert_ready
from maintenance.project_r2_run import execute

CUTOFF = '2026-12-02'
CANCELLED_RUN = '47229964519'


def reset_parameter(conn, context):
    if context['selection_cutoff'] != CUTOFF:
        raise RuntimeError('Recovery request is bound to the reviewed selection date')
    assert_ready(conn, context)
    with conn.cursor() as cur:
        cur.execute('SELECT resultaat FROM public.sel_par_runs WHERE selecties_tot=%s FOR UPDATE', (CUTOFF,))
        previous = cur.fetchone()[0].get('scoring', {}).get('a_par', {})
        if previous.get('status') == 'completed':
            return 'already_completed'
        if previous.get('run_id') != CANCELLED_RUN or previous.get('status') != 'running':
            raise RuntimeError('Scoring registration differs from the reviewed cancelled attempt')
        for query, params in (
            ("SELECT count(*) FROM public.selecties WHERE strategie='a_par_model_v1' AND datum::date=%s::date", (CUTOFF,)),
            ("SELECT count(*) FROM public.model_metrics WHERE model_versie='a_par_model_v1' AND run_datum::date=%s::date", (CUTOFF,)),
            ("SELECT count(*) FROM public.ml_runs WHERE model='a_par' AND source_run=%s", (CANCELLED_RUN,)),
        ):
            cur.execute(query, params)
            if cur.fetchone()[0]:
                raise RuntimeError('Existing parameter output requires review; registration retained')
        audit = dict(previous=previous, reviewed_run=CANCELLED_RUN,
                     reason='Cancelled during input query, before scores, writes or notifications',
                     recovered_at=datetime.now(timezone.utc).isoformat())
        cur.execute("UPDATE public.sel_par_runs SET resultaat=jsonb_set(resultaat #- '{scoring,a_par}', "
                    "'{parameter_recovery}', %s, true) WHERE selecties_tot=%s", (Json(audit), CUTOFF))
        if cur.rowcount != 1:
            raise RuntimeError('Daily registration changed')
    conn.commit()
    return 'reset_after_verified_no_output'


def audit_meta(conn):
    from meta_models.a_meta_model_score import haal_selecties
    from common.features import MODEL_FEATURES
    frame, day = haal_selecties(conn, MODEL_FEATURES)
    values = frame[MODEL_FEATURES].apply(pd.to_numeric, errors='coerce').replace([np.inf, -np.inf], np.nan)
    result = dict(date=str(day), rows=len(frame), missing_by_feature=values.isna().sum().astype(int).to_dict(),
                  complete=int(values.notna().all(axis=1).sum()), strategies=[])
    for strategy, indices in frame.groupby('strategie').groups.items():
        subset = values.loc[indices]
        result['strategies'].append(dict(strategy=str(strategy), rows=len(subset),
                                        missing_by_feature=subset.isna().sum().astype(int).to_dict()))
    # Compare immutable released source scores with current raw source rows.
    # This is diagnostic only: a missing bot score must never be invented.
    with conn.cursor() as cur:
        cur.execute("SELECT strategie, count(*), count(score), count(parameters->>'score') "
                    "FROM public.selecties WHERE datum::date=%s::date GROUP BY strategie ORDER BY strategie", (str(day),))
        result['raw_source_score_counts'] = [dict(strategy=s, rows=n, score_present=v, parameter_score_present=p)
                                             for s,n,v,p in cur.fetchall()]
    return result


def main():
    runtime = current_runtime()
    if runtime is None:
        raise RuntimeError('Recovery requires a prepared R2 runtime')
    report = dict(status='running', parameter='not_started')
    path = Path('results/project_r2_model_recovery.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        execute('maintenance.resolve_feature_manifest', [], runtime.dsn)
        context = load_feature_context()
        with connect() as conn:
            report['meta_input_audit'] = audit_meta(conn)
            conn.rollback()
            report['parameter_recovery'] = reset_parameter(conn, context)
        path.write_text(json.dumps(report, indent=2)+'\n')
        if report['parameter_recovery'] != 'already_completed':
            execute('maintenance.score_once', ['a_par'], runtime.dsn)
        report.update(status='completed', parameter='completed')
    except BaseException as error:
        report.update(status='failed', error_type=type(error).__name__)
        raise
    finally:
        path.write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
