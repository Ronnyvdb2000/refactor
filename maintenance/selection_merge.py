"""Collapse source selections in their caller's transaction, without an archive."""
from copy import deepcopy


def blank(value):
    return value is None or value == '' or value == {} or value == []


def fill_first(first, later):
    result = deepcopy(first)
    for key, value in later.items():
        if blank(result.get(key)):
            if not blank(value):
                result[key] = deepcopy(value)
        elif isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = fill_first(result[key], value)
    return result


def collapse(cursor, cutoff):
    """Lock, fill, verify and delete duplicates atomically. Never commits itself."""
    from psycopg2.extras import Json
    from psycopg2 import sql
    cursor.execute('SELECT s.id,to_jsonb(s) FROM public.selecties s JOIN '
                   '(SELECT ticker,datum FROM public.selecties WHERE datum::date<=%s '
                   'GROUP BY ticker,datum HAVING count(*)>1) d USING(ticker,datum) '
                   'ORDER BY s.ticker,s.datum,s.created_at NULLS LAST,s.id FOR UPDATE OF s', (cutoff,))
    groups = {}
    for identity, row in cursor.fetchall():
        groups.setdefault((row['ticker'], row['datum']), []).append(row)
    removed = 0
    for rows in groups.values():
        merged = rows[0]
        for row in rows[1:]:
            merged = fill_first(merged, row)
        # Identity belongs to the first row even if another field was blank.
        merged['id'] = rows[0]['id']
        fields = [k for k in merged if k != 'id']
        assignments = sql.SQL(',').join(sql.SQL('{0}=r.{0}').format(sql.Identifier(k)) for k in fields)
        cursor.execute(sql.SQL('UPDATE public.selecties s SET {} FROM '
                       'jsonb_populate_record(NULL::public.selecties,%s) r WHERE s.id=%s '
                       'RETURNING to_jsonb(s)').format(assignments), (Json(merged), merged['id']))
        if cursor.fetchone()[0] != merged:
            raise ValueError('Samengevoegde selectie wijkt af; transactie afbreken')
        cursor.execute('DELETE FROM public.selecties WHERE id=ANY(%s)', ([r['id'] for r in rows[1:]],))
        removed += cursor.rowcount
    return removed
