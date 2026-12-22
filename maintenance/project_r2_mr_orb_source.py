"""MR ORB adapter for the checked prepare/publish/notify source protocol."""
import json
from pathlib import Path

from strats import bot_00mr as engine


def configuration():
    return dict(bestand_suffix='x', strategie='bot_00mr_orb', top_n=20000,
                max_prepared_rows=20000, max_prepared_age_seconds=90*60,
                day_snapshot_policy='first_observation', scan_settings=dict(engine.CFG))


# The source protocol takes a fresh adapter import in every workflow job.
MODUS_CFG = {'live': configuration()}


def bouw_bestandslijst(suffix):
    return list(engine.ORB_EXCHANGES.values())


def label_voor(filename):
    return next(label for label, path in engine.ORB_EXCHANGES.items() if path == filename)


def load_tickers_from_file(filename):
    return engine.load_tickers_from_file(filename)


def run_engine(mode, *, store_selection, telegram, email):
    if mode != 'live':
        raise ValueError('Prepared MR ORB supports live advisory scans only')
    Path('mr_orb_scan.json').unlink(missing_ok=True)
    return engine.run_orb(store_selection=store_selection,
                          telegram=lambda body, **options: telegram(body), email=email)


def send_telegram_report(body):
    return engine.send_telegram(body, parse_mode=None)


def send_email(subject, body):
    return engine.send_email(subject, body)


def prepared_report():
    path = Path('mr_orb_scan.json')
    return json.loads(path.read_text()) if path.exists() else None


def write_publication_report(payload, receipt):
    if payload.get('scan_report') is None:
        return
    report = dict(payload['scan_report'])
    report.update(publication_status='published', publication_receipt=receipt,
                  database=dict(saved=len(payload['rows']), requested=len(payload['rows'])))
    report['database'].update(inserted_or_repaired=receipt['rows_written'],
        retained=receipt.get('rows_retained',0),
        changed_observations_retained=receipt.get('changed_observations_retained',0))
    report['day_snapshot_policy']='first_observation'
    engine.atomic_json('mr_orb_scan.json', report)


def publication_notice(payload, receipt):
    return ('Opslag MR ORB: eerste waarneming per ticker/dag blijft behouden. '
            f'Nieuw/hersteld: {receipt["rows_written"]}; bestaande dagselecties behouden: '
            f'{receipt.get("rows_retained",0)} '
            f'(waarvan {receipt.get("changed_observations_retained",0)} met een gewijzigde actuele waarneming). '
            'De onderstaande adviezen horen bij de actuele scan; bestaande dagselecties zijn niet vervangen.')
