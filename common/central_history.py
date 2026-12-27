"""Persistent, same-provider daily history, separate from expiring quote snapshots.

One atomic object per ticker bounds growth. CAS reservations account for the
largest ever written object, including uncertain writes; no automatic deletion.
"""
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import io
import json
from pathlib import Path
import re

from botocore.exceptions import ClientError
import pandas as pd

from common.shared_quotes import COLUMNS, canonical, digest, empty_frame, parquet_bytes, value_issues

ROOT = Path(__file__).resolve().parents[1]
PREFIX = 'market-data/history/v1'
CATALOG = PREFIX + '/catalog.json'
MAX_CATALOG = 16 * 1024**2
MAX_OBJECT = 1024**2
MAX_ROWS = 6000
# Reviewed session-calendar rules; unknown suffixes are never called complete.
EXCHANGES = {'': 'XNYS', '.AS': 'XAMS', '.BR': 'XBRU', '.PA': 'XPAR',
             '.DE': 'XETR', '.F': 'XFRA', '.MC': 'XMAD', '.LS': 'XLIS',
             '.L': 'XLON', '.IR': 'XDUB', '.MI': 'XMIL', '.TO': 'XTSE',
             '.V': 'XTSE', '.ST': 'XSTO', '.SW': 'XSWX', '.WA': 'XWAR',
             '.OL': 'XOSL', '.CO': 'XCSE', '.HE': 'XHEL', '.VI': 'XWBO'}


def configuration():
    cfg = json.loads((ROOT / 'config/central_history.json').read_text())
    if (cfg.get('version') != 1 or cfg.get('history_years') != 15
            or not 1 <= cfg.get('max_storage_bytes', 0) <= 4 * 1024**3
            or not 1 <= cfg.get('max_tickers_per_run', 0) <= 1000
            or not 1 <= cfg.get('full_refresh_days', 0) <= 90):
        raise ValueError('Invalid central history policy')
    return cfg


def universe_requirements(*, root=ROOT, on_date=None, rejected=None):
    """Use each source's longest live requirement; archive/status files are excluded."""
    from common.io import load_tickers_from_file
    from common.active_tickers import filter_active_tickers
    files = sorted(p for p in (Path(root) / 'data').glob('tickers_*.txt')
                   if re.fullmatch(r'tickers_(?:[0-9]{2}|[0-9]{3}[ax])\.txt', p.name))
    if not files:
        raise ValueError('No ticker source files')
    depths = {}
    for path in files:
        # Seasonal scans use x (15y), Mail/Ultmail use numbered lists (5y),
        # the additional broad a-universe currently needs at most 2y daily bars.
        years = 15 if path.stem.endswith('x') else 2 if path.stem.endswith('a') else 5
        for ticker in load_tickers_from_file(path):
            if ticker.startswith('FILE CREATION TIME'):
                continue
            if not re.fullmatch(r'[A-Z0-9^][A-Z0-9.^=_-]{0,79}', ticker):
                if rejected is None:
                    raise ValueError(f'Invalid ticker in central universe: {path.name}: {ticker}')
                rejected.append(dict(source=path.name, ticker=ticker, reason='invalid_ticker_syntax'))
                continue
            depths[ticker] = max(depths.get(ticker, 0), years)
    active = filter_active_tickers(sorted(depths), on_date=on_date, source='central-history')
    return {t: depths[t] for t in active}


def universe(*, root=ROOT, on_date=None):
    return list(universe_requirements(root=root, on_date=on_date))


def key_for(ticker):
    return PREFIX + '/tickers/' + digest(ticker.encode()) + '.bin'


def day(value):
    return date.fromisoformat(value)


@lru_cache(maxsize=64)
def calendar(exchange):
    import exchange_calendars as xcals
    return xcals.get_calendar(exchange, start='2000-01-01', end='2100-12-31')


def exchange_for(ticker):
    if ticker.startswith('^') or '=' in ticker:
        return None
    suffix = '.' + ticker.rsplit('.', 1)[1] if '.' in ticker else ''
    return EXCHANGES.get(suffix)


def cutoff_for(ticker, now):
    previous = now.date() - timedelta(days=1)
    exchange = exchange_for(ticker)
    return (calendar(exchange).date_to_session(previous, direction='previous').date()
            if exchange else previous)


def coverage(ticker, frame, cutoff):
    exchange = exchange_for(ticker)
    if not exchange:
        return dict(calendar=None, missing_sessions=None, unexpected_sessions=None)
    sessions = calendar(exchange).sessions_in_range(frame.Date.min(), pd.Timestamp(cutoff))
    actual = pd.DatetimeIndex(frame.Date)
    return dict(calendar=exchange,
                missing_sessions=[str(x.date()) for x in sessions.difference(actual)],
                unexpected_sessions=[str(x.date()) for x in actual.difference(sessions)])


def validate(frame, ticker, start, cutoff):
    if (list(frame.columns) != COLUMNS or not 1 <= len(frame) <= MAX_ROWS
            or not pd.api.types.is_datetime64_any_dtype(frame.Date)
            or frame.Date.dt.tz is not None):
        raise ValueError('Invalid central history schema/size')
    if (set(frame.Ticker) != {ticker} or frame.Date.isna().any()
            or (frame.Date != frame.Date.dt.normalize()).any()
            or not frame.Date.is_monotonic_increasing or frame.Date.duplicated().any()
            or (frame.Date < pd.Timestamp(start)).any()
            or (frame.Date > pd.Timestamp(cutoff)).any()):
        raise ValueError('Invalid central history dates/ticker')
    if any(not pd.api.types.is_numeric_dtype(frame[c]) for c in COLUMNS[2:]):
        raise ValueError('Invalid central history numeric types')
    if value_issues(frame)[0].any():
        raise ValueError('Invalid central OHLC/volume')


def encode(frame, metadata):
    validate(frame, metadata['ticker'], metadata['requested_start'], metadata['checked_through'])
    payload = parquet_bytes(frame)
    meta = dict(metadata, version=1, provider='yahoo', interval='1d', auto_adjust=True,
                rows=len(frame), sha256=digest(payload))
    header = canonical(meta)
    raw = header + b'\n' + payload
    if len(header) > 65536 or len(raw) > MAX_OBJECT:
        raise ValueError('Central ticker object exceeds limit')
    return raw


def decode(raw, ticker):
    import pyarrow.parquet as pq
    header, payload = raw.split(b'\n', 1)
    if len(header) > 65536:
        raise ValueError('Oversized central history header')
    meta = json.loads(header)
    if (meta.get('version') != 1 or meta.get('provider') != 'yahoo'
            or meta.get('ticker') != ticker or meta.get('interval') != '1d'
            or meta.get('auto_adjust') is not True or digest(payload) != meta.get('sha256')):
        raise ValueError('Central history identity/integrity mismatch')
    for field in ('requested_start', 'checked_through', 'full_checked_on'):
        day(meta[field])
    file = pq.ParquetFile(io.BytesIO(payload))
    if not 1 <= file.metadata.num_rows <= MAX_ROWS:
        raise ValueError('Central Parquet row limit exceeded')
    frame = file.read().to_pandas()
    validate(frame, ticker, meta['requested_start'], meta['checked_through'])
    if len(frame) != meta['rows'] or meta['coverage'] != coverage(ticker, frame, day(meta['checked_through'])):
        raise ValueError('Central history coverage mismatch')
    return frame, meta


class History:
    def __init__(self, client, bucket):
        self.client, self.bucket = client, bucket

    def get(self, key, limit):
        if not key.startswith(PREFIX + '/'):
            raise ValueError('Foreign central history key')
        response = self.client.get_object(Bucket=self.bucket, Key=key)
        body = response['Body']
        try:
            raw = body.read(limit + 1)
        finally:
            body.close()
        if len(raw) > limit:
            raise ValueError('Central history object exceeds byte limit')
        return raw, response.get('ETag')

    def catalog(self):
        try:
            raw, etag = self.get(CATALOG, MAX_CATALOG)
        except ClientError as error:
            if error.response.get('ResponseMetadata', {}).get('HTTPStatusCode') != 404:
                raise
            existing = self.client.list_objects_v2(Bucket=self.bucket, Prefix=PREFIX + '/', MaxKeys=1)
            if existing.get('Contents'):
                raise ValueError('Central objects exist without a catalog')
            return dict(version=1, items={}, cooldown_until=None), None
        state = json.loads(raw)
        if (state.get('version') != 1 or not isinstance(state.get('items'), dict)
                or len(state['items']) > 50000):
            raise ValueError('Invalid central history catalog')
        for ticker, item in state['items'].items():
            if (not isinstance(ticker, str) or not ticker or len(ticker) > 80
                    or type(item.get('bytes')) is not int or not 0 <= item['bytes'] <= MAX_OBJECT):
                raise ValueError('Invalid central history reservation')
            datetime.fromisoformat(item['attempted_at'])
        if state['cooldown_until'] is not None:
            datetime.fromisoformat(state['cooldown_until'])
        return state, etag

    def checkpoint(self, ticker, now, status, *, size=0, cooldown=False):
        """Reserve before upload; never release an uncertain or older allocation."""
        for _ in range(5):
            state, etag = self.catalog()
            old = state['items'].get(ticker, {})
            if status == 'reserved' and old.get('bytes', 0) >= size:
                return  # Existing allocation covers this atomic replacement.
            state['items'][ticker] = dict(bytes=max(min(MAX_OBJECT, size + 8192) if size else 0, old.get('bytes', 0)),
                attempted_at=now.isoformat(), status=status)
            if cooldown:
                state['cooldown_until'] = (now + timedelta(hours=6)).isoformat()
            if sum(x['bytes'] for x in state['items'].values()) + MAX_CATALOG > configuration()['max_storage_bytes']:
                raise ValueError('Central history storage budget exhausted; no upload')
            raw = canonical(state)
            if len(raw) > MAX_CATALOG:
                raise ValueError('Central history catalog exceeds limit')
            try:
                self.client.put_object(Bucket=self.bucket, Key=CATALOG, Body=raw,
                    **({'IfMatch': etag} if etag else {'IfNoneMatch': '*'}))
                return
            except ClientError as error:
                if error.response.get('ResponseMetadata', {}).get('HTTPStatusCode') not in (409, 412):
                    raise
        raise RuntimeError('Central history catalog concurrently changed')

    def read(self, ticker):
        try:
            raw, etag = self.get(key_for(ticker), MAX_OBJECT)
        except ClientError as error:
            if error.response.get('ResponseMetadata', {}).get('HTTPStatusCode') != 404:
                raise
            return empty_frame(), None, None
        frame, metadata = decode(raw, ticker)
        return frame, metadata, etag

    def write(self, ticker, frame, metadata, etag, now):
        raw = encode(frame, metadata)
        # One conditional, atomic replacement. No daily snapshots or orphan blocks.
        self.checkpoint(ticker, now, 'reserved', size=len(raw))
        self.client.put_object(Bucket=self.bucket, Key=key_for(ticker), Body=raw,
            **({'IfMatch': etag} if etag else {'IfNoneMatch': '*'}))
        actual, _ = self.get(key_for(ticker), len(raw))
        if actual != raw:
            raise ValueError('Central ticker readback differs')
        self.checkpoint(ticker, now, 'stored', size=len(raw))


def storage():
    from common.backtest_storage import store
    value = store()
    return History(value.client, value.bucket)
