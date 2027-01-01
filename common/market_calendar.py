"""Welke beurs was op een bepaalde dag dicht? De kalender beslist, niet de koersen.

Een ontbrekende koers op een open beurs blijft een ontbrekende koers. Alleen een
dag die volgens de beurskalender geen handelsdag is, telt niet mee in de dekking.
"""
from functools import lru_cache

from common.selection_dates import technical_date

# Reviewed session-calendar rules; unknown suffixes are never called closed.
EXCHANGES = {'': 'XNYS', '.AS': 'XAMS', '.BR': 'XBRU', '.PA': 'XPAR',
             '.DE': 'XETR', '.F': 'XFRA', '.MC': 'XMAD', '.LS': 'XLIS',
             '.L': 'XLON', '.IR': 'XDUB', '.MI': 'XMIL', '.TO': 'XTSE',
             '.V': 'XTSE', '.ST': 'XSTO', '.SW': 'XSWX', '.WA': 'XWAR',
             '.OL': 'XOSL', '.CO': 'XCSE', '.HE': 'XHEL', '.VI': 'XWBO'}


def exchange_for(ticker):
    if ticker.startswith('^') or '=' in ticker:
        return None
    suffix = '.' + ticker.rsplit('.', 1)[1] if '.' in ticker else ''
    return EXCHANGES.get(suffix)


@lru_cache(maxsize=64)
def calendar(exchange):
    import exchange_calendars as xcals
    return xcals.get_calendar(exchange, start='2000-01-01', end='2100-12-31')


@lru_cache(maxsize=100000)
def _open(exchange, day):
    return bool(calendar(exchange).is_session(day.isoformat()))


def market_closed(ticker, selection_day):
    """True als de beurs van deze ticker op de technische dag geen sessie had."""
    exchange = exchange_for(ticker)
    return exchange is not None and not _open(exchange, technical_date(selection_day))


def all_markets_closed(day):
    return not any(_open(exchange, day) for exchange in sorted(set(EXCHANGES.values())))
