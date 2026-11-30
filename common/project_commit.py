"""Native commit acknowledgement prototype for isolated PostgreSQL tests only.

Not enabled by project_db: writer leases, schema guards, startup recovery and
full workflow integration must be completed before production use.
"""
from uuid import uuid4
from contextlib import contextmanager

from psycopg2.extensions import connection, cursor, parse_dsn

from common.project_sql_guard import validate

from common.project_changes import pending
from common.project_sequences import snapshot


class DurabilityFailure(BaseException):
    """Fatal storage failure; ordinary bot Exception handlers must not suppress it."""


class GuardedCursor:
    def _check(self, statement=None):
        if self.connection._poisoned:
            raise DurabilityFailure('Cursor belongs to an unconfirmed working database')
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
        if pending(self):
            super().rollback()
            raise ValueError('Unpublished changes require recovery before attaching')
        if journal.read() != (state,etag):
            super().rollback()
            raise ValueError('Working checkpoint boundary is stale')
        self._sequences = snapshot(self)
        super().rollback()
        self._journal, self._state, self._etag = journal, state, etag

    def _healthy(self):
        if self._poisoned:
            raise DurabilityFailure('Discard working database after failed R2 publication')
        if self._journal is None:
            raise RuntimeError('Explicit journal attachment required')
        if self._lease is not None:
            try:
                current = self._lease.require()
                if current['expires_at']-self._lease.clock() < self._lease.ttl/2:
                    self._lease.renew()
            except BaseException:
                self._poisoned = True
                raise DurabilityFailure('Project writer lease was lost; discard working database') from None

    def cursor(self, *args, **kwargs):
        if self._poisoned:
            raise DurabilityFailure('Discard working database after failed R2 publication')
        args = list(args)
        factory = args[1] if len(args)>1 else kwargs.pop('cursor_factory',cursor)
        if not isinstance(factory,type) or not issubclass(factory,cursor):
            raise ValueError('Native cursor class required')
        guarded = type('Durable'+factory.__name__,(GuardedCursor,factory),{})
        if len(args)>1: args[1] = guarded
        else: kwargs['cursor_factory'] = guarded
        return super().cursor(*args, **kwargs)

    def commit(self):
        self._healthy()
        try:
            with self._io():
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
            super().commit()
            self._state, self._etag = self._journal.append(
                self._state,self._etag,str(uuid4()),dict(changes=changes,sequences=sequences))
            if self._lease is not None:
                self._lease.require()
            self._sequences = sequences
        except BaseException:
            self._poisoned = True
            raise DurabilityFailure('Commit not durably confirmed; discard working database') from None

    def rollback(self):
        if self._poisoned:
            raise DurabilityFailure('Rollback cannot repair an unconfirmed R2 publication')
        return super().rollback()

    def __exit__(self, kind, value, traceback):
        if kind is None:
            self.commit()
        else:
            self.rollback()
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
