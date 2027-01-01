"""Real process signals must unwind leases without invoking checkpoint publication."""
from contextlib import contextmanager
import signal
from unittest.mock import MagicMock

import pytest

from common.project_cancellation import RunnerCancelled, cancellation_signals
from maintenance import project_r2_run as runner


@pytest.mark.parametrize('signum', [signal.SIGINT, signal.SIGTERM])
def test_runner_unwinds_resource_and_returns_signal_exit_code(monkeypatch, signum):
    previous = {s:signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    events = []
    @contextmanager
    def resource():
        try:
            events.append('acquired')
            yield
        finally:
            events.extend(['rollback', 'conditional_lease_release'])
    def work():
        with resource():
            signal.raise_signal(signum)
            events.append('incorrect_success')
    monkeypatch.setattr(runner, '_main', work)
    with pytest.raises(SystemExit) as stopped:
        runner.main()
    assert stopped.value.code == 128 + signum
    assert events == ['acquired', 'rollback', 'conditional_lease_release']
    assert all(signal.getsignal(s) == handler for s,handler in previous.items())


def test_signal_never_enters_checkpoint_or_ordinary_error_retry(monkeypatch):
    checkpoint = MagicMock()
    monkeypatch.setattr(runner, 'checkpoint_if_due', checkpoint)
    def interrupt(*args):
        signal.raise_signal(signal.SIGTERM)
    monkeypatch.setattr(runner, 'execute', interrupt)
    with pytest.raises(RunnerCancelled):
        with cancellation_signals():
            runner.execute_with_checkpoint(MagicMock(), 'example.module', [], '',
                                           MagicMock(), {}, MagicMock(), threshold=1000)
    checkpoint.assert_not_called()
    assert not issubclass(RunnerCancelled, Exception)


def test_escalation_during_cleanup_does_not_interrupt_lease_release():
    events = []
    with pytest.raises(RunnerCancelled):
        with cancellation_signals():
            try:
                signal.raise_signal(signal.SIGINT)
            finally:
                events.append('rollback')
                signal.raise_signal(signal.SIGTERM)
                events.append('lease_released')
    assert events == ['rollback', 'lease_released']


def test_normal_exit_and_existing_failures_are_preserved(monkeypatch):
    work = MagicMock()
    monkeypatch.setattr(runner, '_main', work)
    runner.main()
    work.assert_called_once()
    error = ValueError('unchanged failure')
    work.side_effect = error
    with pytest.raises(ValueError) as failed:
        runner.main()
    assert failed.value is error


# The shared fixture uses isolated pgserver databases, never production storage.
from test_project_checkpoint import native


def test_native_cancellation_rolls_back_and_releases_writer_lease(native, monkeypatch, tmp_path):
    import psycopg2
    from common import project_checkpoint as checkpoint
    from common.backtest_storage import R2Store, MARKER
    from common.project_journal import Journal
    from common.project_lease import Lease
    from common.project_runtime import prepared
    from common.project_db import connect
    from test_project_runtime import FilesS3, clear_runner
    source_dsn, local_dsn = native
    objects = R2Store(FilesS3(), 'private-test', 'project/v1/manifests')
    report = checkpoint.export_and_verify(source_dsn, local_dsn, objects=objects)
    journal = Journal(R2Store(objects.client, objects.bucket, 'project/v1/transactions'))
    journal.initialize(report['manifest'][MARKER]['sha256'])
    with psycopg2.connect(source_dsn) as source, source.cursor() as cur:
        cur.execute('SELECT precise FROM parent WHERE id=1')
        expected = cur.fetchone()[0]
    monkeypatch.setenv('PROJECT_DB_BACKEND', 'r2')
    monkeypatch.chdir(tmp_path)
    clear_runner(local_dsn)
    def interrupted_application():
        with prepared(local_dsn, journal, report['manifest'], objects):
            conn = connect()
            with conn.cursor() as cur:
                cur.execute('UPDATE parent SET precise=999 WHERE id=1')
            signal.raise_signal(signal.SIGTERM)
    monkeypatch.setattr(runner, '_main', interrupted_application)
    with pytest.raises(SystemExit) as stopped:
        runner.main()
    assert stopped.value.code == 143
    assert journal.read()[0]['sequence'] == 0
    lease = Lease(journal.objects).acquire()
    lease.release()  # A new owner need not wait for the old 900-second TTL.
    clear_runner(local_dsn)
    with prepared(local_dsn, journal, report['manifest'], objects):
        with connect() as conn, conn.cursor() as cur:
            cur.execute('SELECT precise FROM parent WHERE id=1')
            assert cur.fetchone()[0] == expected
