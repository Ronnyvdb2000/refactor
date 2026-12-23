"""Daily BeursSignalen decisions use availability day, retaining quote dates."""
from dataclasses import asdict
from datetime import date, datetime, timezone
import json
from pathlib import Path
import os

from common.source_manifest import moment, digest
from maintenance import source_scan_checkpoint as checkpoint
from maintenance.source_bot import encode, decode
from maintenance.project_r2_combi import identity
from maintenance.source_day_snapshot import guard_publication as guard_day_snapshot
from strats import bot_01beurssign as engine

MODUS_CFG = {'live': dict(engine.MODUS_CFG['live'],
                         selection_date_policy='utc_decision_day_v1')}
_report = None
CHECKPOINT = Path("prepared-source/beurssign_checkpoint.json")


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
    _report = None
    if mode != 'live':
        raise ValueError('Prepared BeursSignalen supports live scans only')
    if identity()['GITHUB_RUN_ATTEMPT'] != '1':
        raise ValueError('BeursSignalen preparation requires a new workflow dispatch, not a rerun')
    started = datetime.now(timezone.utc)
    slot = os.getenv('SOURCE_PIPELINE_SLOT')
    if slot and moment(slot).date() != started.date():
        raise ValueError('BeursSignalen source slot belongs to another UTC day; no provider requests')
    from maintenance.project_r2_source_live import inputs
    captured = inputs(engine)
    CHECKPOINT.unlink(missing_ok=True)
    records, origin = {}, identity()
    if os.getenv('SOURCE_RESUME_RUN_ID'):
        context = json.loads(checkpoint.CONTEXT.read_text())
        if context['identity']['GITHUB_RUN_ID'] != os.environ['SOURCE_RESUME_RUN_ID']:
            raise ValueError('Resume context belongs to a different requested run')
        saved = checkpoint.load_checkpoint(Path('resume-source/beurssign_checkpoint.json'),
            expected_identity=context['identity'], inputs=captured, now=started, bot='beurssign')
        records, origin = saved['records'], saved['origin_identity']
    cached, observed, selections = {}, {}, []
    for key, row in records.items():
        ticker, us = json.loads(key)
        signal = engine.BeursSigSignaal(**decode(row['signal'])) if row['signal'] is not None else None
        if signal is not None and (signal.ticker != ticker or signal.is_us is not us):
            raise ValueError('Checkpoint signal belongs to a different ticker or market')
        cached[ticker, us] = signal
        observed[ticker, us] = row['observed_at']
    resumed = len(cached)
    limited = False
    exchange_us = {engine.label_voor(filename): engine.is_us_beurs(filename)
                   for filename in engine.bouw_bestandslijst(engine.MODUS_CFG['live']['bestand_suffix'])}

    def analyse(ticker, cfg, us):
        nonlocal limited
        if (ticker, us) in cached:
            if cached[ticker, us] is None:
                raise engine.DataUnavailable('Eerder vastgestelde ontbrekende brondata')
            return cached[ticker, us]
        try:
            result = engine.analyse_with_cooldown(ticker, cfg, us)
        except (engine.YFRateLimitError, engine.YahooRateLimited):
            limited = True
            raise
        except engine.DataUnavailable:
            result = None
            record(ticker, us, result)
            raise
        record(ticker, us, result)
        return result

    def record(ticker, us, result):
        observed[ticker, us] = datetime.now(timezone.utc).isoformat()
        records[json.dumps([ticker, us])] = dict(
            signal=encode(asdict(result)) if result is not None else None,
            observed_at=observed[ticker, us])
        cached[ticker, us] = result

    def selection(**row):
        selections.append(row)
        return True

    error, outcome = None, None
    try:
        outcome = engine.run_engine('live', store_selection=selection,
                                    telegram=telegram, email=email, analyse=analyse)
    except RuntimeError as caught:
        error = caught
    available = datetime.now(timezone.utc)
    if available.date() != started.date() or inputs(engine) != captured:
        raise ValueError('BeursSignalen day or inputs changed during collection')
    if limited:
        checkpoint.save_checkpoint(records=records, inputs=captured, origin=origin,
            now=available, bot='beurssign', path=CHECKPOINT)
        raise checkpoint.PreparationPaused('BeursSignalen paused for Yahoo; checkpoint saved; no publication')
    if error is not None:
        raise ValueError('BeursSignalen collection failed; no publication; inspect scan diagnosis') from error
    prepared = []
    for row in selections:
        signal_day = date.fromisoformat(str(row['datum']))
        if signal_day > available.date():
            raise ValueError('BeursSignalen signal date is in the future')
        parameters = dict(row.get('parameters') or {})
        parameters.update(source_signal_date=signal_day.isoformat(),
            source_observed_at=observed[row['ticker'], exchange_us[row['beurs']]],
            source_available_at=available.isoformat(), source_origin_run_id=origin['GITHUB_RUN_ID'])
        prepared.append(dict(row, datum=available.date().isoformat(), parameters=parameters))
    # Validate the entire collection before forwarding even its first selection.
    for row in prepared:
        store_selection(**row)
    first = min((moment(r['observed_at']) for r in records.values()), default=started)
    _report = dict(origin_identity=origin, resumed_observations=resumed,
                   first_observed_at=first.isoformat(), observations_hash=digest(records),
                   decision_date=available.date().isoformat(),
                   available_at=available.isoformat(),
                   selection_date_policy='utc_decision_day_v1')
    return outcome


def prepared_report():
    return _report


def validate_prepared(payload):
    report = payload['scan_report']
    available = moment(report['available_at'])
    origin = report['origin_identity']
    first = moment(report['first_observed_at'])
    if (origin['GITHUB_SHA'] != payload['identity']['GITHUB_SHA']
            or origin['GITHUB_RUN_ATTEMPT'] != '1'
            or not str(origin['GITHUB_RUN_ID']).isdigit()
            or first.date().isoformat() != payload['day']
            or first > available
            or report['decision_date'] != payload['day']
            or available.date().isoformat() != payload['day']
            or report['selection_date_policy'] != 'utc_decision_day_v1'
            or not moment(payload['started_at']) <= available <= moment(payload['completed_at'])):
        raise ValueError('Invalid BeursSignalen decision provenance')
    for row in payload['rows']:
        parameters = row['parameters']
        if (row['datum'] != payload['day']
                or parameters['source_available_at'] != report['available_at']
                or parameters['source_origin_run_id'] != origin['GITHUB_RUN_ID']
                or date.fromisoformat(parameters['source_signal_date']) > available.date()
                or not first <= moment(parameters['source_observed_at']) <= available):
            raise ValueError('Invalid BeursSignalen selection availability')


def guard_publication(cursor, payload, rows):
    validate_prepared(payload)
    guard_day_snapshot(cursor, payload, rows)
