"""Recover a verified checkpoint's committed journal on a disposable database."""
import json
from uuid import UUID

from common.project_replay import replay
from common.project_sequences import restore
from common.project_changes import pending
from common.project_journal import Journal

MAX_TRANSACTIONS = 100000


class RecoveryFailure(BaseException):
    """The disposable database must be discarded; never continue writing."""


def recover(conn, journal, checkpoint):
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
        # Keep only immutable references in memory; payloads are streamed again
        # in forward order, without materializing all project rows in Python.
        references, node = [], state
        identities = set()
        stage='history'
        while node['sequence'] > applied['sequence']:
            sequence=node['sequence']
            record = journal.transaction(node)
            identity = record['id']
            if str(UUID(identity)) != identity or identity in identities:
                raise ValueError('Invalid or duplicate transaction identity')
            identities.add(identity)
            if set(record['payload']) != {'changes','sequences'}:
                raise ValueError('Unsupported recovery payload')
            references.append(node)
            node = dict(version=1,checkpoint=checkpoint,sequence=node['sequence']-1,
                        transaction=record['previous'])
            Journal.validate(node)
        if {k:node[k] for k in ('version','checkpoint','sequence','transaction')} != applied:
            raise ValueError('Journal history diverges from working recovery boundary')
        stage='replay'
        for node in reversed(references):
            sequence=node['sequence']
            record = journal.transaction(node)
            replay(conn,record['payload']['changes'])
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
            if sequence%25==0 or sequence==state['sequence']:
                print(f'Recovered project journal transaction {sequence}/{state["sequence"]}',flush=True)
            stage='replay'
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
    return state, etag
