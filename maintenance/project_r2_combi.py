"""Prepare volatile selections without a lease; validate and publish on current R2."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import time

PATH = Path('prepared-combi/result.json')
RECEIPT = Path('results/combi_published.json')
CONFLICT_REPORT = Path('results/combi_publication_conflict.json')
MAX_AGE_SECONDS = 6 * 3600
# Absolute percentage-point tolerance, only for the two ATR copies. Production
# replay BCG.L (2026-12-19/20) differs by 1.6588064255529389e-9; price,
# score, strategy and all other fields must remain exactly equal.
ATR_REPLAY_ABS_TOL = 1e-8


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def settings(engine):
    return {name: getattr(engine, name) for name in (
        'MIN_ATR_PCT', 'MAX_ATR_PCT', 'TOP_N', 'FORCE_STATIC_GEWICHTEN',
        'MIN_OBSERVATIES', 'GEWICHT_HORIZON')}


def identity():
    return {key: os.environ[key] for key in ('GITHUB_SHA', 'GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT')}


def prepare():
    import psycopg2
    from common.backtest_storage import R2Store, store, MARKER
    from common.project_configuration import backend
    from common.project_journal import Journal
    from common.project_snapshot import restore_snapshot
    from maintenance.project_r2_run import checkpoint_reference
    from combiners import a_trade_combi as engine
    config = json.loads(Path('config/project_runtime.json').read_text())
    if backend(config) != 'r2' or os.getenv('PROJECT_DB_BACKEND') != 'r2':
        raise RuntimeError('Preparation requires explicit R2 backend')
    started = datetime.now(timezone.utc)
    timer = time.monotonic()
    base = store()
    namespace = config['namespace']
    journal = Journal(R2Store(base.client, base.bucket, namespace+'/transactions'), namespace)
    boundary = journal.read()
    reference = checkpoint_reference(config, boundary[0])
    reference[MARKER].setdefault('bucket', base.bucket)
    dsn = os.environ['LOCAL_PROJECT_VERIFY_DB_URL']
    restore_snapshot(dsn, journal, reference,
                     R2Store(base.client, base.bucket, 'project/v1/manifests'), boundary)
    restore_seconds = time.monotonic()-timer
    # No prepared writer, lease, journal append or application write capability.
    def readonly_connection(*args, **kwargs):
        conn = psycopg2.connect(dsn, connect_timeout=15)
        conn.set_session(readonly=True)
        return closing(conn)
    os.environ['SUPABASE_DB_URL'] = dsn  # Logical input only, never a remote endpoint.
    weights = engine.herbereken_gewichten(connection_factory=readonly_connection, strict=True)
    rows, telegram, email = [], [], []
    def collect_row(**row):
        rows.append(row)
        return True
    def collect_message(message, **options):
        telegram.append(dict(message=message, options=options))
        return True
    def collect_email(**message):
        email.append(message)
        return True
    engine._run_live_engine(weights=weights, store_selection=collect_row,
                            telegram=collect_message, email=collect_email)
    completed = datetime.now(timezone.utc)
    if started.date() != completed.date():
        raise RuntimeError('Preparation crossed UTC day; discard and prepare again')
    payload = dict(version=1, identity=identity(), day=str(completed.date()),
                   started_at=started.isoformat(), completed_at=completed.isoformat(),
                   settings=settings(engine), weights=weights, rows=rows,
                   telegram=telegram, email=email, snapshot_head=boundary[0],
                   restore_seconds=round(restore_seconds, 3),
                   prepare_seconds=round(time.monotonic()-timer, 3))
    PATH.parent.mkdir(exist_ok=True)
    PATH.write_text(json.dumps(dict(payload=payload, sha256=digest(payload)), allow_nan=False)+'\n')
    print('Combi prepared outside writer: '+json.dumps(dict(rows=len(rows),
          restore_seconds=payload['restore_seconds'], prepare_seconds=payload['prepare_seconds'])))


def validate(envelope, engine, now=None):
    now = now or datetime.now(timezone.utc)
    payload = envelope['payload']
    if envelope['sha256'] != digest(payload):
        raise ValueError('Prepared payload digest mismatch')
    if payload['version'] != 1 or payload['identity'] != identity():
        raise ValueError('Prepared payload belongs to another code/run/attempt')
    age = (now-datetime.fromisoformat(payload['started_at'])).total_seconds()
    if payload['day'] != str(now.date()) or not 0 <= age <= MAX_AGE_SECONDS:
        raise ValueError('Prepared payload expired; prepare again')
    if payload['settings'] != settings(engine):
        raise ValueError('Prepared configuration changed')
    return payload


def same_selection(old_price, new_price, old_parameters, new_parameters):
    """Allow only bounded ATR calculation drift; retain the stored row."""
    if old_price != new_price:
        return False

    def equal(old, new, path=()):
        if isinstance(old, dict) and isinstance(new, dict):
            return old.keys() == new.keys() and all(
                equal(old[key], new[key], path+(key,)) for key in old)
        if path in (('atr_pct',), ('research_signal', 'atr_pct')):
            if (type(old) in (int, float) and type(new) in (int, float)
                    and math.isfinite(old) and math.isfinite(new)):
                return math.isclose(old, new, rel_tol=0, abs_tol=ATR_REPLAY_ABS_TOL)
        return old == new

    return equal(old_parameters, new_parameters)


def conflict_report(row, comparisons):
    """Describe the rejected key without exposing full parameter payloads."""
    conflicts = []
    for different, old_price, new_price, old_parameters, new_parameters in comparisons:
        if not different or same_selection(old_price, new_price, old_parameters, new_parameters):
            continue
        if isinstance(old_parameters, dict) and isinstance(new_parameters, dict):
            keys = sorted(key for key in old_parameters.keys() | new_parameters.keys()
                          if (key in old_parameters) != (key in new_parameters)
                          or old_parameters.get(key) != new_parameters.get(key))
        else:
            keys = ['<parameters>'] if old_parameters != new_parameters else []
        conflicts.append(dict(existing_price=str(old_price), prepared_price=str(new_price),
                              changed_parameter_keys=keys))
    return dict(status='blocked_immutable_selection', ticker=row['ticker'], datum=row['datum'],
                strategie=row['strategie'], beurs=row.get('beurs'), conflicts=conflicts)


def publish():
    from combiners import a_trade_combi as engine
    from common.project_db import connect, current_runtime
    from common.db_logger import _prepare_row, _write_selectie
    from psycopg2.extras import Json
    from common.corporate_events import exclusions
    if current_runtime() is None:
        raise RuntimeError('Publication requires the prepared R2 writer')
    envelope = json.loads(PATH.read_text())
    payload = validate(envelope, engine)
    # Recompute only the database-dependent weighting against the current head.
    # A changed journal sequence alone does not invalidate unrelated preparation.
    weights = engine.herbereken_gewichten(strict=True)
    if weights != payload['weights']:
        raise ValueError('Current model weights changed; discard preparation and prepare again')
    rows = [_prepare_row(row) for row in payload['rows']]
    for row in rows:
        if row['strategie'] != 'bot_combi_volatiel' or exclusions(row['ticker'], payload['day']):
            raise ValueError('Prepared selection is no longer eligible')
    started = time.monotonic()
    with connect(connect_timeout=20) as conn, conn.cursor() as cur:
        # One bounded transaction: a conflict must not publish half the selection.
        if len(rows) > 500:
            raise ValueError('Prepared selection exceeds bounded publication size')
        written = 0
        retained = 0
        for row in rows:
            cur.execute('SELECT (s.koers,s.parameters) IS DISTINCT FROM (r.koers,r.parameters), '
                        's.koers,r.koers,s.parameters,r.parameters '
                        'FROM public.selecties s CROSS JOIN LATERAL '
                        'jsonb_populate_record(NULL::public.selecties,%s) r WHERE s.ticker=%s '
                        'AND s.datum=%s AND s.strategie=%s AND s.beurs IS NOT DISTINCT FROM %s',
                        (Json(row), row['ticker'], row['datum'], row['strategie'], row.get('beurs')))
            comparisons = cur.fetchall()
            report = conflict_report(row, comparisons)
            if report['conflicts']:
                CONFLICT_REPORT.parent.mkdir(parents=True, exist_ok=True)
                CONFLICT_REPORT.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
                print('Combi publication blocked: '+json.dumps(report), flush=True)
                raise ValueError('Existing immutable selection conflicts with prepared result: '
                                 + row['ticker']+'@'+str(row['datum'])+'; see '+str(CONFLICT_REPORT))
            if comparisons:
                # Identical/reproducibly equivalent rows remain immutable.
                retained += 1
                continue
            written += int(_write_selectie(cur, row))
    receipt = dict(status='published', sha256=envelope['sha256'], identity=identity(),
                   rows=len(rows), rows_written=written, rows_retained=retained,
                   publication_seconds=round(time.monotonic()-started, 3))
    RECEIPT.parent.mkdir(exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt)+'\n')  # Written only after durable commit acknowledgement.
    print('Combi publication: '+json.dumps(receipt))


def notify():
    from combiners import a_trade_combi as engine
    envelope = json.loads(PATH.read_text())
    payload = validate(envelope, engine)
    receipt = json.loads(RECEIPT.read_text())
    if (receipt['status'] != 'published' or receipt['identity'] != identity()
            or receipt['sha256'] != envelope['sha256']):
        raise ValueError('Durable publication receipt does not match prepared result')
    for entry in payload['telegram']:
        ok = engine.send_telegram(entry['message'], **entry['options'])
        if os.getenv('TELEGRAM_TOKEN') and os.getenv('TELEGRAM_CHAT_ID') and not ok:
            raise RuntimeError('Telegram delivery not confirmed')
    for entry in payload['email']:
        ok = engine.send_email(**entry)
        if all(os.getenv(k) for k in ('EMAIL_USER','EMAIL_PASS','EMAIL_RECEIVER')) and not ok:
            raise RuntimeError('Email delivery not confirmed')
    print('Combi reporting completed outside writer')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('prepare','publish','notify'))
    globals()[parser.parse_args().stage]()
