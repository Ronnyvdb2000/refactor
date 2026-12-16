"""Restore an immutable project head locally without acquiring/publishing a writer.

This is preparation only. Never bind this database to the application runtime or
publish its dump: publication must restore/recheck the current production head.
"""
from copy import deepcopy
from contextlib import closing
from pathlib import Path
import tempfile

import psycopg2

from common.backtest_storage import MARKER
from common.project_checkpoint import validate_local, download, verify_restore
from common.project_changes import install
from common.project_locale import database_locale, require_compatible
from common.project_recovery import recover


class FrozenJournal:
    def __init__(self, journal, boundary):
        self._journal = journal
        self._boundary = deepcopy(boundary)
        self.rows = journal.rows

    def read(self):
        return deepcopy(self._boundary)

    def transaction(self, *args, **kwargs):
        return self._journal.transaction(*args, **kwargs)


def restore_snapshot(local_dsn, journal, reference, checkpoints, boundary):
    validate_local(local_dsn)
    frozen = FrozenJournal(journal, boundary)
    head, _ = frozen.read()
    if reference[MARKER]['sha256'] != head['checkpoint']:
        raise ValueError('Snapshot checkpoint differs from captured head')
    manifest = checkpoints.read(reference)
    if manifest.get('version') != 1 or manifest.get('phase') != 'shadow_verified':
        raise ValueError('Snapshot requires a verified checkpoint')
    with closing(psycopg2.connect(local_dsn)) as conn:
        if 'database_locale' in manifest:
            require_compatible(manifest['database_locale'], database_locale(conn))
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)/'project.dump'
        download(checkpoints, manifest['dump'], path)
        verify_restore(path, local_dsn, manifest['tables'], manifest['schema'],
                       sequences=manifest.get('sequence_states'),
                       reference_inventory=manifest.get('reference_inventory'))
    conn = psycopg2.connect(local_dsn)
    try:
        install(conn)
        conn.commit()
        recover(conn, frozen, head['checkpoint'])
    finally:
        conn.close()
    return head
