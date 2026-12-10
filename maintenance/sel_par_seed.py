"""Reconcile canonical selections before treating a seed marker as complete."""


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
