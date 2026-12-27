"""Reconstruct missing checkpoint reference evidence by verifying a local restore."""
from copy import deepcopy
import json
from pathlib import Path
import re
import tempfile

import psycopg2
from psycopg2.extensions import make_dsn

from common.backtest_storage import R2Store
from common import project_checkpoint as checkpoint
from common.project_compaction import _registry_read, _registry_write
from common.project_journal import Journal
from common.project_maintenance import coordinated
from common.project_provenance import ReferenceInventory
from common.project_storage_usage import inventory

MANIFEST = re.compile(r'project/v1/manifests/([0-9a-f]{2})/([0-9a-f]{64})\.json\.gz')
KIND = 'restored_checkpoint_reference_inventory_v1'


def manifest_digest(key):
    match = MANIFEST.fullmatch(key)
    if not match or match[1] != match[2][:2]:
        raise ValueError('Invalid checkpoint audit target')
    return match[2]


def bound_fields(key, manifest):
    return dict(version=1, kind=KIND, manifest_key=key, manifest_sha256=manifest_digest(key),
                dump=manifest['dump'], tables=manifest['tables'], schema=manifest['schema'],
                sequence_states=manifest.get('sequence_states'),
                database_locale=manifest.get('database_locale'))


def reference_inventory(objects, key, manifest, evidence_refs):
    from common.project_references import valid_audit
    native = manifest.get('reference_inventory')
    if valid_audit(native, manifest.get('tables', {})):
        return native
    if not isinstance(evidence_refs, dict):
        raise ValueError('Invalid checkpoint audit registry')
    if not MANIFEST.fullmatch(key):
        return None
    reference = evidence_refs.get(manifest_digest(key))
    if reference is None:
        return None
    evidence = R2Store(objects.client, objects.bucket, 'project/v1/provenance').read(reference)
    expected = bound_fields(key, manifest)
    if any(evidence.get(name) != value for name, value in expected.items()):
        raise ValueError('Checkpoint provenance evidence differs from immutable manifest')
    result = evidence.get('reference_inventory')
    if not valid_audit(result, manifest['tables']):
        raise ValueError('Invalid restored checkpoint reference inventory')
    return result


def capture(objects, manifest, local_dsn):
    """Never overwrite an existing database; discard only the one created here."""
    checkpoint.validate_local(local_dsn)
    target_dsn = make_dsn(local_dsn, dbname='project_r2_compact_verify')
    checkpoint.validate_local(target_dsn)
    admin = psycopg2.connect(make_dsn(local_dsn, dbname='postgres'), connect_timeout=30)
    admin.autocommit = True
    created = False
    try:
        with admin.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname='project_r2_compact_verify'")
            if cur.fetchone():
                raise ValueError('Checkpoint audit requires a fresh verification database')
            cur.execute('CREATE DATABASE project_r2_compact_verify')
            created = True
        with tempfile.TemporaryDirectory(prefix='project-checkpoint-audit-') as folder:
            path = Path(folder)/'checkpoint.dump'
            checkpoint.download(objects, manifest['dump'], path)
            checkpoint.verify_restore(path, target_dsn, manifest['tables'], manifest['schema'],
                sequences=manifest.get('sequence_states'))
            references = ReferenceInventory()
            with checkpoint.snapshot_connection(target_dsn) as conn:
                if manifest.get('database_locale'):
                    from common.project_locale import database_locale, require_compatible
                    require_compatible(manifest['database_locale'], database_locale(conn))
                if checkpoint.table_names(conn) != sorted(manifest['tables']):
                    raise ValueError('Audited checkpoint table inventory differs')
                for table, expected in manifest['tables'].items():
                    if checkpoint.fingerprint(conn, table, references=references) != expected:
                        raise ValueError('Audited checkpoint rows differ')
            return references.report()
    finally:
        if created:
            with admin.cursor() as cur:
                cur.execute('DROP DATABASE project_r2_compact_verify WITH (FORCE)')
        admin.close()


def repair(objects, keys, local_dsn):
    checkpoint.validate_local(local_dsn)
    if not isinstance(keys, list) or not 1 <= len(keys) <= 16 or len(keys) != len(set(keys)):
        raise ValueError('Explicit bounded checkpoint audit targets required')
    for key in keys:
        manifest_digest(key)
    journal = Journal(R2Store(objects.client, objects.bucket, 'project/v1/transactions'))
    evidence_store = R2Store(objects.client, objects.bucket, 'project/v1/provenance')
    with coordinated(objects):
        boundary = journal.read()
        registry_key, original, etag = _registry_read(journal)
        candidate = deepcopy(original)
        evidence_refs = candidate.setdefault('checkpoint_audits', {})
        if not isinstance(evidence_refs, dict):
            raise ValueError('Invalid checkpoint audit registry')
        listed = {entry['Key']: entry for entry in inventory(objects)}
        from common.project_references import ReferenceGraph, valid_audit
        reader = ReferenceGraph(objects, listed)
        created = []
        for key in keys:
            if key not in listed:
                raise ValueError('Checkpoint audit target is absent')
            manifest = json.loads(reader._load(key))
            if manifest.get('version') != 1 or manifest.get('phase') not in ('unverified', 'shadow_verified'):
                raise ValueError('Unknown checkpoint audit target format')
            if reference_inventory(objects, key, manifest, evidence_refs) is not None:
                continue
            print('Restoring legacy checkpoint for reference audit: '+key, flush=True)
            audit = capture(objects, manifest, local_dsn)
            if not valid_audit(audit, manifest['tables']):
                raise ValueError('Restored reference audit does not match checkpoint row count')
            evidence = {**bound_fields(key, manifest), 'reference_inventory': audit}
            evidence_refs[manifest_digest(key)] = evidence_store.write(evidence)
            reference_inventory(objects, key, manifest, evidence_refs)
            created.append(key)
        if journal.read() != boundary or _registry_read(journal)[2] != etag:
            raise ValueError('Project changed during legacy checkpoint audit')
        if created:
            _registry_write(journal, registry_key, candidate, etag)
        return dict(status='legacy_reference_audits_verified', audited_checkpoints=created,
                    registry_changed=bool(created), objects_deleted=0)
