from contextlib import closing

import psycopg2
import pytest

from common import project_checkpoint as checkpoint
from common.backtest_storage import MARKER, R2Store
from common.project_db import connect, current_runtime
from common.project_journal import Journal
from common.project_runtime import prepared
from common.project_snapshot import restore_snapshot
from test_project_checkpoint import native
from test_project_runtime import FilesS3, clear_runner


@pytest.fixture
def snapshot_database(native):
    try:
        yield native
    finally:
        # Other native fixtures share this service and expect an empty database.
        clear_runner(native[1])


def test_native_snapshot_replays_frozen_head_without_fencing_or_lease(snapshot_database, monkeypatch):
    source_dsn, local_dsn = snapshot_database
    client = FilesS3()
    objects = R2Store(client, 'private-test', 'project/v1/manifests')
    report = checkpoint.export_and_verify(source_dsn, local_dsn, objects=objects)
    journal = Journal(R2Store(client, 'private-test', 'project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'], report['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND', 'r2')
    boundaries = []
    for value in (7, 9):
        clear_runner(local_dsn)
        with prepared(local_dsn, journal, report['manifest'], objects):
            with connect() as conn:
                with conn.cursor() as cur:
                    cur.execute('UPDATE parent SET precise=%s WHERE id=1', (value,))
        boundaries.append(journal.read())
    clear_runner(local_dsn)
    def forbidden(*args, **kwargs):
        pytest.fail('Snapshot must not acquire or publish a writer')
    monkeypatch.setattr('common.project_lease.Lease.acquire', forbidden)
    monkeypatch.setattr(journal, 'fence', forbidden)
    assert restore_snapshot(local_dsn, journal, report['manifest'], objects, boundaries[0]) == boundaries[0][0]
    with closing(psycopg2.connect(local_dsn)) as conn, conn.cursor() as cur:
        cur.execute('SELECT precise FROM parent WHERE id=1')
        assert cur.fetchone()[0] == 7
    assert journal.read() == boundaries[1]  # Production remains newer, with value 9.
    assert current_runtime() is None


def test_snapshot_rejects_production_destination_before_storage():
    with pytest.raises(ValueError, match='isolated'):
        restore_snapshot('postgresql://production.invalid/project_r2_verify', None, None, None, None)
