"""Bounded durable transactions for prepared sel_par enrichment."""
import time


class EnrichmentBatch:
    """Bound prepared writes; savepoints isolate ordinary ticker failures.

    Fatal durable-publication errors inherit BaseException and escape unchanged.
    Only an acknowledged conn.commit() counts as a published batch.
    """
    def __init__(self, conn, *, enabled, ticker_limit=100, row_limit=200, seconds=15):
        self.conn = conn
        self.enabled = enabled
        self.ticker_limit = ticker_limit if enabled else 1
        self.row_limit, self.seconds = row_limit, seconds
        self.tickers = self.rows = self.commits = 0
        self.commit_seconds = 0.0
        self.started = time.monotonic()

    def begin(self):
        if not self.enabled:
            return
        with self.conn.cursor() as cur:
            cur.execute('SAVEPOINT sel_par_ticker')

    def rollback_ticker(self):
        if not self.enabled:
            self.conn.rollback()
            return
        with self.conn.cursor() as cur:
            cur.execute('ROLLBACK TO SAVEPOINT sel_par_ticker')

    def abort(self):
        self.rollback_ticker()
        if self.enabled:
            with self.conn.cursor() as cur:
                cur.execute('RELEASE SAVEPOINT sel_par_ticker')

    def finish(self, rows):
        if self.enabled:
            with self.conn.cursor() as cur:
                cur.execute('RELEASE SAVEPOINT sel_par_ticker')
        self.tickers += 1
        self.rows += rows
        if (self.tickers >= self.ticker_limit or self.rows >= self.row_limit
                or time.monotonic()-self.started >= self.seconds):
            self.flush()

    def flush(self):
        if not self.tickers:
            return
        started = time.monotonic()
        self.conn.commit()
        elapsed = time.monotonic()-started
        self.commit_seconds += elapsed
        self.commits += 1
        print('sel_par batch: '+str(dict(batch=self.commits, tickers=self.tickers,
              rows=self.rows, commit_seconds=round(elapsed,3))), flush=True)
        self.tickers = self.rows = 0
        self.started = time.monotonic()


