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


def test_one_hundred_one_prepared_tickers_publish_in_two_batches_with_final_flush():
    conn = MagicMock()
    batch = EnrichmentBatch(conn, enabled=True, seconds=1000)
    for _ in range(101):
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


def test_row_and_elapsed_limits_still_flush_before_ticker_limit(monkeypatch):
    clock = [0.]
    monkeypatch.setattr('maintenance.sel_par_batches.time.monotonic', lambda:clock[0])
    conn = MagicMock()
    batch = EnrichmentBatch(conn, enabled=True)
    batch.begin(); batch.finish(200)
    assert conn.commit.call_count == 1
    batch.begin(); clock[0] = 16.; batch.finish(1)
    assert conn.commit.call_count == 2


def test_prepared_workload_reduces_commits_without_expanding_row_or_time_limits(monkeypatch):
    monkeypatch.setattr('maintenance.sel_par_batches.time.monotonic', lambda:0.)
    counts = []
    for options in ({'ticker_limit': 20}, {}):
        conn = MagicMock()
        batch = EnrichmentBatch(conn, enabled=True, **options)
        for _ in range(1505):
            batch.begin()
            batch.finish(1)
            assert batch.rows < 200
        batch.flush()
        counts.append(batch.commits)
        assert batch.row_limit == 200 and batch.seconds == 15
    assert counts == [76, 16]


def test_dense_history_still_publishes_at_existing_row_boundary():
    conn = MagicMock()
    batch = EnrichmentBatch(conn, enabled=True, seconds=1000)
    for _ in range(49):
        batch.begin(); batch.finish(4)
    conn.commit.assert_not_called()
    batch.begin(); batch.finish(4)
    conn.commit.assert_called_once()
    assert batch.commits == 1 and batch.tickers == batch.rows == 0


def test_unprepared_provider_route_still_commits_each_ticker():
    conn = MagicMock()
    batch = EnrichmentBatch(conn, enabled=False)
    for _ in range(3):
        batch.begin(); batch.finish(1)
    assert conn.commit.call_count == 3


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
