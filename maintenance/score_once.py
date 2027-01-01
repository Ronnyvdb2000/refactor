"""Guard automatic sel_par consumers using the existing daily JSON report.

No DDL. A session advisory lock spans the child process. Uncertain attempts are
NOT automatically repeated: external notifications cannot be transactionally
committed with PostgreSQL. Manual runs use the same readiness and once-per-source checks.
"""
from common.project_db import connect as project_connect
import argparse
from datetime import datetime, timezone
import os
import json
from pathlib import Path
import subprocess
import sys

from common.feature_pipeline import load_feature_context
from common.run_manifest import assert_ready, manifest_hash
from common.project_process import run as run_model

MODELS = {'a_par': 'meta_models.a_par_model',
          'a_meta': 'meta_models.a_meta_model_score',
          'xgboost': 'models.score_xgboost'}


def feature_input(context):
    """Identity of the exact validated release, not a claim about value equality."""
    return dict(schema_version=1, manifest_hash=manifest_hash(context),
                selection_cutoff=context['selection_cutoff'],
                source_run_id=str(context['source_run_id']),
                source_run_attempt=str(context['source_run_attempt']),
                source_sha=context['source_sha'])


def write_lineage_report(model, report):
    path=Path(f'results/project_r2_daily_scoring_{model}.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    temporary.replace(path)
    print('Score input lineage: '+json.dumps(report,sort_keys=True),flush=True)


def score(conn, cutoff, model, command, runner=run_model, recovery_run=None):
    from psycopg2.extras import Json
    context=load_feature_context()
    if context is None or context['selection_cutoff'] != str(cutoff):
        raise RuntimeError('Bevestigd manifest voor deze selectiedag ontbreekt')
    lock = sorted(MODELS).index(model) + 20
    with conn.cursor() as cur:
        cur.execute('SELECT pg_try_advisory_lock(741206,%s)', (lock,))
        if not cur.fetchone()[0]:
            raise RuntimeError('Scoring voor dit model is al bezig; probeer later opnieuw')
    shared = False
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT pg_try_advisory_lock_shared(741206,11)')
            shared = cur.fetchone()[0]
            if not shared:
                raise RuntimeError('sel_par wordt nog bijgewerkt; probeer later opnieuw')
        released=assert_ready(conn,context)
        lineage = feature_input(context)
        previous = released.get('scoring', {}).get(model, {})
        report=dict(model=model,selection_cutoff=str(cutoff),
                    checked_at=datetime.now(timezone.utc).isoformat(),
                    feature_input=lineage,previous_run_id=previous.get('run_id'),
                    previous_feature_input=previous.get('feature_input'))
        def record(status):
            report['status']=status
            write_lineage_report(model,report)
        if previous.get('status') == 'completed':
            prior_input=previous.get('feature_input')
            if not isinstance(prior_input,dict) or not lineage.keys() <= prior_input.keys():
                record('blocked_input_unverified')
                raise RuntimeError('Herkomst vorige scoring ontbreekt of is onvolledig; '
                                   'dagregistratie behouden, geen automatische herscoring of berichten')
            if prior_input != lineage:
                record('blocked_input_changed')
                raise RuntimeError('Vorige scoring hoort bij een andere featurevrijgave; '
                                   'dagregistratie behouden, geen automatische herscoring of berichten')
            record('skipped_same_input')
            print(f'{model}: {cutoff} al gescoord; geen nieuwe scores of berichten', flush=True)
            if os.getenv('GITHUB_OUTPUT'):
                with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
                    output.write(f'{model}_already_scored=true\n')
            return 0
        recovery = None
        if recovery_run:
            if model not in ('a_meta', 'xgboost'):
                raise RuntimeError('Invoerherstel is alleen beschikbaar voor a_meta en xgboost')
            from maintenance.meta_score_recovery import verify_recovery
            recovery = (verify_recovery(conn, cutoff, previous, recovery_run) if model == 'a_meta'
                        else verify_recovery(conn, cutoff, previous, recovery_run, model=model))
        if previous and recovery is None:
            record('blocked_previous_attempt')
            raise RuntimeError('Vorige scoring is niet bevestigd afgerond; controleer resultaten en berichten voor handmatig herstel')

        # A read-only check happens before any running marker or success report.
        # Insufficient input must not poison the next attempt as needs_review.
        if model == 'a_meta':
            checked = runner([*command, '--check-only'], check=False)
            if checked.returncode != 0:
                record('blocked_preflight')
                raise RuntimeError('Meta-invoercontrole mislukt; geen scores opgeslagen en dagregistratie behouden')

        def checkpoint(status):
            payload = dict(status=status, run_id=os.getenv('GITHUB_RUN_ID'),
                           updated_at=datetime.now(timezone.utc).isoformat(),
                           feature_input=dict(lineage))
            if recovery is not None:
                payload['recovery'] = recovery
            with conn.cursor() as cur:
                cur.execute("UPDATE public.sel_par_runs SET resultaat=jsonb_set(resultaat, "
                            "'{scoring}', coalesce(resultaat->'scoring','{}'::jsonb) || %s, true) "
                            "WHERE selecties_tot=%s", (Json({model: payload}), cutoff))
                if cur.rowcount != 1:
                    raise RuntimeError('Dagregistratie verdwenen; scoring gestopt')
            conn.commit()

        checkpoint('running')
        record('running')
        result = runner(command, check=False)
        checkpoint('completed' if result.returncode == 0 else 'needs_review')
        record('completed' if result.returncode == 0 else 'needs_review')
        return result.returncode
    finally:
        conn.rollback()
        with conn.cursor() as cur:
            if shared:
                cur.execute('SELECT pg_advisory_unlock_shared(741206,11)')
            cur.execute('SELECT pg_advisory_unlock(741206,%s)', (lock,))
        conn.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model', choices=MODELS)
    parser.add_argument('--recover-input-failure-run', help='Expliciete oorspronkelijke run met bewezen invoerfout')
    args, forwarded = parser.parse_known_args()
    if args.model == 'a_meta' and '--check-only' in forwarded:
        parser.error('--check-only is intern; een controle mag geen voltooide scoring registreren')
    command = [sys.executable, '-m', MODELS[args.model], *forwarded]
    context = load_feature_context()
    if context is None:
        raise RuntimeError('Scoring vereist een bevestigd manifest')
    import psycopg2
    with project_connect(os.environ['SUPABASE_DB_URL'], connect_timeout=30) as conn:
        return score(conn, context['selection_cutoff'], args.model, command, recovery_run=args.recover_input_failure_run)


if __name__ == '__main__':
    sys.exit(main())
