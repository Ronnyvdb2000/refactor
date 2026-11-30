"""Native commit acknowledgement prototype for isolated PostgreSQL tests only.

Not enabled by project_db: writer leases, schema guards, startup recovery and
full workflow integration must be completed before production use.
"""
from uuid import uuid4

from psycopg2.extensions import connection, parse_dsn

from common.project_changes import pending
from common.project_sequences import snapshot


class DurabilityFailure(BaseException):
    """Fatal storage failure; ordinary bot Exception handlers must not suppress it."""


class RecoveryTestConnection(connection):
    def __init__(self, dsn, *args, **kwargs):
        params = parse_dsn(dsn)
        if (params.get('host') not in ('localhost','127.0.0.1','::1')
                or params.get('dbname') != 'project_r2_verify'
                or params.get('hostaddr') not in (None,'127.0.0.1','::1')):
            raise ValueError('Commit prototype requires isolated localhost/project_r2_verify')
        super().__init__(dsn, *args, **kwargs)
        self._journal = None
        self._poisoned = False

    def attach(self, journal, state, etag):
        if self._journal is not None:
            raise ValueError('Journal is already attached')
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

    def cursor(self, *args, **kwargs):
        if self._poisoned:
            raise DurabilityFailure('Discard working database after failed R2 publication')
        return super().cursor(*args, **kwargs)

    def commit(self):
        self._healthy()
        try:
            changes, sequences = pending(self), snapshot(self)
            if not changes and sequences == self._sequences:
                super().commit()
                return
            if changes:
                with self.cursor() as cur:
                    cur.execute('DELETE FROM project_r2_internal.changes WHERE id<=%s',
                                (changes[-1]['id'],))
            # A crash here loses only the disposable working database. The
            # caller receives success only after immutable R2 publication.
            super().commit()
            self._state, self._etag = self._journal.append(
                self._state,self._etag,str(uuid4()),dict(changes=changes,sequences=sequences))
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
