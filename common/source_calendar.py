"""Exchange-session admission for reviewed daily price scans, in UTC.

Financial/news scans, weekly reports and unknown workflows retain their cron.
Missing lists or unknown instruments cannot prove that a universe is closed.
Calendar errors propagate: uncertainty never authorizes skipping a source.
"""
from datetime import timezone
from functools import lru_cache
from pathlib import Path

from common.market_calendar import exchange_for

ROOT = Path(__file__).resolve().parents[1]
POLICY = 'daily_price_sessions_v1'
DAILY_PRICE_SOURCES = frozenset((
    'run_00cs.yml', 'run_00db.yml', 'run_00dm.yml', 'run_00kr.yml',
    'run_00mail.yml', 'run_00mrEOD.yml', 'run_00mrORB.yml', 'run_00ms.yml',
    'run_00supervar.yml', 'run_00ultmail.yml', 'run_00ultxxxV2.yml',
    'run_00vcp.yml', 'run_01cointr.yml', 'run_01repititief.yml',
))
MAIL_SOURCES = frozenset(('run_00mail.yml', 'run_00ultmail.yml'))
NORTH_AMERICA_LISTS = frozenset((47, 48, 55, 56, 57, 58))
# Additional exchanges actually present in the numbered Mail/Ultmail lists.
EXTRA_SUFFIXES = {'.AX': 'XASX', '.TA': 'XTAE'}


@lru_cache(maxsize=128)
def _calendar(exchange, year):
    import exchange_calendars as xcals
    # Planning only needs nearby years. In particular, do not build a century
    # of religious holidays for Tel Aviv in every short-lived controller job.
    return xcals.get_calendar(exchange, start=f'{year-1}-01-01', end=f'{year+1}-12-31')


def _open(exchange, day):
    return bool(_calendar(exchange, day.year).is_session(day.isoformat()))


def source_calendars(workflow, hour):
    if workflow in MAIL_SOURCES:
        names = [f'tickers_{number:02d}.txt' for number in range(1, 10)]
    else:
        numbers = range(41, 60)
        if workflow == 'run_00supervar.yml':
            if hour not in (6, 13):
                return None  # An unreviewed region/time remains due.
            numbers = [n for n in numbers if (n in NORTH_AMERICA_LISTS) == (hour == 13)]
        elif workflow == 'run_00mrORB.yml':
            numbers = (41, 45, 47, 48)
        names = [f'tickers_{number:03d}x.txt' for number in numbers]
    exchanges = set()
    for name in names:
        path = ROOT / 'data' / name
        if not path.is_file():
            return None
        raw = path.read_text(encoding='utf-8').replace(';', ',').replace(',', '\n').replace('$', '')
        for line in raw.splitlines():
            ticker = line.strip().upper()
            if not ticker or ticker.startswith(('#', 'FILE CREATION TIME')):
                continue
            suffix = '.' + ticker.rsplit('.', 1)[1] if '.' in ticker else ''
            exchange = exchange_for(ticker) or EXTRA_SUFFIXES.get(suffix)
            if exchange is None:
                return None
            exchanges.add(exchange)
    return sorted(exchanges) or None


def closed_source_slot(workflow, slot):
    """Return skip evidence only when all exchanges in the source lists are closed."""
    if workflow not in DAILY_PRICE_SOURCES:
        return None
    if slot.tzinfo is None:
        raise ValueError('Source slot requires an explicit timezone')
    slot = slot.astimezone(timezone.utc)
    calendars = source_calendars(workflow, slot.hour)
    if calendars is None or any(_open(exchange, slot.date()) for exchange in calendars):
        return None
    return dict(workflow=workflow, slot=slot.isoformat(), policy=POLICY)
