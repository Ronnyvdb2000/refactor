"""Read-only inspection of actual canonical coverage in the prepared R2 database."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from common.project_db import current_runtime
from maintenance.sel_par_seed import missing_selections


def inspect(conn, cutoff):
    from psycopg2.extras import RealDictCursor
    from maintenance.sel_par_direct import REQUIRED, snapshot_rejection_reasons, finite
    from common.run_manifest import validate_stored
    report = dict(backend='r2', cutoff=str(cutoff), status='checking', coverage={}, rejected=[])
    with conn.cursor() as cur:
        report['missing_selections'] = [dict(ticker=t, date=str(d)) for t,d in missing_selections(cur,cutoff)]
        cur.execute('SELECT resultaat FROM public.sel_par_runs WHERE selecties_tot=%s',(cutoff,))
        row=cur.fetchone()
    result=row[0] if row else {}
    context=result.get('run_manifest')
    try:
        if not context or context.get('selection_cutoff') != str(cutoff):
            raise ValueError('Geen vrijgavemanifest voor deze selectiedag')
        validate_stored(result,context)
        report['stored_release_valid']=True
    except (ValueError,RuntimeError) as error:
        report['stored_release_valid']=False
        report['release_error']=str(error)
    columns=','.join('p.tech_'+name for name in REQUIRED)
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT s.ticker,s.datum,p.koers_selectiedatum,p.verrijking_status, '
                    '(p.ticker IS NOT NULL) selection_seeded, '
                    'coalesce(p.tech_koersdatum::text,p.datum) bar_datum,'+columns+
                    ' FROM (SELECT DISTINCT ticker,datum FROM public.selecties '
                    "WHERE position('/' in ticker)=0 AND datum::date BETWEEN %s AND %s) s "
                    'LEFT JOIN public.sel_par p ON p.ticker=s.ticker AND p.datum=s.datum',
                    (cutoff-timedelta(days=3),cutoff))
        for row in cur.fetchall():
            reasons=snapshot_rejection_reasons(row)
            counts=report['coverage'].setdefault(str(row['datum']),dict(expected=0,valid=0,rejected=0,pending=0))
            counts['expected']+=1
            counts['valid']+=int(not reasons)
            counts['rejected']+=int(bool(reasons))
            status=row.get('verrijking_status') or {}
            quote=finite(row.get('koers_selectiedatum'))
            confirmed=row['selection_seeded'] and (not reasons or bool(status.get('geprobeerd_op') or status.get('data_review')) or quote is None or quote<=0)
            counts['pending']+=int(not confirmed)
            if reasons:
                report['rejected'].append(dict(ticker=row['ticker'],date=str(row['datum']),reasons=reasons))
    coverage=report['coverage']
    latest=coverage[max(coverage)] if coverage else None
    quality=bool(latest and latest['valid']/latest['expected']>=.80 and
                 not any(day['pending'] for day in coverage.values()))
    report['status']='passed' if (not report['missing_selections'] and report['stored_release_valid'] and quality) else 'blocked'
    return report


def main():
    runtime=current_runtime()
    if runtime is None:
        raise RuntimeError('Database health check requires prepared R2')
    cutoff=(datetime.now(timezone.utc)-timedelta(days=1)).date()
    with closing(runtime.connect()) as conn:
        conn.set_session(readonly=True)
        report=inspect(conn,cutoff)
        conn.rollback()
    path=Path('results/project_r2_health.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,indent=2)+'\n')
    print('Project R2 database health: '+json.dumps(report),flush=True)
    if report['status']!='passed':
        raise RuntimeError('R2 databasehercontrole geblokkeerd; zie project_r2_health.json')


if __name__=='__main__':
    main()
