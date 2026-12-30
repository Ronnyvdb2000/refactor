"""Reconcile canonical selections before treating a seed marker as complete."""
import os



def missing_selections(cursor, cutoff):
    # Match the release denominator, including all recent selection dates.
    cursor.execute(
        'SELECT DISTINCT s.ticker,s.datum FROM public.selecties s '
        "WHERE position('/' in s.ticker)=0 AND s.datum::date BETWEEN %s::date-3 AND %s "
        'AND NOT EXISTS (SELECT 1 FROM public.sel_par p '
        'WHERE p.ticker=s.ticker AND p.datum=s.datum) ORDER BY s.ticker,s.datum',
        (cutoff, cutoff))
    return cursor.fetchall()


def seed_selections(cursor, cutoff, force, sources):
    """Bypass the stored-day shortcut only when canonical seed rows are missing.

    Call inside the caller's transaction and snapshot. The existing upsert keeps
    enrichment and labels for unchanged entry prices. No function/schema migration
    is needed in the restored R2 database.
    """
    from psycopg2.extras import Json
    missing = missing_selections(cursor, cutoff)
    if os.getenv('PROJECT_DB_BACKEND') == 'r2':
        result = seed_r2(cursor, cutoff, force or bool(missing), sources)
    else:
        cursor.execute('SELECT public.zaai_sel_par(%s,%s,%s)',
                       (cutoff, force or bool(missing), Json(sources)))
        result = cursor.fetchone()[0]
    remaining = missing_selections(cursor, cutoff)
    if remaining:
        raise RuntimeError('Selectieoverdracht onvolledig na zaaien: ' +
                           ', '.join(f'{ticker}@{day}' for ticker, day in remaining))
    if missing:
        result = dict(result, missing_seed_rows_reconciled=len(missing))
        print(f'Selectieoverdracht aangevuld: {len(missing)} ontbrekende ticker/datum-rijen', flush=True)
    return result


def seed_r2(cursor, cutoff, force, sources):
    """Apply the same historical mapping using guarded, change-only DML."""
    from psycopg2.extras import Json
    from maintenance.sel_par_seed_sql import statements
    columns, queries = statements()
    cursor.execute("SELECT %s::date < (statement_timestamp() AT TIME ZONE 'UTC')::date", (cutoff,))
    if not cursor.fetchone()[0]:
        raise ValueError('Alleen afgesloten UTC-selectiedagen mogen worden overgezet')
    cursor.execute('SELECT pg_try_advisory_xact_lock(741206,10)')
    if not cursor.fetchone()[0]:
        raise RuntimeError('Een sel_par-verversing is al bezig')
    from maintenance.selection_merge import collapse
    removed = collapse(cursor, cutoff)
    cursor.execute("SELECT 1 FROM public.sel_par WHERE datum::date<=%s AND coalesce(jsonb_array_length(strategie_details),0)>0 LIMIT 1", (cutoff,))
    migrate = cursor.fetchone() is not None
    force = force or bool(removed) or migrate
    cursor.execute('SELECT 1 FROM public.sel_par_runs WHERE selecties_tot=%s', (cutoff,))
    if cursor.fetchone() and not force:
        return dict(status='al_ververst', selecties_tot=str(cutoff))
    cursor.execute("SELECT column_name::text FROM information_schema.columns "
                   "WHERE table_schema='public' AND table_name='selecties' ORDER BY ordinal_position")
    if [r[0] for r in cursor.fetchall()] != columns:
        raise ValueError('Selecties-schema gewijzigd; werk de expliciete onderzoeksmapping bij')
    cursor.execute('SELECT count(*) FROM public.selecties WHERE datum::date<=%s', (cutoff,))
    total = cursor.fetchone()[0]
    if not total:
        raise ValueError('Geen bronselecties beschikbaar')
    cursor.execute(queries[2], dict(cutoff=cutoff))
    staged_rows, staged_sources, staged_strategies = cursor.fetchone()
    if staged_sources != total:
        raise ValueError('Bronselecties ontbreken in de samenvoeging')
    changed = []
    for query in queries[:2]:
        cursor.execute(query, dict(cutoff=cutoff))
        changed.append(cursor.fetchone()[0])
    cursor.execute('DELETE FROM public.selecties_onderzoek_strategie_bron WHERE datum::date<=%s', (cutoff,))
    cursor.execute("UPDATE public.sel_par SET strategie_details='[]'::jsonb WHERE datum::date<=%s AND strategie_details IS DISTINCT FROM '[]'::jsonb", (cutoff,))
    result = dict(merged_source_rows_removed=removed, status='selecties_overgezet', selecties_tot=str(cutoff),
                  bronselecties=total, aandeel_datums=staged_rows, strategie_rijen=staged_strategies,
                  changed_strategy_rows=changed[0],
                  changed_selection_rows=changed[1], bronruns=sources)
    cursor.execute('INSERT INTO public.sel_par_runs VALUES(%s,clock_timestamp(),%s) '
                   'ON CONFLICT(selecties_tot) DO UPDATE SET voltooid_op=EXCLUDED.voltooid_op,resultaat=EXCLUDED.resultaat',
                   (cutoff, Json(result)))
    return result
