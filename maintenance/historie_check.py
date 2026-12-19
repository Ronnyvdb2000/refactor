"""Alleen-lezen historiecontrole voor de portefeuillelaag (EUR-tickers).

Draait binnen maintenance.project_r2_run (SUPABASE_DB_URL wijst dan naar de
tijdelijke lokale PostgreSQL). Schrijft NIETS naar de database; resultaten
gaan naar results/historie_check.json en results/historie_check.md.
Kolommen worden eerst opgevraagd, zodat niets op een gok wordt uitgevoerd.
"""
import json
import os
from pathlib import Path

from common.project_db import connect

# Benadering: EUR-notering op basis van het Yahoo-suffix (.I en .IR beide, Ierland).
EUR = r'\.(BR|AS|PA|LU|MI|MC|HE|LS|DE|F|VI|I|IR)$'
HORIZONS = ('5d', '10d', '20d', '30d', '60d')
GROEP = "CASE WHEN ticker ~ %s THEN 'EUR' ELSE 'overig' END"


def kolommen(cur, tabel):
    cur.execute("SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name=%s", (tabel,))
    return {r[0] for r in cur.fetchall()}


def scores(cur):
    cols = kolommen(cur, 'xgboost_scores')
    if not {'ticker', 'datum', 'model_versie'} <= cols:
        return {'status': 'kolommen ontbreken', 'aanwezig': sorted(cols), 'rijen': []}
    hor = 'horizon' if 'horizon' in cols else "'n.v.t.'"
    cur.execute(
        f"SELECT {hor}, model_versie, {GROEP}, COUNT(*), COUNT(DISTINCT datum), "
        "COUNT(DISTINCT ticker), MIN(datum::text), MAX(datum::text) "
        "FROM public.xgboost_scores GROUP BY 1,2,3 ORDER BY 1,2,3", (EUR,))
    return {'status': 'ok', 'horizon_kolom': 'horizon' in cols,
            'rijen': [list(r) for r in cur.fetchall()]}


def rendementen(cur):
    cols = kolommen(cur, 'forward_returns')
    hs = [h for h in HORIZONS if 'fwd_ret_' + h in cols]
    if not {'ticker', 'datum'} <= cols or not hs:
        return {'status': 'kolommen ontbreken', 'aanwezig': sorted(cols), 'horizons': [], 'rijen': []}
    delen = ", ".join(
        f"COUNT(DISTINCT ticker||'|'||datum::text) FILTER (WHERE fwd_ret_{h} IS NOT NULL), "
        f"COUNT(DISTINCT datum) FILTER (WHERE fwd_ret_{h} IS NOT NULL)" for h in hs)
    cur.execute(f"SELECT {GROEP}, {delen} FROM public.forward_returns GROUP BY 1 ORDER BY 1", (EUR,))
    return {'status': 'ok', 'horizons': hs, 'rijen': [list(r) for r in cur.fetchall()]}


def tekst(res):
    regels = ['HISTORIE-CHECK (alleen lezen)', '', 'xgboost_scores: horizon | versie | groep | scores | datums | tickers | eerste | laatste']
    if res['scores']['status'] != 'ok':
        regels.append('  ' + res['scores']['status'])
    for r in res['scores']['rijen']:
        regels.append('  ' + ' | '.join(str(x) for x in r))
    regels += ['', 'forward_returns (gerijpt): groep | per horizon: selecties / datums']
    if res['rendementen']['status'] != 'ok':
        regels.append('  ' + res['rendementen']['status'])
    hs = res['rendementen']['horizons']
    for r in res['rendementen']['rijen']:
        paren = ', '.join(f"{h}: {r[1 + 2 * i]}/{r[2 + 2 * i]}" for i, h in enumerate(hs))
        regels.append(f"  {r[0]} | {paren}")
    regels += ['', 'EUR = suffix-benadering; een notering kan in een andere valuta handelen.']
    return '\n'.join(regels)


def main():
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute('SET TRANSACTION READ ONLY')
        res = {'scores': scores(cur), 'rendementen': rendementen(cur)}
    finally:
        conn.rollback()
        conn.close()
    uit = Path('results')
    uit.mkdir(parents=True, exist_ok=True)
    (uit / 'historie_check.json').write_text(json.dumps(res, indent=2, default=str) + '\n')
    md = tekst(res)
    (uit / 'historie_check.md').write_text(md + '\n')
    print(md)
    samenvatting = os.environ.get('GITHUB_STEP_SUMMARY')
    if samenvatting:
        with open(samenvatting, 'a', encoding='utf-8') as f:
            f.write('```\n' + md + '\n```\n')


if __name__ == '__main__':
    main()
