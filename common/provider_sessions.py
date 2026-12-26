"""Exchange sessions for the explicitly supported US provider pilot."""
from datetime import timedelta
from functools import lru_cache
import exchange_calendars as xcals
import pandas as pd
from common.free_provider_clients import US_SYMBOLS
from common.provider_universe import live_symbols


def calendar(ticker, start, end):
    exchange=live_symbols()[ticker]  # Check identity before consulting the shared cache.
    return exchange_calendar(exchange,pd.Timestamp(start),pd.Timestamp(end))


@lru_cache(maxsize=256)
def exchange_calendar(exchange,start,end):
    return xcals.get_calendar(exchange,start=pd.Timestamp(start)-pd.Timedelta(days=14),
        end=pd.Timestamp(end)+pd.Timedelta(days=14))


def last_session(ticker, day):
    return calendar(ticker,day,day).date_to_session(day,direction='previous').date()


def pilot_cutoff(now):
    # Keep the existing completed-UTC-day policy; skip closed exchange days.
    day=now.date()-timedelta(days=1)
    sessions={last_session(ticker,day) for ticker in US_SYMBOLS}
    if len(sessions)!=1:raise ValueError('Pilot exchanges require distinct cutoffs')
    return sessions.pop()


def coverage(ticker, dates, start, end):
    expected=calendar(ticker,start,end).sessions_in_range(start,end)
    actual=pd.DatetimeIndex(dates).normalize()
    return dict(exchange=live_symbols()[ticker],expected_sessions=len(expected),
        missing_sessions=[str(day.date()) for day in expected.difference(actual)],
        unexpected_sessions=[str(day.date()) for day in actual.difference(expected)])


def validate_quote_sessions(ticker, frame, cutoff):
    if frame.empty or frame.Date.max().date()!=cutoff:
        raise ValueError('Cutoff coverage unavailable')
    status=coverage(ticker,frame.Date,frame.Date.min().date(),cutoff)
    if status['missing_sessions'] or status['unexpected_sessions']:
        raise ValueError('Quote session coverage unavailable')
