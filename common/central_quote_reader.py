"""Credential-free readers of locally verified central history materializations."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re

import pandas as pd

from common.central_history import (cutoff_for, decode, encode, exchange_for,
                                    key_for, storage, universe)
from common.shared_quotes import canonical, digest, empty_frame


def consumer_years(consumer):
    from common.shared_quotes import CONSUMERS
    extra = {'bot_00kr': 5, 'bot_00mail': 5, 'bot_00ultmail': 5,
             'bot_01repititief': 15, 'bot_00supervar-eu': 2}
    if consumer in extra:
        return extra[consumer]
    if consumer in CONSUMERS:
        return 2
    raise ValueError('Unknown central quote consumer')


def consumer_tickers(consumer):
    from common.io import bouw_bestandslijst, load_active_tickers_from_file
    consumer_years(consumer)  # Reject unknown routes before looking up files.
    if consumer in ('bot_00mail', 'bot_00ultmail'):
        return sorted({t for n in range(1, 10)
                       for t in load_active_tickers_from_file(f'data/tickers_{n:02d}.txt')})
    suffixes = ['a', 'x'] if consumer == 'bot_01beurssign' else ['a'] if consumer == 'bot_01volhunter' else ['x']
    return sorted({t for suffix in suffixes for path in bouw_bestandslijst(suffix)
                   for t in load_active_tickers_from_file(path)
                   if not t.startswith('FILE CREATION TIME')})


def materialize(folder, *, store=None, now=None, years=2, tickers=None):
    """Export only a bounded view, never expose R2 credentials to a strategy."""
    if not 1 <= years <= 15:
        raise ValueError('Invalid central materialization period')
    now = now or datetime.now(timezone.utc)
    store = store or storage()
    requested = sorted(set(universe(on_date=now.date()) if tickers is None else tickers))
    state, _ = store.catalog()
    folder = Path(folder)
    (folder / 'manifest.json').unlink(missing_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    entries, unavailable = {}, []
    for ticker in requested:
        item = state['items'].get(ticker)
        if not item:
            continue  # Initial population still pending: preserve the old route.
        if not exchange_for(ticker):
            continue  # Unknown calendar is never silently treated as a US calendar.
        cutoff = cutoff_for(ticker, now)
        if item['bytes']:
            frame, meta, _ = store.read(ticker)
            if not meta:
                raise ValueError('Reserved central history object is missing')
            if pd.Timestamp(meta['checked_through']).date() > cutoff:
                raise ValueError('Future central history')
            if meta['checked_through'] == str(cutoff):
                lower = (pd.Timestamp(cutoff) + pd.Timedelta(days=1) - pd.DateOffset(years=years)).date()
                if pd.Timestamp(meta['requested_start']).date() > lower:
                    continue
                selected = frame[frame.Date >= pd.Timestamp(lower)].reset_index(drop=True)
                if selected.empty:
                    unavailable.append(ticker)
                    continue
                # Recompute gap metadata for the selected window only.
                from common.central_history import coverage
                meta = dict(meta, requested_start=str(lower), coverage=coverage(ticker, selected, cutoff))
                raw = encode(selected, meta)
                name = key_for(ticker).rsplit('/', 1)[1]
                (folder / name).write_bytes(raw)
                entries[ticker] = dict(file=name, sha256=digest(raw))
                continue
        attempted = datetime.fromisoformat(item['attempted_at'])
        if attempted.date() == now.date() and item['status'] in ('unavailable', 'rate_limited'):
            unavailable.append(ticker)  # Do not retry the same known failure in every bot.
    value = dict(version=1, available_at=now.isoformat(), years=years,
                 entries=entries, unavailable=unavailable)
    raw = canonical(value)
    (folder / 'manifest.sha256').write_text(digest(raw))
    (folder / 'manifest.json').write_bytes(raw)  # Commit marker written last.
    return dict(reused_tickers=len(entries), unavailable=len(unavailable), folder=str(folder))


def prepared(tickers, *, period='2y', start=None, end=None, auto_adjust=True, now=None):
    """Return consumed names plus original rows; unavailable names are consumed too."""
    folder = os.getenv('CENTRAL_QUOTES_PATH')
    if not folder or auto_adjust is not True:
        return [], empty_frame()
    now = now or datetime.now(timezone.utc)
    folder = Path(folder)
    raw = (folder / 'manifest.json').read_bytes()
    if digest(raw) != (folder / 'manifest.sha256').read_text():
        raise ValueError('Central materialization manifest integrity mismatch')
    value = json.loads(raw)
    available = datetime.fromisoformat(value['available_at'])
    if value.get('version') != 1 or available > now:
        raise ValueError('Central materialization is invalid/future')
    if available.date() != now.date() or now - available > timedelta(hours=12):
        # A run can pass UTC midnight after admission. Never consume the old
        # rows; leave every ticker to the existing provider route instead.
        print('::warning::Centrale koersmaterialisatie verlopen; '
              'bestaande providerroute wordt gebruikt.', flush=True)
        return [], empty_frame()
    if not start:
        match = re.fullmatch(r'([1-9][0-9]*)(y|mo|d)', period)
        if not match:
            return [], empty_frame()
        count, unit = int(match[1]), match[2]
        if (unit == 'y' and count > value['years']) or count > 10000:
            return [], empty_frame()
    consumed, frames = [], []
    for ticker in dict.fromkeys(tickers):
        spec = value['entries'].get(ticker)
        if not spec:
            # Missing entries have no proof of historical bounds; declare them
            # consumed only for requests covered by this export's default period.
            if ticker in value['unavailable'] and not start and not end and period == f"{value['years']}y":
                consumed.append(ticker)
            continue
        name = key_for(ticker).rsplit('/', 1)[1]
        if spec['file'] != name:
            raise ValueError('Invalid central materialization filename')
        data = (folder / name).read_bytes()
        if digest(data) != spec['sha256']:
            raise ValueError('Local central ticker integrity mismatch')
        frame, meta = decode(data, ticker)
        cutoff = cutoff_for(ticker, now)
        if meta['checked_through'] != str(cutoff):
            raise ValueError('Central ticker is stale/future')
        upper = pd.Timestamp(end) if end else pd.Timestamp(cutoff) + pd.Timedelta(days=1)
        if start:
            lower = pd.Timestamp(start)
        else:
            offset = pd.DateOffset(**{dict(y='years', mo='months', d='days')[unit]: count})
            lower = upper - offset
        if (lower.tzinfo is not None or upper.tzinfo is not None or pd.isna(lower)
                or pd.isna(upper) or upper <= lower):
            raise ValueError('Invalid central request dates')
        if lower < pd.Timestamp(meta['requested_start']) or upper > pd.Timestamp(cutoff) + pd.Timedelta(days=1):
            continue  # Unsupported range stays on the original complete-provider route.
        consumed.append(ticker)
        gaps = meta['coverage']['missing_sessions']
        unexpected = meta['coverage']['unexpected_sessions']
        if gaps is None or any(lower <= pd.Timestamp(d) < upper for d in gaps + unexpected):
            continue  # Explicitly incomplete; never silently fill missing sessions.
        frames.append(frame[(frame.Date >= lower) & (frame.Date < upper)])
    result = pd.concat(frames, ignore_index=True) if frames else empty_frame()
    return consumed, result


def history(tickers, *, remaining, **kwargs):
    consumed, frame = prepared(tickers, **kwargs)
    other = [t for t in tickers if t not in set(consumed)]
    if other:
        frame = pd.concat([frame, remaining(other)], ignore_index=True)
    return frame.sort_values(['Ticker', 'Date']).reset_index(drop=True) if not frame.empty else empty_frame()
