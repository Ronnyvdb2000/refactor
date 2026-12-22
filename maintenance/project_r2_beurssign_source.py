"""Daily BeursSignalen decisions use availability day, retaining quote dates."""
from datetime import date, datetime, timezone
import os

from common.source_manifest import moment
from maintenance.project_r2_combi import identity
from maintenance.source_day_snapshot import guard_publication as guard_day_snapshot
from strats import bot_01beurssign as engine

MODUS_CFG = {'live': dict(engine.MODUS_CFG['live'],
                         selection_date_policy='utc_decision_day_v1')}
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
    _report = None
    if mode != 'live':
        raise ValueError('Prepared BeursSignalen supports live scans only')
    started = datetime.now(timezone.utc)
    slot = os.getenv('SOURCE_PIPELINE_SLOT')
    if slot and moment(slot).date() != started.date():
        raise ValueError('BeursSignalen source slot belongs to another UTC day; no provider requests')
    from maintenance.project_r2_source_live import inputs
    captured = inputs(engine)
    observed, selections = {}, []
    exchange_us = {engine.label_voor(filename): engine.is_us_beurs(filename)
                   for filename in engine.bouw_bestandslijst(engine.MODUS_CFG['live']['bestand_suffix'])}

    def analyse(ticker, cfg, us):
        result = engine.analyse_with_cooldown(ticker, cfg, us)
        observed[ticker, us] = datetime.now(timezone.utc).isoformat()
        return result

    def selection(**row):
        selections.append(row)
        return True

    try:
        outcome = engine.run_engine('live', store_selection=selection,
                                    telegram=telegram, email=email, analyse=analyse)
    except RuntimeError as error:
        # Do not freeze a partial day after provider or processing failure.
        raise ValueError('BeursSignalen collection failed; no publication; inspect scan diagnosis') from error
    available = datetime.now(timezone.utc)
    if available.date() != started.date() or inputs(engine) != captured:
        raise ValueError('BeursSignalen day or inputs changed during collection')
    prepared = []
    for row in selections:
        signal_day = date.fromisoformat(str(row['datum']))
        if signal_day > available.date():
            raise ValueError('BeursSignalen signal date is in the future')
        parameters = dict(row.get('parameters') or {})
        parameters.update(source_signal_date=signal_day.isoformat(),
            source_observed_at=observed[row['ticker'], exchange_us[row['beurs']]],
            source_available_at=available.isoformat(), source_origin_run_id=identity()['GITHUB_RUN_ID'])
        prepared.append(dict(row, datum=available.date().isoformat(), parameters=parameters))
    # Validate the entire collection before forwarding even its first selection.
    for row in prepared:
        store_selection(**row)
    _report = dict(origin_identity=identity(), decision_date=available.date().isoformat(),
                   available_at=available.isoformat(),
                   selection_date_policy='utc_decision_day_v1')
    return outcome


def prepared_report():
    return _report


def validate_prepared(payload):
    report = payload['scan_report']
    available = moment(report['available_at'])
    if (report['origin_identity'] != payload['identity']
            or report['decision_date'] != payload['day']
            or available.date().isoformat() != payload['day']
            or report['selection_date_policy'] != 'utc_decision_day_v1'
            or not moment(payload['started_at']) <= available <= moment(payload['completed_at'])):
        raise ValueError('Invalid BeursSignalen decision provenance')
    for row in payload['rows']:
        parameters = row['parameters']
        if (row['datum'] != payload['day']
                or parameters['source_available_at'] != report['available_at']
                or parameters['source_origin_run_id'] != payload['identity']['GITHUB_RUN_ID']
                or date.fromisoformat(parameters['source_signal_date']) > available.date()
                or not moment(payload['started_at']) <= moment(parameters['source_observed_at']) <= available):
            raise ValueError('Invalid BeursSignalen selection availability')


def guard_publication(cursor, payload, rows):
    validate_prepared(payload)
    guard_day_snapshot(cursor, payload, rows)
