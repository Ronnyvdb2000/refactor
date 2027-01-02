"""Refresh sel_par once per closed UTC selection day, after upstream workflows.

Only the research tables are written; TradingAgents Bridge is excluded.
"""
import argparse
from contextlib import closing, nullcontext
from datetime import date, datetime, timedelta, timezone
from datetime import time as time_of_day
import json
import os
from pathlib import Path
import time
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

import yaml
from maintenance.source_repair_policy import manual_partial_repair

from maintenance.audit_workflows import weekly_slots
from maintenance.github_status import read_json


ROOT = Path(__file__).resolve().parents[1]
EXTRA_SOURCES = {
    'weekly_run.yml', 'weekly_run_x.yml', 'a_trade.yml', 'a_trade_q.yml',
}


def sources(root=ROOT):
    registry = root / "config/pipeline_sources.json"
    managed = json.loads(registry.read_text()) if registry.exists() else {}
    result = {}
    for path in sorted((root / '.github/workflows').glob('*.y*ml')):
        if not (path.name.startswith(('run_00', 'run_01')) or path.name in EXTRA_SOURCES):
            continue
        data = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        triggers = data.get('on') or {}
        result[path.name] = managed.get(path.name, [x['cron'] for x in triggers.get('schedule', [])])
    from common.source_policy import SourceSchedule, load_source_suspensions
    return SourceSchedule(result, load_source_suspensions(root))


def expected_starts(crons, cutoff, *, workflow=None):
    """Due UTC slots; reviewed daily price scans require an exchange session.

    Without a workflow this returns the nominal cron slots, also used to
    attribute actual attempts and retain failures on a closed market day.
    """
    # Include all scheduled strategies on the selection day, including morning scans.
    weekday = (cutoff.weekday() + 1) % 7
    slots = sorted({datetime(cutoff.year, cutoff.month, cutoff.day, hour, minute,
                            tzinfo=timezone.utc)
                   for cron in crons for day, hour, minute in weekly_slots(cron)
                   if day == weekday})
    if workflow is None:
        return slots
    from common.source_calendar import closed_source_slot
    return [slot for slot in slots if closed_source_slot(workflow, slot) is None]


# Versoepeling: na de laatste brontermijn (a_trade_q 15:20 UTC de volgende dag)
# wordt een onvolledige dag als 'partial' vrijgegeven, mits genoeg bronnen slaagden.
GAPS_FINAL_UTC = time_of_day(16, 0)
MAX_GAP_PERCENT = 30  # dus minstens 70% van de verwachte bronstarts geslaagd


def partial_ok(report, config, cutoff, now):
    """Mag deze dag ondanks ontbrekende of mislukte bronnen worden vrijgegeven?"""
    final = datetime.combine(cutoff + timedelta(days=1), GAPS_FINAL_UTC, timezone.utc)
    if report['active'] or now < final:
        return False
    expected = sum(len(expected_starts(crons, cutoff, workflow=name))
                   for name, crons in config.items())
    gaps = len(report['missing']) + len(report['failed_sources'])
    return expected > 0 and gaps * 100 <= expected * MAX_GAP_PERCENT


def readiness(config, runs, cutoff):
    from common.pipeline_cycle import matches
    missing, active, failures, recovered = [], [], [], []
    pending_full = {}
    market_closed = []
    day_start = datetime(cutoff.year, cutoff.month, cutoff.day, tzinfo=timezone.utc)
    day_end = day_start + timedelta(days=1)
    for name, crons in config.items():
        rows = [r for r in runs if r.get('path', '').split('/')[-1] == name
                and r.get('head_branch') == 'main']
        slots = []
        required = expected_starts(crons, cutoff, workflow=name)
        for due in expected_starts(crons, cutoff):
            # A late schedule can start after midnight. Do not mistake a morning run
            # for the later scheduled run of a workflow with multiple daily schedules.
            following = [x for x in expected_starts(crons, cutoff) if x > due]
            next_day_starts = expected_starts(crons, cutoff + timedelta(days=1))
            until = min(following) if following else (
                min(next_day_starts) if next_day_starts else day_end + timedelta(days=1))
            slots.append((due, until))
            candidates = [r for r in rows if matches(r, due, until)]
            if due not in required:
                from common.source_calendar import closed_source_slot
                market_closed.append(closed_source_slot(name, due))
            elif not candidates:
                missing.append(f'{name}@{due.isoformat()}')
        for run in rows:
            created = datetime.fromisoformat(run['created_at'].replace('Z', '+00:00'))
            if (run.get('display_title', '').startswith('Pipeline source | ')
                    and not any(matches(run, due, until) for due, until in slots)
                    and any(matches(run, due, day_end + timedelta(days=2))
                            for due in expected_starts(crons, cutoff + timedelta(days=1)))):
                continue  # Verified next-day cycle, including early active starts.
            next_starts=expected_starts(crons,cutoff+timedelta(days=1))
            cycle_end=min(next_starts) if next_starts else day_end+timedelta(hours=4,minutes=45)
            if created>=cycle_end and not any(matches(run, due, until) for due, until in slots):
                continue  # Next selection day's scans do not belong to this batch.
            if created < day_start:
                # A paused, never-published old Full collection cannot contribute
                # to this closed day: publication gets its actual decision date.
                # Keep its incompleteness visible; do not make an unscheduled day
                # wait for future observations. Running/publishing/uncertain scans
                # and scheduled Full days retain their existing strict gates.
                if (not slots and run.get('source_collection_only') is True
                        and name in ('run_01hoogl_full.yml', 'run_01beurssignfull.yml')):
                    pending_full[run['source_cycle_id']] = dict(
                        workflow=name, cycle_id=run['source_cycle_id'],
                        origin_run_id=run['source_origin_run_id'], status='paused_unpublished',
                        policy='paused_full_outside_scheduled_day_v1')
                    continue
                # An older still-active source also blocks; completed old runs don't.
                if run['status'] == 'completed':
                    continue
            if run['status'] != 'completed':
                active.append({'workflow': name, 'id': run['id'], 'status': run['status']})
            elif day_start <= created and run.get('conclusion') != 'success':
                # A centrally tagged previous-day attempt may finish after
                # midnight. Keep its failure on that cycle, not also on today.
                # Active runs still block above; untagged failures stay strict.
                if (run.get('display_title','').startswith('Pipeline source | ')
                        and not any(matches(run,due,until) for due,until in slots)):
                    continue
                failure = {'workflow': name, 'id': run['id'], 'conclusion': run.get('conclusion')}
                replacements = [other for other in rows
                    if other['status'] == 'completed' and other.get('conclusion') == 'success'
                    and datetime.fromisoformat(other['created_at'].replace('Z', '+00:00')) > created
                    and any(matches(run, due, until) and matches(other, due, until)
                            for due, until in slots)]
                if replacements:
                    failure['recovered_by'] = min(replacements, key=lambda r: (r['created_at'], r['id']))['id']
                    recovered.append(failure)
                else:
                    failures.append(failure)
    report = {'missing': missing, 'active': active, 'failed_sources': failures}
    if market_closed:
        report['market_closed_sources'] = market_closed
    if pending_full:
        report['pending_full_cycles'] = [pending_full[key] for key in sorted(pending_full)]
    suspended = getattr(config, 'suspended_sources', [])
    if suspended:
        report['suspended_sources'] = suspended
    if recovered:
        report['recovered_sources'] = sorted(recovered, key=lambda r: (r['workflow'], r['id']))
    proofs = {row['source_cycle_id']: row['source_manifest'] for row in runs
              if 'source_manifest' in row and row.get('path', '').split('/')[-1] in config}
    if proofs:
        report['source_manifests'] = [proofs[key] for key in sorted(proofs)]
    return report


def get_runs(repository, token, cutoff):
    rows = []
    # Include an extra day to catch older queued source runs. Paginate, never silently
    # declare readiness based on only the first 100 runs.
    since = (cutoff - timedelta(days=1)).isoformat()
    for page in range(1, 31):
        query = urlencode({'branch': 'main', 'created': '>=' + since,
                           'per_page': 100, 'page': page})
        url = f'https://api.github.com/repos/{quote(repository, safe="/")}/actions/runs?{query}'
        request = Request(url, headers={'Authorization': 'Bearer ' + token,
                                      'Accept': 'application/vnd.github+json',
                                      'X-GitHub-Api-Version': '2022-11-28'})
        batch = read_json(request, opener=urlopen)['workflow_runs']
        rows.extend(batch)
        if len(batch) < 100:
            return rows
    raise RuntimeError('Meer dan 3000 runs; broncontrole is niet volledig')


def durable_source_runs(runs, cutoff, *, connection=None):
    """A batch is not a completed, temporally available source snapshot."""
    from common.project_db import connect
    from common.source_manifest import project_source_runs
    # Preparation already restored a private read-only snapshot. Reuse that
    # connection instead of requesting a production runtime/writer.
    scope = closing(connect(connect_timeout=30)) if connection is None else nullcontext(connection)
    with scope as conn, conn:
        from psycopg2.extras import RealDictCursor
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT c.cycle_id,c.bot,c.origin_run_id,c.status,c.updated_at, "
                        "(SELECT min(observed_at) FROM public.source_bot_items i WHERE i.cycle_id=c.cycle_id) first_seen, "
                        "ARRAY(SELECT a.run_id FROM public.source_bot_attempts a WHERE a.cycle_id=c.cycle_id) attempts, "
                        "m.manifest,m.manifest_hash FROM public.source_bot_cycles c "
                        "LEFT JOIN public.source_bot_manifests m ON m.cycle_id=c.cycle_id")
            cycles = cur.fetchall()
    return project_source_runs(runs, cycles, cutoff)


def wait_for_sources(repository, token, cutoff, wait_minutes):
    deadline = time.monotonic() + wait_minutes * 60
    config = sources()
    while True:
        report = readiness(config, durable_source_runs(get_runs(repository, token, cutoff), cutoff), cutoff)
        if not report['missing'] and not report['active']:
            return report
        print(json.dumps(report), flush=True)
        if time.monotonic() >= deadline:
            if report['active']:
                raise RuntimeError('Bronruns zijn nog bezig; sel_par niet gewijzigd')
            # GitHub schedules can be skipped. Keep missing sources visible, just
            # like failed completed scans, while processing actual stored selections.
            return report
        time.sleep(30)


def completed_refresh(conn, cutoff):
    """A seeded day is not necessarily enriched AND released."""
    with conn.cursor() as cur:
        cur.execute('SELECT resultaat FROM public.sel_par_runs WHERE selecties_tot=%s', (cutoff,))
        row = cur.fetchone()
    result = row[0] if row else {}
    from common.run_manifest import validate_stored
    context=result.get('run_manifest')
    if not context or context.get('selection_cutoff') != cutoff.isoformat():
        return None
    try:
        validated = validate_stored(result,context)
        from maintenance.sel_par_seed import missing_selections
        with conn.cursor() as cur:
            if missing_selections(cur, cutoff):
                return None
        return validated
    except (ValueError,RuntimeError):
        return None


def release_input(conn, cutoff, *, require_sources=False):
    """Publish the central release atomically, after all checks and row updates."""
    from maintenance.sel_par_direct import publish_input_manifest
    from common.run_manifest import manifest_hash, sources_ready, source_coverage
    from psycopg2.extras import Json
    with conn.cursor() as cur:
        cur.execute('SELECT pg_try_advisory_xact_lock(741206,11)')
        if not cur.fetchone()[0]:
            raise RuntimeError('Scoring of verrijking is bezig; geen vrijgave')
        cur.execute('SELECT resultaat FROM public.sel_par_runs WHERE selecties_tot=%s FOR UPDATE',(cutoff,))
        row=cur.fetchone()
    result=row[0] if row else {}
    sources=result.get('bronruns')
    try:
        coverage=source_coverage(sources)
    except ValueError as exc:
        raise RuntimeError('Brononderdelen zijn nog niet volledig bevestigd; geen vrijgave') from exc
    require_source_coverage(sources, require_sources)
    parts=dict(selection_seed=bool(row),
               source_scans=True,
               feature_enrichment=result.get('enrichment',{}).get('complete_execution') is True)
    if not all(parts.values()):
        raise RuntimeError('Brononderdelen zijn nog niet volledig bevestigd; geen vrijgave')
    options = dict(required_parts=parts, source_coverage=coverage)
    if sources.get('source_manifests'):
        options['source_manifests'] = sources['source_manifests']
    context=publish_input_manifest(conn,cutoff,**options)
    if context is None:
        raise RuntimeError('Featuremanifest ontbreekt; geen vrijgave')
    with conn.cursor() as cursor:
        cursor.execute("UPDATE public.sel_par SET verrijking_status=verrijking_status || "
                       "jsonb_build_object('invoer_vrijgegeven',true) WHERE selectiedatum<=%s "
                       "AND coalesce(verrijking_status->>'invoer_vrijgegeven','false')<>'true'",(cutoff,))
        cursor.execute('UPDATE public.sel_par_runs SET resultaat=resultaat || %s WHERE selecties_tot=%s',
                       (Json(dict(input_released=True,data_ready=True,run_manifest=context,
                                  manifest_hash=manifest_hash(context))),cutoff))
        if cursor.rowcount != 1:
            raise RuntimeError('Dagregistratie ontbreekt; vrijgave teruggedraaid')


def require_source_coverage(report, required):
    from common.run_manifest import sources_ready
    if required and not sources_ready(report):
        raise RuntimeError('Onvolledige brondekking; geen verwerking of vrijgave')


def write_report(payload):
    output = Path('results/sel_par_refresh.json')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, default=str) + '\n')


def selection_cutoff(now, requested=None, stage_only=False):
    yesterday = now.astimezone(timezone.utc).date() - timedelta(days=1)
    cutoff = requested or yesterday
    if cutoff > yesterday:
        raise ValueError('Alleen afgesloten UTC-selectiedagen mogen worden verwerkt')
    if cutoff != yesterday and not stage_only:
        raise ValueError('Historisch herstel vereist --stage-only; geen live-vrijgave')
    return cutoff


def _run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--require-sources', action='store_true')
    parser.add_argument('--wait-minutes', type=int, default=120)
    parser.add_argument('--max-tickers', type=int, default=4000)
    parser.add_argument('--cutoff', type=date.fromisoformat)
    parser.add_argument('--stage-only', action='store_true',
                        help='Herstel opgeslagen invoer zonder manifest of live-vrijgave')
    parser.add_argument('--seed-only', action='store_true',
                        help='Alleen opgeslagen selecties overzetten; vereist --stage-only')
    args = parser.parse_args()
    # An operator pause narrows the reviewed source set; it must not also
    # authorize unrelated gaps via the legacy manual-repair partial mode.
    args.require_sources = args.require_sources or (
        not args.stage_only and bool(getattr(sources(), 'suspended_sources', []))
        and not manual_partial_repair(os.environ))
    if args.wait_minutes<0 or args.max_tickers<1:
        parser.error('Wachttijd moet >=0 zijn en max-tickers moet positief zijn')
    if args.seed_only and not args.stage_only:
        parser.error('--seed-only vereist --stage-only')
    # Workflow-created time is fixed so waiting across midnight cannot change cutoff.
    started = os.environ.get('REFRESH_STARTED_AT')
    now = datetime.fromisoformat(started.replace('Z', '+00:00')) if started else datetime.now(timezone.utc)
    cutoff = selection_cutoff(now, args.cutoff, args.stage_only)
    write_report(dict(status='checking_input',selecties_tot=cutoff,stage_only=args.stage_only))
    from common.project_db import connect
    if not args.force:
        with closing(connect(connect_timeout=30)) as conn, conn:
            completed = completed_refresh(conn, cutoff)
            from common.run_manifest import sources_ready
            if completed and args.require_sources and partial_ok(completed['bronruns'], sources(), cutoff, now):
                args.require_sources = False
            if (completed and (not args.require_sources or sources_ready(completed['bronruns']))
                    and completed['bronruns'].get('suspended_sources', [])
                    == getattr(sources(), 'suspended_sources', [])):
                if not args.stage_only:
                    release_input(conn, cutoff, require_sources=args.require_sources)
                output = Path('results/sel_par_refresh.json')
                output.parent.mkdir(exist_ok=True)
                output.write_text(json.dumps({'status': 'already_completed', 'selecties_tot': cutoff.isoformat()}) + '\n')
                print('Selectiedag al volledig verwerkt; alleen bevestigd manifest opnieuw gepubliceerd', flush=True)
                return
    report = wait_for_sources(os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'],
                              cutoff, args.wait_minutes)
    write_report(dict(status='checking_sources',selecties_tot=cutoff,stage_only=args.stage_only,bronruns=report))
    from common.run_manifest import source_coverage
    coverage = source_coverage(report)
    if args.require_sources and partial_ok(report, sources(), cutoff, now):
        args.require_sources = False
    require_source_coverage(report, args.require_sources)
    if coverage['status'] == 'partial':
        print('::warning::Gedeeltelijke brondekking; alleen beschikbare gecontroleerde selecties worden vrijgegeven', flush=True)
    # A completed but failed strategy can have stored partial selections. Preserve
    # those; record its failure rather than claiming the dataset is complete.
    for failure in report['failed_sources']:
        print('::warning::Bronrun niet geslaagd: ' + json.dumps(failure), flush=True)
    for missing in report['missing']:
        print('::warning::Bronrun ontbreekt: '+missing+'; alleen beschikbare selecties worden verwerkt',flush=True)
    from psycopg2.extras import Json
    seed_started = time.monotonic()
    with closing(connect(connect_timeout=30)) as conn, conn:
        conn.set_session(isolation_level='REPEATABLE READ')
        with conn.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = '15min'")
            cursor.execute("SET LOCAL lock_timeout = '30s'")
            cursor.execute('SELECT pg_try_advisory_xact_lock(741206,11)')
            if not cursor.fetchone()[0]:
                raise RuntimeError('Scoring of verrijking is nog bezig; sel_par niet gewijzigd')
            cursor.execute('SELECT resultaat FROM public.sel_par_runs WHERE selecties_tot=%s FOR UPDATE', (cutoff,))
            previous = cursor.fetchone()
            scoring = previous[0].get('scoring', {}) if previous else {}
            from maintenance.sel_par_seed import seed_selections
            result = seed_selections(cursor, cutoff, args.force, report)
            cursor.execute("UPDATE public.sel_par_runs SET resultaat=resultaat || %s WHERE selecties_tot=%s",
                           (Json({'input_released': False, 'data_ready': False, 'run_manifest': None, 'manifest_hash': None, 'scoring': scoring}), cutoff))
            # Preserve strategy-specific inputs inside sel_par for all readers.
            # This is ordinary row enrichment; no production function/schema change.
            snapshot_sql = ROOT / 'maintenance/sql/20261122_sel_par_selection_snapshots.sql'
            cursor.execute(snapshot_sql.read_text())
    result['seed_seconds'] = round(time.monotonic()-seed_started,3)
    print('sel_par seed completed: '+str(result['seed_seconds'])+' seconds',flush=True)
    if args.seed_only:
        write_report(dict(result,status='historical_seeded_not_released',selecties_tot=cutoff,
                          input_released=False,data_ready=False,bronruns=report))
        return
    from maintenance.sel_par_direct import enrich
    with closing(connect(connect_timeout=30)) as conn, conn:
        # A session-level lock spans per-ticker commits and all provider calls.
        with conn.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(741206,11)')
            if not cursor.fetchone()[0]:
                raise RuntimeError('Een directe sel_par-verrijking is al bezig')
        try:
            result['enrichment'] = enrich(conn, cutoff, max_tickers=args.max_tickers)
            result['pipeline_version'] = 3
            result['bronruns'] = report
            with conn.cursor() as cursor:
                cursor.execute('UPDATE public.sel_par_runs SET voltooid_op=clock_timestamp(), '
                               'resultaat=resultaat || %s WHERE selecties_tot=%s', (Json(result),cutoff))
            conn.commit()
        finally:
            conn.rollback()
            with conn.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_unlock(741206,11)')
            conn.commit()
    output = Path('results/sel_par_refresh.json')
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(result, indent=2, default=str) + '\n')
    print(json.dumps(result, default=str), flush=True)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a') as stream:
            stream.write('### sel_par\n\n```json\n' + json.dumps(result, indent=2, default=str) + '\n```\n')
    if not result['enrichment']['complete_execution']:
        raise SystemExit('Onvolledige verrijking; opgeslagen voortgang blijft behouden, zie rapport')
    if args.stage_only:
        write_report(dict(result,status='historical_staged_not_released',selecties_tot=cutoff,
                          input_released=False,data_ready=False))
        print('Historische invoer bijgewerkt; geen manifest of live-scoring vrijgegeven',flush=True)
        return
    with closing(connect(connect_timeout=30)) as conn, conn:
        release_input(conn, cutoff, require_sources=args.require_sources)


def main():
    # Early source/provider failures must leave an inspectable artifact too.
    output = Path('results/sel_par_refresh.json')
    output.unlink(missing_ok=True)
    try:
        return _run()
    except (Exception, SystemExit) as exc:
        if isinstance(exc, SystemExit) and exc.code in (0,None):
            raise
        payload = json.loads(output.read_text()) if output.exists() else {}
        payload.update(status='failed',error_type=type(exc).__name__,error=str(exc)[:1000],
                       failed_at=datetime.now(timezone.utc).isoformat())
        write_report(payload)
        summary=os.environ.get('GITHUB_STEP_SUMMARY')
        if summary:
            with open(summary,'a') as stream:
                stream.write('### sel_par geblokkeerd\n\n```json\n'+json.dumps(payload,indent=2,default=str)+'\n```\n')
        raise


if __name__ == '__main__':
    main()
