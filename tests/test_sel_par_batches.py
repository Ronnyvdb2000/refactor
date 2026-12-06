"""Batch boundaries and ticker isolation against real SQL savepoints."""
import sqlite3
from unittest.mock import MagicMock

import pytest
from maintenance.sel_par_batches import EnrichmentBatch


class Connection:
    def __init__(self):
        self.db = sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE progress(id integer)')
        self.commits = 0

    def cursor(self):
        from contextlib import contextmanager
        @contextmanager
        def cursor():
            yield self.db.cursor()
        return cursor()

    def commit(self):
        self.db.commit()
        self.commits += 1


def test_twenty_one_tickers_publish_in_two_batches_with_final_flush():
    conn = MagicMock()
    batch = EnrichmentBatch(conn, enabled=True, seconds=1000)
    for _ in range(21):
        batch.begin()
        batch.finish(1)
    assert conn.commit.call_count == 1
    batch.flush()
    assert conn.commit.call_count == 2 and batch.commits == 2
    batch.flush()
    assert conn.commit.call_count == 2


def test_failure_rolls_back_only_current_ticker_before_final_short_batch():
    conn = Connection()
    conn.db.execute('BEGIN')  # Like PostgreSQL, RELEASE must not commit the outer transaction.
    batch = EnrichmentBatch(conn, enabled=True, seconds=1000)
    for ident in (1, 2, 3):
        batch.begin()
        conn.db.execute('INSERT INTO progress VALUES(?)', (ident,))
        if ident == 2:
            with pytest.raises(sqlite3.OperationalError):
                conn.db.execute('INSERT INTO missing_table VALUES(2)')
            batch.abort()
        else:
            batch.finish(1)
    batch.flush()
    assert conn.db.execute('SELECT id FROM progress ORDER BY id').fetchall() == [(1,), (3,)]
    assert conn.commits == 1


def test_row_and_elapsed_limits_flush_before_twenty_tickers(monkeypatch):
    clock = [0.]
    monkeypatch.setattr('maintenance.sel_par_batches.time.monotonic', lambda:clock[0])
    conn = MagicMock()
    batch = EnrichmentBatch(conn, enabled=True)
    batch.begin(); batch.finish(200)
    assert conn.commit.call_count == 1
    batch.begin(); clock[0] = 16.; batch.finish(1)
    assert conn.commit.call_count == 2


def test_publication_failure_is_fatal_and_never_reported_as_committed():
    from common.project_commit import DurabilityFailure
    conn = MagicMock()
    conn.commit.side_effect = DurabilityFailure('failed acknowledgement')
    batch = EnrichmentBatch(conn, enabled=True, ticker_limit=1)
    batch.begin()
    with pytest.raises(DurabilityFailure):
        batch.finish(1)
    assert batch.commits == 0
    conn.rollback.assert_not_called()
