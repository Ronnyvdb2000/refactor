"""Preserve successful daily analyses across a verified, same-day Yahoo pause."""
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os

from common.source_manifest import digest, moment
from maintenance import source_scan_checkpoint as checkpoint
from maintenance.project_r2_combi import identity
from maintenance.source_bot import encode, decode
from strats import bot_01hoogl as engine

MODUS_CFG = engine.MODUS_CFG
_report = None


def bouw_bestandslijst(suffix):
    return engine.bouw_bestandslijst(suffix)


def label_voor(filename):
    return engine.label_voor(filename)


def load_tickers_from_file(filename):
    return engine.load_tickers_from_file(filename)


def send_telegram_report(body):
    return engine.send_telegram_report(body)


def send_email(subject, body):
    return engine.send_email(subject, body)


def run_engine(mode, *, store_selection, telegram, email):
    global _report
    if mode != 'live':
        raise ValueError('Prepared Hoogland supports live scans only')
    if identity()['GITHUB_RUN_ATTEMPT'] != '1':
        raise ValueError('Hoogland preparation requires a new workflow dispatch, not a rerun')
    from maintenance.project_r2_source_live import inputs
    captured = inputs(engine)
    started = datetime.now(timezone.utc)
    slot = os.getenv('SOURCE_PIPELINE_SLOT')
    if slot and moment(slot).date() != started.date():
        raise ValueError('Hoogland source slot belongs to another UTC day; no provider requests')
    checkpoint.CHECKPOINT.unlink(missing_ok=True)
    records, origin = {}, identity()
    _report = None
    if os.getenv('SOURCE_RESUME_RUN_ID'):
        context = json.loads(checkpoint.CONTEXT.read_text())
        if context['identity']['GITHUB_RUN_ID'] != os.environ['SOURCE_RESUME_RUN_ID']:
            raise ValueError('Resume context belongs to a different requested run')
        saved = checkpoint.load_checkpoint(checkpoint.RESUME,
            expected_identity=context['identity'], inputs=captured, now=started)
        records, origin = saved['records'], saved['origin_identity']
    # Decode and check all records before making provider calls or selections.
    cached = {}
    for ticker, row in records.items():
        signal = engine.HooglSignaal(**decode(row['signal'])) if row['signal'] is not None else None
        if signal is not None and signal.ticker != ticker:
            raise ValueError('Checkpoint signal belongs to a different ticker')
        cached[ticker] = signal
    resumed = len(cached)
    company_cache = None
    if os.getenv('SHARED_COMPANY_INFO') == '1':
        from common.backtest_storage import store
        from common.shared_company_info import CompanyInfo
        value = store()
        company_cache = CompanyInfo(value.client, value.bucket)
    limited = False
    def analyse(ticker, cfg, fx_cache):
        nonlocal limited
        if ticker in cached:
            return cached[ticker], False
        options = {}
        if company_cache is not None:
            options['info_loader'] = lambda name: company_cache.get(name, lambda: engine.yf.Ticker(name).info or {})
        signal, throttled = engine.analyse_met_herpoging(ticker, cfg, fx_cache, **options)
        if throttled:
            limited = True
            return None, True
        records[ticker] = dict(signal=encode(asdict(signal)) if signal is not None else None,
                               observed_at=datetime.now(timezone.utc).isoformat())
        cached[ticker] = signal
        return signal, False
    selections = []
    def selection(**row):
        selections.append(row)
        return True
    error, outcome = None, None
    try:
        outcome = engine.run_engine('live', store_selection=selection,
                                    telegram=telegram, email=email, analyse=analyse)
    except RuntimeError as caught:
        error = caught
    finally:
        if company_cache is not None:
            try:
                company_cache.flush()
            except Exception as cache_error:
                # Cache persistence must not discard the source's resumable work.
                print('Company cache persistence failed: '+type(cache_error).__name__+
                      '; source checkpoint and publication guards remain active', flush=True)
            print('Company cache: '+json.dumps(dict(provider='yahoo', metrics=company_cache.metrics,
                                                    storage=company_cache.storage.metrics)), flush=True)
    completed = datetime.now(timezone.utc)
    if completed.date() != started.date() or inputs(engine) != captured:
        raise ValueError('Hoogland day or inputs changed during collection')
    if limited:
        checkpoint.save_checkpoint(records=records, inputs=captured, origin=origin, now=completed)
        raise checkpoint.PreparationPaused('Hoogland paused for Yahoo; checkpoint saved; no publication')
    if error is not None:
        raise ValueError('Hoogland collection failed; no publication; inspect scan diagnosis') from error
    for row in selections:
        parameters = dict(row.get('parameters') or {})
        if company_cache is not None and row['ticker'] in company_cache.entries:
            parameters.update(source_company_info_provider='yahoo',
                source_company_info_retrieved_at=company_cache.entries[row['ticker']]['retrieved_at'])
        parameters.update(source_observed_at=records[row['ticker']]['observed_at'],
                          source_available_at=completed.isoformat(),
                          source_origin_run_id=origin['GITHUB_RUN_ID'])
        store_selection(**dict(row, parameters=parameters))
    times = [moment(row['observed_at']) for row in records.values()]
    _report = dict(origin_identity=origin, resumed_observations=resumed,
        new_observations=len(records)-resumed, observations_hash=digest(records),
        first_observed_at=min(times).isoformat() if times else None,
        last_observed_at=max(times).isoformat() if times else None,
        available_at=completed.isoformat())
    return outcome


def prepared_report():
    return _report



# Shared whole-day guard; keep the public adapter hook stable.


def guard_publication(cursor, payload, rows):
    """Retain an earlier coherent whole-day decision; never merge two scans."""
    from common.source_manifest import moment
    cursor.execute("SELECT ticker,datum,beurs,parameters->>'source_origin_run_id', "
                   "parameters->>'source_available_at' FROM public.selecties "
                   "WHERE strategie=%s AND datum=%s",
                   (payload['inputs']['config']['strategie'], payload['day']))
    existing = cursor.fetchall()
    if not existing:
        return None
    provenance = {(origin, available) for _, _, _, origin, available in existing}
    keys = {(ticker, str(day), exchange) for ticker, day, exchange, _, _ in existing}
    if len(provenance) != 1 or len(keys) != len(existing):
        raise ValueError('Existing day snapshot has mixed or duplicate provenance; review required')
    origin, available = next(iter(provenance))
    try:
        if (not origin or not str(origin).isdigit() or not available
                or moment(available).date().isoformat() != payload['day']
                or moment(available) > moment(payload['scan_report']['available_at'])):
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError('Existing day snapshot provenance is unverified; review required') from None
    return dict(status='retained_existing_day', rows_retained=len(existing),
                source_origin_run_id=origin, source_available_at=available)
