"""Fetch and calculate sel_par inputs without holding the production R2 writer."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time

from maintenance.sel_par_prepared import frame_data, save_ticker


def prepare_inputs(conn, cutoff, root, *, workers=2):
    import yfinance as yf
    from common.yahoo import stop_on_throttle, YahooRateLimited
    from maintenance.sel_par_direct import enrichment_plan, closed_history, DataUnavailable
    from scripts.bouw_generieke_technicals import bereken_indicatoren
    from scripts.bouw_generieke_fundamentals import haal_fundamentals_op
    if type(workers) is not int or not 1 <= workers <= 4:
        raise ValueError('Preparation workers must be 1..4')
    rows, grouped = enrichment_plan(conn, cutoff)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root/'manifest.json').unlink(missing_ok=True)
    report = dict(version=1, status='running', cutoff=str(cutoff), tickers={},
                  created_at=datetime.now(timezone.utc).isoformat(), workers=workers,
                  r2_writer_requested=False)
    report['tickers_pending'] = len(grouped)
    # Match the existing per-run writer budget and retain partial progress.
    grouped = dict(list(grouped.items())[:2000])
    if grouped:
        start = (date.fromisoformat(min(str(r['datum']) for r in rows))-timedelta(days=550)).isoformat()
        end = (cutoff+timedelta(days=1)).isoformat()
        with stop_on_throttle():
            benchmark = yf.Ticker('^GSPC').history(start=start, end=end, auto_adjust=True, timeout=20)
        index = closed_history(benchmark, cutoff).Close if benchmark is not None and not benchmark.empty else None

        def fetch(item):
            ticker, selections = item
            payload = dict(ticker=ticker, earliest_selection=min(str(r['datum']) for r in selections),
                           fund_requested=any(not r.get('fundamentals_aanwezig') for r in selections))
            try:
                if '/' in ticker:
                    raise DataUnavailable('Pairsymbool: geen afzonderlijk aandeel')
                with stop_on_throttle():
                    hist = yf.Ticker(ticker).history(start=start, end=end, auto_adjust=False, timeout=20)
                if hist is None or hist.empty:
                    raise DataUnavailable('Geen koershistorie')
                hist = closed_history(hist, cutoff)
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
                # Preserve independent successful tickers, but never turn a
                # provider/system error into usable data or a completed release.
                payload['error'] = type(error).__name__+': '+str(error)[:180]
            return ticker, save_ticker(root, ticker, payload)

        # Submit only one bounded batch at a time. A provider stop prevents the
        # next batch; at most workers requests are already in flight.
        items = list(grouped.items())
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for offset in range(0, len(items), workers):
                for ticker, entry in pool.map(fetch, items[offset:offset+workers]):
                    report['tickers'][ticker] = entry
                print(f'Prepared sel_par {len(report["tickers"])}/{len(items)} tickers outside R2 writer', flush=True)
                time.sleep(0.3)
    report['status'] = 'completed'
    (root/'manifest.json').write_text(json.dumps(report, indent=2)+'\n')
    return report


def main():
    import psycopg2
    from psycopg2.extras import Json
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
        with conn:
            with conn.cursor() as cur:
                cur.execute('SELECT public.zaai_sel_par(%s,%s,%s)', (cutoff, os.getenv('FORCE_REFRESH') == 'true', Json({})))
                cur.execute((ROOT/'maintenance/sql/20261122_sel_par_selection_snapshots.sql').read_text())
        report = prepare_inputs(conn, cutoff, 'prepared-inputs',
                                workers=int(os.getenv('SEL_PAR_PREPARE_WORKERS', '2')))
    report.update(snapshot_head=boundary[0], restore_seconds=round(restore_seconds,3),
                  provider_seconds=round(time.monotonic()-provider_started,3))
    Path('results/sel_par_prepare.json').write_text(json.dumps(report,indent=2)+'\n')
    Path('prepared-inputs/manifest.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
