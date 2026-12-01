"""Native commit acknowledgement prototype for isolated PostgreSQL tests only.

Not enabled by project_db: writer leases, schema guards, startup recovery and
full workflow integration must be completed before production use.
"""
from uuid import uuid4
from contextlib import contextmanager
from pathlib import Path
import tempfile
import json
import re

from psycopg2.extensions import connection, cursor, parse_dsn
from psycopg2 import ProgrammingError

from common.project_sql_guard import validate

from common.project_changes import pending
from common.project_sequences import snapshot


class DurabilityFailure(BaseException):
    """Fatal storage failure; ordinary bot Exception handlers must not suppress it."""


def failure_details(error, phase, changes=None):
    # Never include SQL, rows, DSNs or arbitrary exception messages in evidence.
    details=dict(phase=phase,error_type=type(error).__name__)
    code=getattr(error,'pgcode',None)
    if isinstance(code,str) and re.fullmatch('[A-Z0-9]{5}',code):details['sqlstate']=code
    response=getattr(error,'response',{})
    status=response.get('ResponseMetadata',{}).get('HTTPStatusCode') if isinstance(response,dict) else None
    if type(status) is int and 100<=status<=599:details['storage_http_status']=status
    if changes is not None:
        details.update(change_count=len(changes),captured_characters=sum(
            len(row.get(field) or '') for row in changes for field in ('old','new')))
    if isinstance(error,ValueError):
        reason={'Backtest object exceeds raw size limit':'object_raw_size_limit',
                'Compressed object exceeds limit':'object_compressed_size_limit'}.get(str(error))
        if reason:details['reason']=reason
    return details


class GuardedCursor:
    def _check(self, statement=None):
        self.connection._check_poison()
        if statement is not None and not self.connection._internal:
            if hasattr(statement,'as_string'):
                statement = statement.as_string(self.connection)
            if isinstance(statement,bytes):
                statement = statement.decode(self.connection.encoding)
            validate(statement)

    def execute(self, query, vars=None):
        self._check(query)
        return super().execute(query,vars)

    def executemany(self, query, vars_list):
        self._check(query)
        return super().executemany(query,vars_list)

    def fetchone(self):
        self._check()
        return super().fetchone()

    def fetchall(self):
        self._check()
        return super().fetchall()

    def fetchmany(self, *args):
        self._check()
        return super().fetchmany(*args)

    def __next__(self):
        self._check()
        return super().__next__()

    def copy_from(self, *args, **kwargs):
        raise ValueError('COPY requires separate durable capture validation')

    copy_to = copy_from
    copy_expert = copy_from
    callproc = copy_from


class RecoveryTestConnection(connection):
    def __init__(self, dsn, *args, **kwargs):
        params = parse_dsn(dsn)
        if (params.get('host') not in ('localhost','127.0.0.1','::1')
                or params.get('dbname') != 'project_r2_verify'
                or params.get('hostaddr') not in (None,'127.0.0.1','::1')):
            raise ValueError('Commit prototype requires isolated localhost/project_r2_verify')
        super().__init__(dsn, *args, **kwargs)
        self._journal = None
        self._internal = False
        self._lease = None
        self._poisoned = False
        self._poison_path = None
        self._entered = False

    @contextmanager
    def _io(self):
        previous = self._internal
        self._internal = True
        try:
            yield
        finally:
            self._internal = previous

    def attach(self, journal, state, etag, lease=None):
        with self._io():
            return self._attach(journal,state,etag,lease)

    def _attach(self, journal, state, etag, lease):
        if self._journal is not None:
            raise ValueError('Journal is already attached')
        if 'writer' in state:
            if lease is None or state['writer'] != lease.owner:
                raise ValueError('Fenced journal requires the matching writer lease')
            lease.require()
        self._lease = lease
        if not hasattr(journal,'_runtime_id'):
            journal._runtime_id = str(uuid4())
        identity = lease.owner if lease is not None else journal._runtime_id
        self._poison_path = Path(tempfile.gettempdir()) / ('project-r2-'+identity+'.poison')
        self._check_poison()
        with self.cursor() as cur:
            cur.execute('SELECT poisoned FROM project_r2_internal.runtime_state WHERE id=true')
            if cur.fetchone()[0]:
                self._poisoned = True
                raise DurabilityFailure('Working database was invalidated by another connection')
        if pending(self):
            super().rollback()
            raise ValueError('Unpublished changes require recovery before attaching')
        if journal.read() != (state,etag):
            super().rollback()
            raise ValueError('Working checkpoint boundary is stale')
        self._sequences = snapshot(self)
        super().rollback()
        self._journal, self._state, self._etag = journal, state, etag

    def _check_poison(self):
        if self._poisoned or (self._poison_path is not None and self._poison_path.exists()):
            self._poisoned = True
            raise DurabilityFailure('Discard working database after failed R2 publication')

    def _poison(self):
        self._poisoned = True
        if self._poison_path is not None:
            try:
                self._poison_path.touch(exist_ok=True)
            except OSError:
                pass  # The database marker is an independent fail-closed path.
        if self._lease is not None:
            self._lease.invalidate()
        try:
            super().rollback()
            with super().cursor(cursor_factory=cursor) as cur:
                cur.execute('UPDATE project_r2_internal.runtime_state SET poisoned=true WHERE id=true')
            super().commit()
        except Exception:
            pass  # A broken local server cannot be reused; filesystem marker persists.

    def _healthy(self):
        self._check_poison()
        if self._journal is None:
            raise RuntimeError('Explicit journal attachment required')
        if self._lease is not None:
            try:
                current = self._lease.require()
                if current['expires_at']-self._lease.clock() < self._lease.ttl/2:
                    self._lease.renew()
            except BaseException:
                self._poison()
                raise DurabilityFailure('Project writer lease was lost; discard working database') from None

    def cursor(self, *args, **kwargs):
        self._check_poison()
        args = list(args)
        factory = args[1] if len(args)>1 else kwargs.pop('cursor_factory',cursor if self._internal else (self.cursor_factory or cursor))
        if not isinstance(factory,type) or not issubclass(factory,cursor):
            raise ValueError('Native cursor class required')
        guarded = type('Durable'+factory.__name__,(GuardedCursor,factory),{})
        if len(args)>1: args[1] = guarded
        else: kwargs['cursor_factory'] = guarded
        return super().cursor(*args, **kwargs)

    def commit(self):
        self._healthy()
        locked = False
        phase,changes='commit_lock',None
        try:
            with self._io(), self.cursor() as cur:
                # Session lock spans the native COMMIT and R2 acknowledgement.
                # Other connections in this runner cannot publish out of order.
                cur.execute('SELECT pg_advisory_lock(741206,173)')
                locked = True
                cur.execute('SELECT poisoned FROM project_r2_internal.runtime_state WHERE id=true')
                if cur.fetchone()[0]:
                    raise DurabilityFailure('Working database was invalidated')
            self._healthy()
            phase='head_read'
            current, etag = self._journal.read()
            if (current,etag) != (self._state,self._etag):
                if (self._lease is None or current.get('writer') != self._lease.owner
                        or current['checkpoint'] != self._state['checkpoint']
                        or current['sequence'] < self._state['sequence']):
                    raise DurabilityFailure('Another writer changed the working boundary')
                if current['sequence']:
                    self._sequences = self._journal.transaction(current,hydrate=False)['payload']['sequences']
                self._state,self._etag = current,etag
            with self._io():
                phase='capture'
                changes, sequences = pending(self), snapshot(self)
            if not changes and sequences == self._sequences:
                super().commit()
                return
            if changes:
                with self._io(), self.cursor() as cur:
                    cur.execute('DELETE FROM project_r2_internal.changes WHERE id<=%s',
                                (changes[-1]['id'],))
            # A crash here loses only the disposable working database. The
            # caller receives success only after immutable R2 publication.
            phase='native_commit'
            super().commit()
            phase='journal_publish'
            self._state, self._etag = self._journal.append(
                self._state,self._etag,str(uuid4()),dict(changes=changes,sequences=sequences))
            phase='publication_confirm'
            if self._lease is not None:
                self._lease.require()
            self._check_poison()
            with self._io(), self.cursor() as cur:
                cur.execute('SELECT poisoned FROM project_r2_internal.runtime_state WHERE id=true')
                if cur.fetchone()[0]:
                    raise DurabilityFailure('Another connection invalidated the runner')
            self._sequences = sequences
        except BaseException as error:
            details=failure_details(error,phase,changes)
            try:
                path=Path('results/project_r2_commit_failure.json')
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(details,indent=2)+'\n')
                print('R2 commit failure: '+json.dumps(details,sort_keys=True),flush=True)
            except Exception:
                pass  # Evidence errors must never change commit acknowledgement.
            self._poison()
            failure=DurabilityFailure('Commit not durably confirmed; discard working database')
            failure.details=details
            raise failure from None
        finally:
            if locked:
                try:
                    with super().cursor(cursor_factory=cursor) as cur:
                        cur.execute('SELECT pg_advisory_unlock(741206,173)')
                        if not cur.fetchone()[0]:
                            raise RuntimeError('Writer commit lock was lost')
                    super().commit()
                except Exception:
                    self._poison()
                    raise DurabilityFailure('Commit lock cleanup failed; discard working database') from None

    def rollback(self):
        self._check_poison()
        return super().rollback()

    def __enter__(self):
        self._healthy()
        if self._entered:
            raise ProgrammingError('the connection cannot be re-entered recursively')
        self._entered = True
        return self

    def __exit__(self, kind, value, traceback):
        try:
            if kind is None:
                self.commit()
            else:
                self.rollback()
        finally:
            self._entered = False
        return False

    @property
    def autocommit(self):
        return connection.autocommit.__get__(self)

    @autocommit.setter
    def autocommit(self, value):
        if value:
            raise ValueError('Autocommit bypasses durable acknowledgement')
        connection.autocommit.__set__(self, value)

    def set_session(self, *args, **kwargs):
        if kwargs.get('autocommit') or (len(args)>3 and args[3]):
            raise ValueError('Autocommit bypasses durable acknowledgement')
        return super().set_session(*args, **kwargs)

    def set_isolation_level(self, level):
        if level == 0:
            raise ValueError('Autocommit bypasses durable acknowledgement')
        return super().set_isolation_level(level)

    def tpc_begin(self, *args, **kwargs):
        raise ValueError('Two-phase transactions are unsupported')

    tpc_prepare = tpc_begin
    tpc_commit = tpc_begin
    tpc_rollback = tpc_begin
