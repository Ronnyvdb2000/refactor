"""Run daily source scans outside the writer; publish a bounded current-checked batch."""
import argparse
from datetime import date, datetime, timezone
import importlib
import json
import os
from pathlib import Path
import time

from maintenance.project_r2_combi import digest, identity, MAX_AGE_SECONDS
from maintenance.source_scan_checkpoint import PreparationPaused

BOTS = {'hoogl': 'maintenance.project_r2_hoogland_source', 'beurssign': 'maintenance.project_r2_beurssign_source',
        'mr-orb': 'maintenance.project_r2_mr_orb_source',
        'can-slim': 'maintenance.project_r2_can_slim_source'}
PATH = Path('prepared-source/result.json')
RECEIPT = Path('results/source_published.json')
CONFLICT = Path('results/source_publication_conflict.json')


def engine_for(bot):
    return importlib.import_module(BOTS[bot])


def inputs(engine):
    """Re-read active ticker lists, configuration and dated exclusion policy."""
    from common.corporate_events import policy_hash
    config = engine.MODUS_CFG['live']
    universe = []
    for filename in engine.bouw_bestandslijst(config['bestand_suffix']):
        universe.append(dict(file=str(filename), exchange=engine.label_voor(filename),
                             tickers=sorted(set(engine.load_tickers_from_file(filename)))))
    if not universe:
        raise ValueError('No source ticker lists available')
    return dict(config=dict(config), universe=universe, corporate_policy=policy_hash())


def require_backend():
    from common.project_configuration import backend
    config = json.loads(Path('config/project_runtime.json').read_text())
    if backend(config) != 'r2' or os.getenv('PROJECT_DB_BACKEND') != 'r2':
        raise RuntimeError('Source preparation requires explicit R2 backend')


def prepare(bot):
    from common.db_logger import _prepare_row
    from common.project_db import current_runtime
    require_backend()
    if current_runtime() is not None:
        raise RuntimeError('Source preparation must run outside the R2 writer')
    PATH.unlink(missing_ok=True)
    RECEIPT.unlink(missing_ok=True)
    engine = engine_for(bot)
    started = datetime.now(timezone.utc)
    timer = time.monotonic()
    captured = inputs(engine)
    rows, telegram, email = [], [], []
    def selection(**row):
        rows.append(_prepare_row(row))
        return True
    def message(body):
        telegram.append(body)
        return True
    def mail(subject, body):
        email.append(dict(subject=subject, body=body))
        return True
    scan_error = None
    outcome = {}
    try:
        outcome = engine.run_engine('live', store_selection=selection, telegram=message, email=mail)
    except PreparationPaused:
        PATH.unlink(missing_ok=True)
        raise
    except RuntimeError as error:
        # Original engines retain valid selections gathered before a scan error.
        # Preserve those and the failure, without publishing an optimistic success.
        scan_error = str(error)
    completed = datetime.now(timezone.utc)
    if completed.date() != started.date() or inputs(engine) != captured:
        raise ValueError('Source preparation day or active inputs changed; prepare again')
    payload = dict(version=1, bot=bot, identity=identity(), day=str(completed.date()),
                   started_at=started.isoformat(), completed_at=completed.isoformat(),
                   inputs=captured, rows=rows, telegram=telegram, email=email,
                   scan_error=scan_error, scan_complete=scan_error is None and bool((outcome or {}).get('scan_complete')),
                   prepare_seconds=round(time.monotonic()-timer,3))
    if hasattr(engine, 'prepared_report'):
        payload['scan_report'] = engine.prepared_report()
    envelope = dict(payload=payload, sha256=digest(payload))
    validate(envelope, bot, engine, now=completed)
    PATH.parent.mkdir(exist_ok=True)
    PATH.write_text(json.dumps(envelope, allow_nan=False)+'\n')
    print('Source prepared outside writer: '+json.dumps(dict(bot=bot, rows=len(rows),
          scan_complete=payload['scan_complete'], seconds=payload['prepare_seconds'])))


def validate(envelope, bot, engine, now=None):
    from common.db_logger import _prepare_row, _selectie_key
    from common.corporate_events import exclusions
    now = now or datetime.now(timezone.utc)
    payload = envelope['payload']
    if envelope['sha256'] != digest(payload):
        raise ValueError('Prepared source digest mismatch')
    if payload['version'] != 1 or payload['bot'] != bot or payload['identity'] != identity():
        raise ValueError('Prepared source belongs to another code/run/attempt/bot')
    current = inputs(engine)
    max_age = min(MAX_AGE_SECONDS, current['config'].get('max_prepared_age_seconds', MAX_AGE_SECONDS))
    started = datetime.fromisoformat(payload['started_at'])
    completed = datetime.fromisoformat(payload['completed_at'])
    if (payload['day'] != str(now.date()) or started.date() != now.date()
            or not started <= completed <= now
            or not 0 <= (now-started).total_seconds() <= max_age):
        raise ValueError('Prepared source expired; prepare again')
    if payload['inputs'] != current:
        raise ValueError('Current source configuration, universe or exclusions changed')
    config = current['config']
    maximum = min(config.get('max_prepared_rows', 500), len(current['universe'])*config['top_n'])
    if len(payload['rows']) > maximum:
        raise ValueError('Prepared source exceeds bounded publication size')
    by_exchange = {u['exchange']: set(u['tickers']) for u in current['universe']}
    seen, counts = set(), {}
    for value in payload['rows']:
        row = _prepare_row(value)
        key = tuple(_selectie_key(row))
        exchange = row.get('beurs')
        counts[exchange] = counts.get(exchange, 0)+1
        if (key in seen or row['strategie'] != config['strategie']
                or row['ticker'] not in by_exchange.get(exchange, set())
                or counts[exchange] > config['top_n'] or row['koers'] is None
                or date.fromisoformat(row['datum']) > now.date()
                or exclusions(row['ticker'], row['datum']) or exclusions(row['ticker'], now.date())):
            raise ValueError('Prepared source selection is no longer eligible')
        seen.add(key)
    if hasattr(engine, 'validate_prepared'):
        engine.validate_prepared(payload)
    return payload


def publish(bot):
    from common.project_db import connect, current_runtime
    from common.db_logger import _prepare_row, _write_selectie
    from psycopg2.extras import Json
    if current_runtime() is None or os.getenv('PROJECT_DB_BACKEND') != 'r2':
        raise RuntimeError('Source publication requires the prepared R2 writer')
    envelope = json.loads(PATH.read_text())
    engine = engine_for(bot)
    payload = validate(envelope, bot, engine)
    CONFLICT.unlink(missing_ok=True)
    RECEIPT.unlink(missing_ok=True)
    rows = [_prepare_row(row) for row in payload['rows']]
    started = time.monotonic()
    written = 0
    changed_retained = 0
    # MR ORB and CAN SLIM can repeat daily observations. Match the ordinary
    # db_logger contract: retain the first daily snapshot, never overwrite it.
    # Other prepared sources remain strict and abort conflicting publication.
    first_observation = (bot in ('mr-orb', 'can-slim') and
        payload['inputs']['config'].get('day_snapshot_policy') == 'first_observation')
    retained_day = None
    with connect(connect_timeout=20) as conn, conn.cursor() as cur:
        if hasattr(engine, 'guard_publication'):
            retained_day = engine.guard_publication(cur, payload, rows)
        retain_whole_day = (bot == 'hoogl' and isinstance(retained_day, dict)
                            and retained_day.get('status') == 'retained_existing_day')
        for row in ([] if retain_whole_day else rows):
            cur.execute('SELECT (s.koers,s.parameters) IS DISTINCT FROM (r.koers,r.parameters) '
                        'FROM public.selecties s CROSS JOIN LATERAL '
                        'jsonb_populate_record(NULL::public.selecties,%s) r WHERE s.ticker=%s '
                        'AND s.datum=%s AND s.strategie=%s AND s.beurs IS NOT DISTINCT FROM %s',
                        (Json(row), row['ticker'], row['datum'], row['strategie'], row.get('beurs')))
            conflict = any(value for (value,) in cur.fetchall())
            if conflict and not first_observation:
                report = dict(status='blocked_immutable_conflict', bot=bot, identity=identity(),
                              prepared_sha256=envelope['sha256'],
                              selection={key: row.get(key) for key in ('ticker','datum','strategie','beurs')},
                              existing_snapshot_preserved=True)
                CONFLICT.parent.mkdir(parents=True, exist_ok=True)
                CONFLICT.write_text(json.dumps(report, default=str, indent=2)+'\n')
                raise ValueError('Existing immutable source selection conflicts with prepared result: '
                                 +json.dumps(report['selection'], default=str))
            inserted = bool(_write_selectie(cur, row))
            written += int(inserted)
            changed_retained += int(conflict and not inserted)
    receipt = dict(status='published', identity=identity(), sha256=envelope['sha256'],
                   bot=bot, rows=len(rows), rows_written=written,
                   scan_complete=payload['scan_complete'],
                   publication_seconds=round(time.monotonic()-started,3))
    if retain_whole_day:
        receipt.update(publication_outcome='retained_existing_day', retained_day=retained_day)
    if first_observation:
        receipt.update(day_snapshot_policy='first_observation', rows_retained=len(rows)-written,
                       changed_observations_retained=changed_retained)
    RECEIPT.parent.mkdir(exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt)+'\n')
    print('Source durable publication: '+json.dumps(receipt))


def notify(bot):
    envelope = json.loads(PATH.read_text())
    engine = engine_for(bot)
    payload = validate(envelope, bot, engine)
    receipt = json.loads(RECEIPT.read_text())
    if (receipt['status'] != 'published' or receipt['identity'] != identity()
            or receipt['sha256'] != envelope['sha256'] or receipt['bot'] != bot
            or receipt['rows'] != len(payload['rows'])):
        raise ValueError('Source reporting requires matching durable acknowledgement')
    if receipt.get('publication_outcome') == 'retained_existing_day':
        print('Hoogland: existing whole-day selection retained; new scan not published; no new-selection notifications')
        return
    errors = []
    notice = engine.publication_notice(payload, receipt) if hasattr(engine, 'publication_notice') else ''
    for body in payload['telegram']:
        if notice:
            body = notice+'\n\n'+body
        confirmed = engine.send_telegram_report(body)
        if os.getenv('TELEGRAM_TOKEN') and os.getenv('TELEGRAM_CHAT_ID') and not confirmed:
            errors.append('Telegram delivery not confirmed')
    for entry in payload['email']:
        body = notice+'\n\n'+entry['body'] if notice else entry['body']
        if not engine.send_email(entry['subject'], body):
            errors.append('Email delivery not confirmed')
    if payload['scan_error']:
        errors.append('Source scan incomplete: '+payload['scan_error'])
    if hasattr(engine, 'write_publication_report'):
        engine.write_publication_report(payload, receipt)
    if errors:
        raise RuntimeError('; '.join(errors))
    print('Source reporting completed outside writer')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('prepare','publish','notify'))
    parser.add_argument('bot', choices=tuple(BOTS))
    args = parser.parse_args()
    globals()[args.stage](args.bot)
