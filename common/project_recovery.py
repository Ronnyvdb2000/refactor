"""Recover a verified checkpoint's committed journal on a disposable database."""
import json
import hashlib
import tempfile
import time
from pathlib import Path
from common.backtest_storage import canonical
from uuid import UUID

from common.project_replay import replay
from common.project_sequences import restore
from common.project_changes import pending
from common.project_journal import Journal

MAX_TRANSACTIONS = 100000


class RecoveryFailure(BaseException):
    """The disposable database must be discarded; never continue writing."""


class TransactionCache:
    """Bounded, per-recovery spool of already verified immutable records."""
    def __init__(self, stream, limit):
        if type(limit) is not int or not 0 <= limit <= 256 * 1024**2:
            raise ValueError('Recovery record cache must be 0..256 MiB')
        self.stream, self.limit = stream, limit
        self.entries, self.size, self.hits = {}, 0, 0

    def remember(self, state, record):
        if self.size >= self.limit:
            return
        raw = canonical(record)
        if self.size + len(raw) > self.limit:
            return
        offset = self.size
        self.stream.seek(offset)
        self.stream.write(raw)
        self.entries[state['sequence']] = (canonical(state), offset, len(raw), hashlib.sha256(raw).digest())
        self.size += len(raw)

    def read(self, state):
        entry = self.entries.get(state['sequence'])
        if entry is None:
            return None
        expected, offset, length, digest = entry
        if canonical(state) != expected:
            raise ValueError('Cached recovery boundary differs')
        self.stream.seek(offset)
        raw = self.stream.read(length)
        if len(raw) != length or hashlib.sha256(raw).digest() != digest:
            raise ValueError('Cached recovery record integrity check failed')
        self.hits += 1
        return json.loads(raw)


def recover(conn, journal, checkpoint, *, cache_bytes=64 * 1024**2, metrics=None):
    # The cache never outlives this recovery. Every entry first passes the R2
    # object/hash and journal/payload checks, and is checked again on local read.
    with tempfile.TemporaryFile() as stream:
        cache = TransactionCache(stream, cache_bytes)
        started = time.monotonic()
        report = metrics if metrics is not None else {}
        report.clear()
        report.update(status='running', checkpoint=checkpoint, changes=0, cache_limit_bytes=cache_bytes)
        try:
            return _recover(conn, journal, checkpoint, cache=cache, report=report)
        except BaseException as error:
            report.update(status='failed', error_type=type(error).__name__)
            raise
        finally:
            report.update(seconds=round(time.monotonic()-started,3),
                          cache_bytes=cache.size, transaction_downloads_avoided=cache.hits)
            # Diagnostic output must never mask a recovery/durability failure.
            try:
                path=Path('results/project_r2_recovery.json')
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(report,indent=2)+'\n')
                print('Project R2 recovery: '+json.dumps(report,sort_keys=True),flush=True)
            except Exception:
                pass


def _recover(conn, journal, checkpoint, *, cache, report):
    """Restore a frozen head; checkpoint data/schema must already be verified.

    Each recorded transaction is restored atomically with its boundary.
    The caller must not expose the database until the full chain succeeds.
    Sequence updates cannot roll back. Any failure invalidates this disposable
    database. This routine never switches the production connection factory.
    """
    state, etag = journal.read()
    Journal.validate(state)
    if state['checkpoint'] != checkpoint:
        raise ValueError('Journal belongs to another checkpoint')
    # Capture's endpoint guard is also used before any recovery SQL.
    from common.project_sequences import _guard
    _guard(conn)
    if conn.autocommit:
        raise ValueError('Recovery requires a transactional connection')
    if pending(conn):
        raise ValueError('Unpublished working changes must not be overwritten')
    stage,sequence='boundary',state['sequence']
    try:
        with conn.cursor() as cur:
            cur.execute('CREATE TABLE IF NOT EXISTS project_r2_internal.recovery_boundary '
                        '(id boolean PRIMARY KEY CHECK(id),state jsonb NOT NULL)')
            cur.execute('SELECT state FROM project_r2_internal.recovery_boundary WHERE id=true')
            row = cur.fetchone()
        applied = {k:row[0][k] for k in ('version','checkpoint','sequence','transaction')} if row else dict(version=1,checkpoint=checkpoint,sequence=0,transaction=None)
        Journal.validate(applied)
        if applied['checkpoint'] != checkpoint or applied['sequence'] > state['sequence']:
            raise ValueError('Working recovery boundary does not match checkpoint')
        if state['sequence'] - applied['sequence'] > MAX_TRANSACTIONS:
            raise ValueError('Journal requires checkpoint compaction before recovery')
        # Keep immutable references in memory and a bounded spool of verified
        # records on disk. Large row objects still stream during forward replay.
        references, node = [], state
        identities = set()
        stage='history'
        history_started=time.monotonic()
        while node['sequence'] > applied['sequence']:
            sequence=node['sequence']
            record = journal.transaction(node,hydrate=False)
            identity = record['id']
            if str(UUID(identity)) != identity or identity in identities:
                raise ValueError('Invalid or duplicate transaction identity')
            identities.add(identity)
            journal.rows.validate_payload(record['payload'])
            cache.remember(node,record)
            references.append(node)
            node = dict(version=1,checkpoint=checkpoint,sequence=node['sequence']-1,
                        transaction=record['previous'])
            Journal.validate(node)
        if {k:node[k] for k in ('version','checkpoint','sequence','transaction')} != applied:
            raise ValueError('Journal history diverges from working recovery boundary')
        report['history_seconds']=round(time.monotonic()-history_started,3)
        report['transactions']=len(references)
        replay_started=time.monotonic()
        stage='replay'
        for node in reversed(references):
            sequence=node['sequence']
            record = cache.read(node)
            if record is None:
                record = journal.transaction(node,hydrate=False)
            # Diagnose alleen: tel wijzigingen per tabel/operatie en meet de tijd per transactie.
            # Gedrag van het herstel blijft ongewijzigd.
            transaction_started=time.monotonic()
            tally={}
            def counted(changes,tally=tally):
                for change in changes:
                    key=change['table']+':'+change['operation']
                    tally[key]=tally.get(key,0)+1
                    yield change
            replay(conn,counted(journal.rows.iter_changes(record['payload'])))
            report['changes'] += sum(tally.values())
            stage='sequences'
            restore(conn,record['payload']['sequences'])
            with conn.cursor() as cur:
                cur.execute('INSERT INTO project_r2_internal.recovery_boundary(id,state) VALUES(true,%s::jsonb) '
                            'ON CONFLICT(id) DO UPDATE SET state=excluded.state', (json.dumps(node),))
            # Keep each original transaction and its verified boundary atomic.
            # In particular, FK validation creates temporary catalogue objects;
            # release their locks here instead of exhausting shared lock memory
            # across a long journal. No application is bound until all records
            # have succeeded. On ANY failure the working DB must be discarded.
            conn.commit()
            took=time.monotonic()-transaction_started
            if took>=5:
                top=sorted(tally.items(),key=lambda item:-item[1])[:5]
                print(f'Slow journal replay: transaction {sequence} took {took:.1f}s, '
                      f'{sum(tally.values())} changes, top {top}',flush=True)
            if sequence%25==0 or sequence==state['sequence']:
                print(f'Recovered project journal transaction {sequence}/{state["sequence"]}',flush=True)
            stage='replay'
        report['replay_seconds']=round(time.monotonic()-replay_started,3)
        stage='final_boundary'
        with conn.cursor() as cur:
            cur.execute('INSERT INTO project_r2_internal.recovery_boundary(id,state) VALUES(true,%s::jsonb) '
                        'ON CONFLICT(id) DO UPDATE SET state=excluded.state', (json.dumps(state),))
        conn.commit()
    except BaseException as error:
        conn.rollback()
        reason=str(error) if type(error) is ValueError else getattr(error,'pgcode',None)
        detail='; '+reason if reason else ''
        raise RecoveryFailure(f'Recovery failed at {stage} sequence {sequence}: '
                              f'{type(error).__name__}{detail}; discard disposable database') from None
    report['status']='completed'
    return state, etag
