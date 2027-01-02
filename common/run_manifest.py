"""Central Supabase release contract, stored in sel_par_runs.resultaat.

Artifact provenance alone cannot authorize a consumer. The exact manifest must
still be released in PostgreSQL, under the same lock used by the producer.
"""
from contextlib import contextmanager
from datetime import date, timedelta
import hashlib
import json

MIN_COVERAGE = .80
PARTS = ('selection_seed', 'source_scans', 'feature_enrichment')


def manifest_hash(context):
    return hashlib.sha256(json.dumps(context,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def validate_release(context):
    # Logica ongewijzigd. Elke weigering draagt nu een korte reden, zodat de melding zegt
    # welke voorwaarde faalde (de generieke tekst bleef als voorvoegsel behouden).
    try:
        if context['schema_version'] != 2 or context['data_ready'] is not True:
            raise ValueError('schema_version/data_ready')
        readiness = context['readiness']
        if any(readiness['required_parts'].get(k) is not True for k in PARTS):
            raise ValueError('required_parts onvolledig: ' + json.dumps(readiness['required_parts'], sort_keys=True))
        if 'source_coverage' in readiness:
            coverage = readiness['source_coverage']
            if coverage != source_coverage(coverage):
                raise ValueError('source_coverage inconsistent')
        counts = readiness['coverage_by_selection_date']
        if not counts or readiness['latest_selection_date'] != max(counts):
            raise ValueError('latest_selection_date ' + str(readiness['latest_selection_date'])
                             + ' is niet de nieuwste dag in de dekking')
        latest = date.fromisoformat(readiness['latest_selection_date'])
        cutoff = date.fromisoformat(context['selection_cutoff'])
        from .source_manifest import validate_manifest
        for proof in readiness.get('source_manifests', []):
            validate_manifest(proof['manifest'], proof['manifest_hash'], cutoff)
        from .selection_dates import technical_date
        # Een dag zonder enige open beurs heeft geen selecties om te dekken.
        oldest = technical_date(cutoff)
        closed = set(readiness.get('market_closed_days', []))
        while oldest.isoformat() in closed and oldest > cutoff - timedelta(days=3):
            oldest = technical_date(oldest - timedelta(days=1))
        if not oldest <= latest <= cutoff:
            raise ValueError('peildatum ' + str(latest) + ' valt buiten technische dag..cutoff ' + str(cutoff))
        valid_total = 0
        for day, values in counts.items():
            if not cutoff-timedelta(days=3) <= date.fromisoformat(day) <= cutoff:
                raise ValueError('dag ' + str(day) + ' valt buiten cutoff-3 dagen..cutoff ' + str(cutoff))
            total, valid, excluded, pending = (values[k] for k in ('expected_tickers','valid_tickers','excluded_tickers','pending_tickers'))
            if any(type(v) is not int or v < 0 for v in (total,valid,excluded,pending)):
                raise ValueError('dag ' + str(day) + ': ongeldige aantallen')
            if not total or total != valid+excluded+pending or pending:
                raise ValueError('dag ' + str(day) + f': verwacht={total} geldig={valid} uitgesloten={excluded} openstaand={pending}')
            valid_total += valid
        values = counts[readiness['latest_selection_date']]
        ratio = readiness['minimum_coverage']
        from .feature_coverage import release_floor
        floor = release_floor(context)
        if type(ratio) not in (float,int) or not floor <= ratio <= 1:
            raise ValueError('minimum_coverage ' + str(ratio) + ' ongeldig')
        if values['valid_tickers']/values['expected_tickers'] < ratio:
            raise ValueError('dekking nieuwste dag onder ' + str(ratio))
        if context['rows_written'] != valid_total:
            raise ValueError(f"rows_written={context['rows_written']} wijkt af van som geldige tickers={valid_total}")
    except (KeyError,TypeError,ValueError,AttributeError,ZeroDivisionError) as error:
        detail = str(error) if type(error) is ValueError and str(error) else type(error).__name__ + ' ' + str(error)
        raise ValueError('Supabase-vrijgave mist complete onderdelen, geldige peildatum of minimale tickerdekking: '
                         + detail) from None
    return context


def sources_ready(report):
    return isinstance(report,dict) and all(isinstance(report.get(k),list) and not report[k]
        for k in ('missing','active','failed_sources'))


def source_coverage(report):
    """Freeze source gaps; active or malformed input is never releasable."""
    keys = ('missing', 'active', 'failed_sources')
    if not isinstance(report, dict) or any(not isinstance(report.get(k), list) for k in keys):
        raise ValueError('Bronrapport ontbreekt of is ongeldig')
    if report['active']:
        raise ValueError('Bronruns zijn nog bezig; geen vrijgave')
    suspended = report.get('suspended_sources', [])
    if (not isinstance(suspended, list) or any(
            not isinstance(row, dict) or set(row) != {'workflow', 'reason', 'policy_id'}
            or any(not isinstance(value, str) or not value.strip() for value in row.values())
            for row in suspended)
            or len({row['workflow'] for row in suspended}) != len(suspended)):
        raise ValueError('Bronpauzes ontbreken of zijn ongeldig')
    pending = report.get('pending_full_cycles', [])
    if (not isinstance(pending, list) or any(
            not isinstance(row, dict)
            or set(row) != {'workflow', 'cycle_id', 'origin_run_id', 'status', 'policy'}
            or row['workflow'] not in ('run_01hoogl_full.yml', 'run_01beurssignfull.yml')
            or row['status'] != 'paused_unpublished'
            or row['policy'] != 'paused_full_outside_scheduled_day_v1'
            or any(not isinstance(value, str) or not value.strip() for value in row.values())
            or not row['origin_run_id'].isdigit() or int(row['origin_run_id']) < 1 for row in pending)
            or len({row['cycle_id'] for row in pending}) != len(pending)):
        raise ValueError('Ongeldige onafgeronde Full-cycli')
    closed = report.get('market_closed_sources', [])
    if closed:
        from datetime import datetime
        from common.source_calendar import DAILY_PRICE_SOURCES, POLICY
        if (not isinstance(closed, list) or any(
                not isinstance(row, dict) or set(row) != {'workflow', 'slot', 'policy'}
                or any(not isinstance(value, str) or not value for value in row.values())
                or row['workflow'] not in DAILY_PRICE_SOURCES or row['policy'] != POLICY
                for row in closed)):
            raise ValueError('Ongeldige bronkalenderverantwoording')
        try:
            if any(datetime.fromisoformat(row['slot']).tzinfo is None for row in closed):
                raise ValueError()
            if len({(row['workflow'], row['slot']) for row in closed}) != len(closed):
                raise ValueError()
        except (ValueError, TypeError):
            raise ValueError('Ongeldige bronkalenderverantwoording') from None
    elif not isinstance(closed, list):
        raise ValueError('Ongeldige bronkalenderverantwoording')
    result = dict(policy='available_valid_selections_v1',
                  status='complete' if sources_ready(report) and not suspended and not pending else 'partial',
                  **{k: report[k] for k in keys})
    if suspended:
        result['suspended_sources'] = suspended
    if pending:
        result['pending_full_cycles'] = pending
    if closed:
        result['market_closed_sources'] = closed
    return result


def assert_ready(conn, context):
    """Caller must hold shared/exclusive advisory lock (741206,11)."""
    validate_release(context)
    with conn.cursor() as cur:
        cur.execute('SELECT resultaat FROM public.sel_par_runs WHERE selecties_tot=%s',
                    (context['selection_cutoff'],))
        row = cur.fetchone()
    result = row[0] if row else {}
    return validate_stored(result,context)


def validate_stored(result, context):
    validate_release(context)
    sources=result.get('bronruns')
    coverage = context['readiness'].get('source_coverage')
    try:
        accepted = sources_ready(sources) if coverage is None else source_coverage(sources) == coverage
    except ValueError:
        accepted = False
    if (not accepted
            or sources.get('source_manifests', []) != context['readiness'].get('source_manifests', [])
            or result.get('input_released') is not True or result.get('data_ready') is not True
            or result.get('enrichment',{}).get('complete_execution') is not True
            or result.get('run_manifest') != context
            or result.get('manifest_hash') != manifest_hash(context)):
        raise RuntimeError('Exacte bronrun is niet (meer) vrijgegeven in Supabase; geen vervolgstap gestart')
    return result


@contextmanager
def ready_input(conn, context):
    locked = False
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT pg_try_advisory_lock_shared(741206,11)')
            locked = cur.fetchone()[0]
        if not locked:
            raise RuntimeError('sel_par wordt bijgewerkt; geen vervolgstap gestart')
        # Release MVCC snapshot/transaction, while retaining the session lock.
        conn.commit()
        assert_ready(conn,context)
        conn.commit()
        yield
    finally:
        conn.rollback()
        if locked:
            with conn.cursor() as cur:
                cur.execute('SELECT pg_advisory_unlock_shared(741206,11)')
            conn.commit()
