"""Fetch and calculate sel_par inputs without holding the production R2 writer."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import time

from maintenance.sel_par_prepared import frame_data, save_ticker


def invalid_price_dates(history, selections):
    """Report incomplete required OHLC bars; never manufacture a close price."""
    from common.model_inputs import technical_day
    from maintenance.sel_par_direct import finite
    bad = []
    for selection in selections:
        day = technical_day(selection['datum'])
        if day not in history.index:
            bad.append(str(day.date()))
            continue
        row = history.loc[day]
        prices = [finite(row.get(name)) for name in ('Open', 'High', 'Low', 'Close')]
        adj = finite(row.get('Adj Close')) if 'Adj Close' in history else prices[-1]
        if (any(v is None or v <= 0 for v in prices) or adj is None or adj <= 0
                or prices[1] < max(prices[0], prices[2], prices[3])
                or prices[2] > min(prices[0], prices[3])):
            bad.append(str(day.date()))
    return sorted(set(bad))


def fetch_price_history(client, start, end, cutoff, selections):
    """One repair attempt outside writer on incomplete provider bars."""
    from common.yahoo import stop_on_throttle
    from maintenance.sel_par_direct import closed_history, DataUnavailable
    with stop_on_throttle():
        history = client.history(start=start, end=end, auto_adjust=False, timeout=20)
    if history is None or history.empty:
        raise DataUnavailable('Geen koershistorie')
    history = closed_history(history, cutoff)
    bad = invalid_price_dates(history, selections)
    if bad:
        with stop_on_throttle():
            repaired = client.history(start=start, end=end, auto_adjust=False, repair=True, timeout=20)
        if repaired is not None and not repaired.empty:
            repaired = closed_history(repaired, cutoff)
            if not invalid_price_dates(repaired, selections):
                return repaired, dict(repair_attempted=True, repair_succeeded=True)
        # Retain original data for diagnostics and other dates. Publication still
        # rejects the incomplete snapshot; no stale bar or filled close is used.
        return history, dict(repair_attempted=True, repair_succeeded=False,
                             invalid_price_dates=bad)
    return history, dict(repair_attempted=False)


PROVIDER_RETRY_DELAYS = (60, 180, 600)


def cooldown(budget):
    from common.yahoo import YahooRateLimited
    try:
        delay = next(budget)
    except StopIteration:
        raise YahooRateLimited('Yahoo retrybudget uitgeput; geen featurevrijgave') from None
    print(f'Yahoo-limiet: {delay}s rust buiten de R2-writer; voortgang behouden', flush=True)
    time.sleep(delay)


def prepared_batches(items, fetch, workers, budget):
    """Drain the current batch, retain successes, then retry only throttled inputs."""
    from common.yahoo import is_rate_limit, YahooRateLimited
    pending = list(items)
    width = workers
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while pending:
            batch, rest = pending[:width], pending[width:]
            futures = {pool.submit(fetch, item): item for item in batch}
            throttled = []
            for future in as_completed(futures):
                try:
                    result = future.result()
                except Exception as error:
                    if not isinstance(error, YahooRateLimited) and not is_rate_limit(error):
                        raise
                    throttled.append(futures[future])
                else:
                    yield result
            if throttled:
                # No requests remain in flight during cooldown. Never submit the
                # next batch first, and do not replay already completed tickers.
                cooldown(budget)
                width = 1
                keys = {item[0] for item in throttled}
                pending = [item for item in batch if item[0] in keys] + rest
            else:
                pending = rest
                time.sleep(0.3)


def prepare_inputs(conn, cutoff, root, *, workers=2, retry_delays=(), reuse_root=None):
    import yfinance as yf
    from common.yahoo import stop_on_throttle, YahooRateLimited, is_rate_limit
    from maintenance.sel_par_direct import enrichment_plan, closed_history, DataUnavailable
    from scripts.bouw_generieke_technicals import bereken_indicatoren
    from scripts.bouw_generieke_fundamentals import haal_fundamentals_op
    if type(workers) is not int or not 1 <= workers <= 4:
        raise ValueError('Preparation workers must be 1..4')
    retry_delays = tuple(retry_delays)
    if retry_delays not in ((), PROVIDER_RETRY_DELAYS):
        raise ValueError('Provider retries require the reviewed bounded delays')
    budget = iter(retry_delays)
    rows, grouped = enrichment_plan(conn, cutoff)
    root = Path(root)
    if reuse_root and Path(reuse_root).resolve() == root.resolve():
        raise ValueError('Reuse source must be separate from preparation output')
    root.mkdir(parents=True, exist_ok=True)
    (root/'manifest.json').unlink(missing_ok=True)
    report = dict(version=1, status='running', cutoff=str(cutoff), tickers={},
                  created_at=datetime.now(timezone.utc).isoformat(), workers=workers,
                  r2_writer_requested=False)
    report['tickers_pending'] = len(grouped)
    # Match the existing per-run writer budget and retain partial progress.
    grouped = dict(list(grouped.items())[:4000])
    if reuse_root:
        from maintenance.sel_par_prepared import PreparedInputs
        cache = PreparedInputs(reuse_root, cutoff)
        cache.require_tickers(grouped)
        # Preserve provider observation times and the original 24-hour expiry.
        # Validation and writer checks remain identical to newly fetched input.
        for ticker, selections in grouped.items():
            try:
                cache.load(ticker, selections)
            except DataUnavailable:
                pass  # An explicitly unavailable ticker remains unavailable.
            entry = cache.manifest['tickers'][ticker]
            shutil.copyfile(cache.root / entry['file'], root / entry['file'])
            report['tickers'][ticker] = dict(entry)
        report.update(status='completed', created_at=cache.manifest['created_at'],
                      reused_preparation=dict(snapshot_head=cache.manifest.get('snapshot_head'),
                                              tickers=len(grouped)))
        (root/'manifest.json').write_text(json.dumps(report, indent=2)+'\n')
        print(f'Reused {len(grouped)} verified provider inputs; no provider requests', flush=True)
        return report
    if grouped:
        start = (date.fromisoformat(min(str(r['datum']) for r in rows))-timedelta(days=550)).isoformat()
        end = (cutoff+timedelta(days=1)).isoformat()
        while True:
            try:
                with stop_on_throttle():
                    benchmark = yf.Ticker('^GSPC').history(start=start, end=end, auto_adjust=True, timeout=20)
                break
            except Exception as error:
                if not isinstance(error, YahooRateLimited) and not is_rate_limit(error):
                    raise
                cooldown(budget)
        index = closed_history(benchmark, cutoff).Close if benchmark is not None and not benchmark.empty else None

        def fetch(item):
            ticker, selections = item
            payload = dict(ticker=ticker, earliest_selection=min(str(r['datum']) for r in selections),
                           fund_requested=any(not r.get('fundamentals_aanwezig') for r in selections))
            try:
                if '/' in ticker:
                    raise DataUnavailable('Pairsymbool: geen afzonderlijk aandeel')
                hist, price_quality = fetch_price_history(
                    yf.Ticker(ticker), start, end, cutoff, selections)
                payload['price_quality'] = price_quality
                adjusted = hist.copy()
                if 'Adj Close' in hist:
                    factor = hist['Adj Close']/hist['Close']
                    for column in ('Open','High','Low','Close'):
                        adjusted[column] = hist[column]*factor
                indicators = bereken_indicatoren(adjusted, index)
                fund, status = None, 'niet_nodig'
                if payload['fund_requested']:
                    with stop_on_throttle():
                        fund, status = haal_fundamentals_op(ticker)
                    if status == 'rate_limit':
                        raise YahooRateLimited('Fundamentals providerstop')
                payload.update(history=frame_data(hist), indicators=frame_data(indicators),
                               fundamentals=fund, fund_status=status,
                               observed_at=datetime.now(timezone.utc).isoformat())
            except DataUnavailable as error:
                payload['unavailable'] = str(error)
            except YahooRateLimited:
                raise
            except Exception as error:
                if is_rate_limit(error):
                    raise YahooRateLimited('Yahoo providerstop') from None
                # Preserve independent successful tickers, but never turn a
                # provider/system error into usable data or a completed release.
                payload['error'] = type(error).__name__+': '+str(error)[:180]
            return ticker, save_ticker(root, ticker, payload)

        for ticker, entry in prepared_batches(grouped.items(), fetch, workers, budget):
            report['tickers'][ticker] = entry
            print(f'Prepared sel_par {len(report["tickers"])}/{len(grouped)} tickers outside R2 writer', flush=True)
    report['status'] = 'completed'
    (root/'manifest.json').write_text(json.dumps(report, indent=2)+'\n')
    return report


def check_preparation_sources(conn, cutoff):
    """Stop before provider work when durable cycles contradict GitHub success."""
    from maintenance.refresh_sel_par import (sources, get_runs, durable_source_runs,
                                              readiness, require_source_coverage, partial_ok)
    from common.run_manifest import source_coverage
    config = sources()
    rows = get_runs(os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'], cutoff)
    report = readiness(config, durable_source_runs(rows, cutoff, connection=conn), cutoff)
    path = Path('results/sel_par_prepare_sources.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(selection_cutoff=str(cutoff), r2_writer_requested=False,
                                    sources=report), indent=2)+'\n')
    print(json.dumps(dict(status='durable_source_check_before_providers', **report)), flush=True)
    from maintenance.source_repair_policy import manual_partial_repair
    source_coverage(report)  # Active collection/publication always blocks.
    required = (os.getenv('GITHUB_EVENT_NAME') != 'workflow_dispatch'
                or (bool(getattr(config, 'suspended_sources', []))
                    and not manual_partial_repair(os.environ)))
    require_source_coverage(report, required and not partial_ok(
        report, config, cutoff, datetime.now(timezone.utc)))
    return report


def main():
    import psycopg2
    from common.backtest_storage import R2Store, store, MARKER
    from common.project_configuration import backend
    from common.project_journal import Journal
    from common.project_snapshot import restore_snapshot
    from maintenance.project_r2_run import checkpoint_reference
    from maintenance.refresh_sel_par import selection_cutoff, ROOT
    config = json.loads(Path('config/project_runtime.json').read_text())
    if backend(config) != 'r2' or os.getenv('PROJECT_DB_BACKEND') != 'r2':
        raise RuntimeError('Preparation requires explicitly activated R2')
    started = datetime.fromisoformat(os.environ['REFRESH_STARTED_AT'])
    cutoff = selection_cutoff(started)
    base = store()
    namespace = config['namespace']
    journal = Journal(R2Store(base.client, base.bucket, namespace+'/transactions'), namespace)
    boundary = journal.read()
    reference = checkpoint_reference(config, boundary[0])
    reference[MARKER].setdefault('bucket', base.bucket)
    snapshots = R2Store(base.client, base.bucket, 'project/v1/manifests')
    dsn = os.environ['LOCAL_PROJECT_VERIFY_DB_URL']
    restore_started = time.monotonic()
    restore_snapshot(dsn, journal, reference, snapshots, boundary)
    restore_seconds = time.monotonic()-restore_started
    provider_started = time.monotonic()
    # Seed only this disposable planning database. No runtime, journal append,
    # fence, lease, feature release or notification is enabled here.
    with closing(psycopg2.connect(dsn)) as conn:
        check_preparation_sources(conn, cutoff)
        with conn:
            with conn.cursor() as cur:
                from maintenance.sel_par_seed import seed_selections
                seed_selections(cur, cutoff, os.getenv('FORCE_REFRESH') == 'true', {})
                cur.execute((ROOT/'maintenance/sql/20261122_sel_par_selection_snapshots.sql').read_text())
        report = prepare_inputs(conn, cutoff, 'prepared-inputs',
                                workers=int(os.getenv('SEL_PAR_PREPARE_WORKERS', '1')),
                                retry_delays=PROVIDER_RETRY_DELAYS,
                                reuse_root=os.getenv('SEL_PAR_REUSE_INPUTS') or None)
    report.update(snapshot_head=boundary[0], restore_seconds=round(restore_seconds,3),
                  provider_seconds=round(time.monotonic()-provider_started,3))
    Path('results/sel_par_prepare.json').write_text(json.dumps(report,indent=2)+'\n')
    Path('prepared-inputs/manifest.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
