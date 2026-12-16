"""Explicit runner bootstrap. Production workflows are not switched by importing it."""
from contextlib import contextmanager
from common.project_maintenance import coordinated_runtime
import secrets
import tempfile
import json
import time
from pathlib import Path

import psycopg2
from psycopg2.extensions import make_dsn,parse_dsn

from common.backtest_storage import MARKER
from common.project_checkpoint import validate_local,download,verify_restore
from common.project_changes import install,pending
from common.project_access import configure,ROLE
from common.project_commit import RecoveryTestConnection,DurabilityFailure
from common.project_lease import Lease,Heartbeat,LeaseLost
from common.project_recovery import recover
from common.project_db import runtime_session
from common.project_locale import database_locale,require_compatible

OPTIONS = '-c timezone=UTC -c extra_float_digits=3 -c standard_conforming_strings=on'


@contextmanager
def _phase(timings, name):
    started = time.monotonic()
    try:
        yield
    finally:
        timings[name] = round(time.monotonic() - started, 3)


class Runtime:
    def __init__(self, dsn, journal, lease):
        validate_local(dsn)
        if parse_dsn(dsn).get('user') != ROLE:
            raise ValueError('Prepared application connections require the restricted runner role')
        self.dsn,self.journal,self.lease = dsn,journal,lease
        self.connections = []
        self.closed = False

    def connect(self, **kwargs):
        if self.closed:
            raise DurabilityFailure('Project runner runtime is already closed')
        if (set(kwargs)-{'connect_timeout','application_name','cursor_factory','options'}
                or kwargs.get('options',OPTIONS) != OPTIONS):
            raise ValueError('Connection overrides cannot bypass the prepared runtime')
        self.lease.require()
        state, etag = self.journal.read()
        if state.get('writer') != self.lease.owner:
            raise DurabilityFailure('Prepared runner lost its fenced project head')
        kwargs['options'] = OPTIONS
        conn = psycopg2.connect(self.dsn,connection_factory=RecoveryTestConnection,**kwargs)
        try:
            conn.attach(self.journal,state,etag,lease=self.lease)
        except BaseException:
            conn.close()
            raise
        self.connections.append(conn)
        return conn

    def close(self):
        self.closed = True
        for conn in self.connections:
            conn.close()  # Native close rolls back any uncommitted caller work.


@coordinated_runtime
@contextmanager
def prepared(local_dsn, journal, checkpoint_reference, checkpoint_objects):
    """Restore a verified immutable checkpoint, fence, recover and bind writers.

    Requires a pristine dedicated database. The caller must explicitly select
    PROJECT_DB_BACKEND=r2. No head initialization or source fallback occurs here.
    """
    validate_local(local_dsn)
    lease = Lease(journal.objects).acquire()
    acquired_at = time.monotonic()
    ready_at = None
    restore_phases = {}
    runtime = admin = None
    failed = True
    try:
        with Heartbeat(lease):
            state, etag = journal.read()
            if checkpoint_reference[MARKER]['sha256'] != state['checkpoint']:
                # Another writer can compact while this runner waits for its
                # lease. Resolve the verified head again after acquisition.
                candidate = state.get('checkpoint_reference')
                if candidate is None or candidate[MARKER]['sha256'] != state['checkpoint']:
                    raise ValueError('Configured checkpoint does not match the project head')
                checkpoint_reference = candidate
            manifest = checkpoint_objects.read(checkpoint_reference)
            if manifest.get('version') != 1 or manifest.get('phase') != 'shadow_verified':
                raise ValueError('An explicitly verified project checkpoint is required')
            if 'database_locale' in manifest:
                locale_connection = psycopg2.connect(local_dsn)
                try:
                    require_compatible(manifest['database_locale'],database_locale(locale_connection))
                finally:
                    locale_connection.close()
            journal.fence(state,etag,lease.owner)
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp)/'project.dump'
                with _phase(restore_phases, 'checkpoint_download_seconds'):
                    download(checkpoint_objects,manifest['dump'],path)
                with _phase(restore_phases, 'checkpoint_restore_verify_seconds'):
                    verify_restore(path,local_dsn,manifest['tables'],manifest['schema'],
                                   sequences=manifest.get('sequence_states'),
                                   reference_inventory=manifest.get('reference_inventory'))
            with _phase(restore_phases, 'capture_install_seconds'):
                admin = psycopg2.connect(local_dsn,options=OPTIONS)
                install(admin)
                admin.commit()
            recovery_metrics = {}
            with _phase(restore_phases, 'journal_recovery_seconds'):
                recover(admin,journal,state['checkpoint'],metrics=recovery_metrics)
            # pg_dump does not preserve planner statistics. Refresh them after
            # journal replay, before any application joins the restored tables.
            with _phase(restore_phases, 'analyze_seconds'):
                with admin.cursor() as cur:
                    cur.execute('ANALYZE')
                admin.commit()
            print('Project R2 planner statistics refreshed', flush=True)
            with _phase(restore_phases, 'access_configure_seconds'):
                password = secrets.token_urlsafe(32)
                configure(admin,password)
                admin.commit()
            runtime = Runtime(make_dsn(local_dsn,user=ROLE,password=password),journal,lease)
            runtime.recovery_metrics = recovery_metrics
            ready_at = time.monotonic()
            with runtime_session(runtime):
                yield runtime
            runtime.close()
            lease.require()
            with admin.cursor() as cur:
                cur.execute('SELECT poisoned FROM project_r2_internal.runtime_state WHERE id=true')
                if cur.fetchone()[0]:
                    raise DurabilityFailure('Project runner was invalidated by a storage failure')
            if pending(admin):
                raise DurabilityFailure('Unpublished committed rows remain in the runner')
            admin.rollback()
            failed = False
    finally:
        if runtime is not None:
            runtime.close()
        if admin is not None:
            admin.close()
        try:
            lease.release()
        except LeaseLost:
            if not failed:
                raise
        finally:
            # Timing is diagnostic only and must never mask durability failures.
            try:
                ended = time.monotonic()
                timing = dict(status='failed' if failed else 'completed',
                              lease_seconds=round(ended-acquired_at,3),
                              restore_seconds=round((ready_at or ended)-acquired_at,3),
                              application_seconds=round(ended-ready_at,3) if ready_at else 0,
                              restore_phases=restore_phases)
                path = Path('results/project_r2_writer_timing.json')
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(timing,indent=2)+'\n')
                print('Project R2 writer timing: '+json.dumps(timing),flush=True)
            except Exception:
                pass
