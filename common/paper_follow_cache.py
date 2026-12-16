"""Reuse complete immutable execution prices while following old paper baskets."""
from contextlib import contextmanager
from datetime import date, datetime
import json
import math

from psycopg2.extras import RealDictCursor


def covered_tickers(snapshot, prices, as_of):
    """Only skip requests with every closed, frozen session already valid in USD."""
    start = datetime.fromisoformat(snapshot['decided_at']).date()
    sessions = [date.fromisoformat(day) for day in snapshot['sessions']]
    if not sessions or sessions != sorted(set(sessions)) or sessions[0] <= start:
        raise ValueError('Frozen paper sessions are invalid')
    required = {day for day in sessions if day < as_of}
    tickers = {ticker for book in snapshot['books'].values() for ticker in book}
    valid = {ticker: set() for ticker in tickers}
    for row in prices:
        ticker = row['ticker']
        if ticker not in valid or row['currency'] != 'USD':
            continue
        try:
            values = [float(row[key]) for key in ('open', 'close', 'dividend', 'split')]
            day = date.fromisoformat(str(row['day']))
        except (TypeError, ValueError, OverflowError):
            continue
        if (all(math.isfinite(value) for value in values)
                and values[0] > 0 and values[1] > 0
                and values[2] >= 0 and values[3] >= 0):
            valid[ticker].add(day)
    return {ticker for ticker, days in valid.items() if required <= days}


@contextmanager
def reuse_stored_prices(engine):
    """Wrap only price retrieval; the frozen engine still validates and simulates."""
    original = engine.refresh_prices

    def refresh(conn, batch, now, fetch=None):
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT ticker,day,open,close,dividend,split,currency '
                        'FROM public.paper_prices WHERE batch_id=%s', (batch['id'],))
            prices = cur.fetchall()
        covered = covered_tickers(batch['snapshot'], prices, now.date())
        tickers = {ticker for book in batch['snapshot']['books'].values() for ticker in book}
        print('Paper stored price coverage: '+json.dumps(dict(
            trial=engine.TRIAL, batch=str(batch['id']), tickers=len(tickers),
            skipped_complete=len(covered), requiring_provider=len(tickers-covered))), flush=True)
        provider = fetch if fetch is not None else engine.provider

        def needed(ticker, start, end):
            if ticker in covered:
                # The engine reads the original stored rows for simulation.
                # No synthetic bars and no INSERT/commit for this ticker.
                return None, None
            return provider(ticker, start, end)

        return original(conn, batch, now, needed)

    engine.refresh_prices = refresh
    try:
        yield
    finally:
        engine.refresh_prices = original
