"""Bounded, resumable initial history collection and subsequent daily updates."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time

import numpy as np
import pandas as pd

from common.central_history import (COLUMNS, configuration, cutoff_for, coverage,
    day, storage, universe_requirements, validate)
from common.yahoo import YahooRateLimited


class ProviderDataUnavailable(ValueError):
    """The provider response cannot safely extend this ticker."""


def clean(frame, ticker, start, cutoff):
    if frame.empty:
        raise ProviderDataUnavailable('Provider returned no history')
    try:
        frame = frame[COLUMNS].copy().sort_values('Date').reset_index(drop=True)
        validate(frame, ticker, start, cutoff)
    except (ValueError, KeyError) as error:
        raise ProviderDataUnavailable(str(error)) from error
    return frame


def request_plan(old, meta, ticker, now, years=15):
    cutoff = cutoff_for(ticker, now)
    cfg = configuration()
    if not 1 <= years <= cfg['history_years']:
        raise ValueError('Invalid required history depth')
    start = (pd.Timestamp(cutoff) + pd.Timedelta(days=1) - pd.DateOffset(years=years)).date()
    if meta:
        if day(meta['checked_through']) > cutoff or day(meta['full_checked_on']) > now.date():
            raise ValueError('Future central history')
        start = min(start, day(meta['requested_start']))
    full = (not meta or day(meta['requested_start']) > start
            or (now.date() - day(meta['full_checked_on'])).days >= cfg['full_refresh_days'])
    lower = start if full else max(start, old.Date.max().date() - timedelta(days=7))
    return dict(cutoff=cutoff, start=start, lower=lower, end=cutoff + timedelta(days=1),
                full=full, reuse=bool(meta and day(meta['checked_through']) == cutoff and not full))


def update(store, ticker, now, loader, *, prior=None, years=15):
    old, meta, etag = prior if prior is not None else store.read(ticker)
    plan = request_plan(old, meta, ticker, now, years)
    cutoff, start, full = plan['cutoff'], plan['start'], plan['full']
    if plan['reuse'] and not meta['coverage']['missing_sessions']:
        store.checkpoint(ticker, now, 'reused')
        return dict(ticker=ticker, mode='reused', calls=0, rows=len(old))
    # Seven calendar days overlap prove that both pieces still use one adjusted
    # price basis. Any revision (including dividends/splits) reloads the full ticker.
    lower, end = plan['lower'], plan['end']
    incoming = (old.copy() if plan['reuse'] else
                clean(loader([ticker], start=str(lower), end=str(end), auto_adjust=True,
                             request_timeout=20), ticker, lower, cutoff))
    calls = 0 if plan['reuse'] else 1
    if not full and not plan['reuse']:
        overlap = old.merge(incoming, on=['Ticker', 'Date'], suffixes=('_old', '_new'))
        if overlap.empty:
            raise ProviderDataUnavailable('No overlap to prove a consistent adjusted price basis')
        changed = any(not np.allclose(overlap[c + '_old'], overlap[c + '_new'],
                       rtol=1e-10, atol=1e-12) for c in COLUMNS[2:])
        if changed:
            incoming = clean(loader([ticker], start=str(start), end=str(end), auto_adjust=True,
                                    request_timeout=20), ticker, start, cutoff)
            full = True
            calls += 1
        else:
            # Replace only the interval actually returned; keep older history.
            if set(old.loc[old.Date >= pd.Timestamp(lower), 'Date']) - set(incoming.Date):
                raise ProviderDataUnavailable('Update would silently remove an existing session')
            incoming = pd.concat([old[old.Date < pd.Timestamp(lower)], incoming], ignore_index=True)
    if meta and full and (set(old.Date) - set(incoming.Date)):
        raise ProviderDataUnavailable('Full refresh would silently remove existing sessions')
    status = coverage(ticker, incoming, cutoff)
    # Repair one bounded old gap window per attempt. Suspensions remain explicit;
    # never manufacture rows or repeatedly download a decade for a single hole.
    gaps = status['missing_sessions']
    if not full and gaps and (plan['reuse'] or day(gaps[0]) < lower):
        repair_start = max(start, day(gaps[0]) - timedelta(days=7))
        repair_end = min(cutoff, day(gaps[0]) + timedelta(days=31)) + timedelta(days=1)
        repair = clean(loader([ticker], start=str(repair_start), end=str(repair_end),
                              auto_adjust=True, request_timeout=20), ticker, repair_start, repair_end - timedelta(days=1))
        calls += 1
        overlap = incoming.merge(repair, on=['Ticker', 'Date'], suffixes=('_old', '_new'))
        if overlap.empty:
            raise ProviderDataUnavailable('No overlap for historical gap repair')
        changed = any(not np.allclose(overlap[c + '_old'], overlap[c + '_new'],
                       rtol=1e-10, atol=1e-12) for c in COLUMNS[2:])
        if changed:
            replacement = clean(loader([ticker], start=str(start), end=str(end), auto_adjust=True,
                                       request_timeout=20), ticker, start, cutoff)
            calls += 1
            if set(incoming.Date) - set(replacement.Date):
                raise ProviderDataUnavailable('Gap refresh would silently remove existing sessions')
            incoming, full = replacement, True
        else:
            selected = (incoming.Date >= pd.Timestamp(repair_start)) & (incoming.Date < pd.Timestamp(repair_end))
            if set(incoming.loc[selected, 'Date']) - set(repair.Date):
                raise ProviderDataUnavailable('Gap repair would silently remove an existing session')
            incoming = pd.concat([incoming[~selected], repair], ignore_index=True).sort_values('Date').reset_index(drop=True)
        status = coverage(ticker, incoming, cutoff)
    metadata = dict(ticker=ticker, requested_start=str(start), checked_through=str(cutoff),
        full_checked_on=str(now.date()) if full else meta['full_checked_on'], coverage=status)
    store.write(ticker, incoming, metadata, etag, now)
    return dict(ticker=ticker, mode='full' if full else 'incremental', calls=calls,
        rows=len(incoming), latest=str(incoming.Date.max().date()),
        missing_sessions=None if status['missing_sessions'] is None else len(status['missing_sessions']),
        calendar=status['calendar'])


def run(store, tickers, *, now=None, loader=None, limit=None, seconds=1200, pause=3,
        batch_size=10, report_path=None, requirements=None):
    now = now or datetime.now(timezone.utc)
    cfg = configuration()
    limit = limit or cfg['max_tickers_per_run']
    if (not 1 <= limit <= cfg['max_tickers_per_run'] or not 1 <= seconds <= 1200
            or not 0 <= pause <= 60 or not 1 <= batch_size <= 10):
        raise ValueError('Invalid central collection limits')
    if loader is None:
        from common.io import _download_yahoo_history
        loader = lambda names, **kw: _download_yahoo_history(names, '15y', kw['start'], kw['end'],
            kw['auto_adjust'], request_timeout=kw['request_timeout'])
    state, _ = store.catalog()
    report = dict(version=1, universe=len(tickers), attempted=0, results=[], stopped=None, provider_functions=0)
    def save():
        if report_path:
            Path(report_path).write_text(json.dumps(report, indent=2) + '\n')
    save()
    cooldown = state['cooldown_until']
    if cooldown and datetime.fromisoformat(cooldown) > now:
        report.update(stopped='provider_cooldown', cooldown_until=cooldown)
        save()
        return report
    items = state['items']
    due = [t for t in sorted(set(tickers)) if t not in items
           or now - datetime.fromisoformat(items[t]['attempted_at']) >= timedelta(hours=20)]
    # Never restart with the first alphabetical tickers after a partial run.
    due.sort(key=lambda t: (items.get(t, {}).get('attempted_at', ''), t))
    deadline = time.monotonic() + seconds
    for offset in range(0, min(len(due), limit), batch_size):
        if time.monotonic() >= deadline:
            report['stopped'] = 'time_budget'
            break
        if offset and pause:
            time.sleep(pause)
        batch = due[offset:min(offset + batch_size, limit)]
        previous = {t: store.read(t) for t in batch}
        plans = {t: request_plan(*previous[t][:2], t, now, (requirements or {}).get(t, 15)) for t in batch}
        groups = {}
        for ticker, plan in plans.items():
            if not plan['reuse']:
                groups.setdefault((str(plan['lower']), str(plan['end'])), []).append(ticker)
        cached = {}
        def batched_loader(names, **kwargs):
            bounds = (kwargs['start'], kwargs['end'])
            if bounds not in groups or not set(names) <= set(groups[bounds]):
                report['provider_functions'] += 1
                return loader(names, **kwargs)
            if bounds not in cached:
                report['provider_functions'] += 1
                cached[bounds] = loader(groups[bounds], **kwargs)
            frame = cached[bounds]
            return frame.loc[frame.Ticker.isin(names)].copy() if not frame.empty else frame
        for ticker in batch:
            report['attempted'] += 1
            try:
                result = update(store, ticker, now, batched_loader, prior=previous[ticker],
                                years=(requirements or {}).get(ticker, 15))
            except YahooRateLimited:
                store.checkpoint(ticker, now, 'rate_limited', cooldown=True)
                report['stopped'] = 'provider_rate_limit'
                break
            except ProviderDataUnavailable as error:
                store.checkpoint(ticker, now, 'unavailable')
                result = dict(ticker=ticker, mode='unavailable', reason=str(error))
            report['results'].append(result)
            save()  # A fatal later failure still has a progress report.
        if report['stopped']:
            break
    current, _ = store.catalog()
    report.update(pending_this_cycle=max(0, len(due) - report['attempted']),
        stored=sum(current['items'].get(t, {}).get('bytes', 0) > 0 for t in tickers),
        never_attempted=sum(t not in current['items'] for t in tickers),
        reserved_bytes=sum(x['bytes'] for x in current['items'].values()))
    save()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', action='store_true', help='List scope without R2/provider access')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--fetch', action='store_true', help='Materialize saved input without provider requests')
    parser.add_argument('--consumer')
    parser.add_argument('--folder', default='central-quotes')
    args = parser.parse_args()
    if args.fetch:
        from common.central_quote_reader import materialize, consumer_tickers, consumer_years
        report = materialize(args.folder, years=consumer_years(args.consumer),
                             tickers=consumer_tickers(args.consumer))
        if os.getenv('GITHUB_ENV'):
            with open(os.environ['GITHUB_ENV'], 'a') as output:
                output.write('CENTRAL_QUOTES_PATH=' + str(Path(args.folder).resolve()) + '\n')
        print(json.dumps(report))
        return
    rejected = []
    requirements = universe_requirements(rejected=rejected)
    tickers = list(requirements)
    target = Path('central-history')
    target.mkdir(exist_ok=True)
    (target / 'universe-rejections.json').write_text(
        json.dumps(dict(rejected=rejected, count=len(rejected)), indent=2) + '\n')
    if rejected:
        print(json.dumps(dict(status='invalid_universe_rows_quarantined', count=len(rejected))), flush=True)
    if args.plan:
        report = dict(version=1, universe=len(tickers), history_years=configuration()['history_years'],
                      tickers=tickers, policy=configuration(),
                      depth_counts={str(y): list(requirements.values()).count(y) for y in (2, 5, 15)})
    else:
        if os.getenv('GITHUB_REF') != 'refs/heads/main':
            raise ValueError('Central history publication requires main')
        report = dict(status='failed_before_completion')
        try:
            report = run(storage(), tickers, limit=args.limit, report_path=target / 'report.json',
                         requirements=requirements)
        except Exception as error:
            if (target / 'report.json').exists():
                report = json.loads((target / 'report.json').read_text())
            report.update(status='failed', failure_type=type(error).__name__)
            (target / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
            raise
    (target / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k not in ('tickers', 'results')}))


if __name__ == '__main__':
    main()
