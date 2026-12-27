"""Verify a new checkpoint before replacing the R2 transaction-chain root."""
from datetime import datetime,timezone
from types import SimpleNamespace
from common.project_maintenance import coordinated_write
import json

import psycopg2
from psycopg2.extensions import make_dsn
from botocore.exceptions import ClientError

from common.backtest_storage import MARKER,canonical
from common import project_checkpoint
from common.project_changes import pending
from common.project_sequences import _guard


def _registry_read(journal):
    key = journal.key.rsplit('/',1)[0]+'/retention.json'
    try:
        response = journal.objects.client.get_object(Bucket=journal.objects.bucket,Key=key)
    except ClientError as error:
        if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode') == 404:
            return key,dict(version=1,complete=False,retained_checkpoints=[],pinned_heads=[]),None
        raise
    body = response['Body']
    try:raw = body.read(2*1024*1024+1)
    finally:body.close()
    if len(raw)>2*1024*1024:raise ValueError('Retention registry exceeds limit')
    value = json.loads(raw)
    if value.get('version') != 1 or not isinstance(value.get('retained_checkpoints'),list) or not isinstance(value.get('pinned_heads'),list):
        raise ValueError('Invalid retention registry')
    return key,value,response['ETag']


@coordinated_write
def _registry_write(journal,key,value,etag):
    raw = canonical(value)
    if len(raw)>2*1024*1024:raise ValueError('Retention registry exceeds limit')
    condition = {'IfMatch':etag} if etag is not None else {'IfNoneMatch':'*'}
    try:
        journal.objects.client.put_object(Bucket=journal.objects.bucket,Key=key,
            Body=raw,ContentType='application/json',**condition)
    except Exception:
        _,actual,_ = _registry_read(journal)
        if canonical(actual) != raw:raise
        return
    _,actual,_ = _registry_read(journal)
    if canonical(actual) != raw:raise ValueError('Retention registry readback differs')


@coordinated_write
def compact(local_dsn,journal,lease,previous_reference,checkpoint_objects):
    """Caller must close application connections and retain its writer lease.

    No old objects are removed. The registry remains incomplete until model
    provenance pins have been integrated; cleanup therefore stays blocked.
    """
    _guard(SimpleNamespace(dsn=local_dsn))
    lease.require()
    expected = journal.read()
    if (expected[0].get('writer') != lease.owner
            or previous_reference[MARKER]['sha256'] != expected[0]['checkpoint']):
        raise ValueError('Compaction requires the current fenced writer/checkpoint')
    source = psycopg2.connect(local_dsn)
    try:
        with source.cursor() as cur:
            cur.execute('SELECT poisoned FROM project_r2_internal.runtime_state WHERE id=true')
            if cur.fetchone()[0]:raise ValueError('Failed runner cannot compact')
        if pending(source):raise ValueError('Unpublished changes cannot be compacted')
    finally:
        source.close()
    admin = psycopg2.connect(make_dsn(local_dsn,dbname='postgres'))
    admin.autocommit = True
    created = False
    try:
        with admin.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname='project_r2_compact_verify'")
            if cur.fetchone():raise ValueError('Compaction requires a fresh verification database')
            cur.execute('CREATE DATABASE project_r2_compact_verify')
            created = True
        # Export uses a read-only snapshot. Internal schemas are included so the
        # capture triggers can restore, but internal working rows are excluded.
        # Pass the store explicitly below; do not replace global connector state.
        report = project_checkpoint.export_and_verify(
            local_dsn,make_dsn(local_dsn,dbname='project_r2_compact_verify'),
            include_internal=True,source_backend='r2',objects=checkpoint_objects,purpose='r2_compaction')
        reference = report['manifest']
        lease.require()
        if journal.read() != expected:raise ValueError('Project head moved during compaction')
        candidate = dict(version=1,checkpoint=reference[MARKER]['sha256'],sequence=0,
                         transaction=None,writer=lease.owner,checkpoint_reference=reference)
        key,registry,etag = _registry_read(journal)
        roots = {ref[MARKER]['sha256']:ref for ref in registry['retained_checkpoints']}
        roots[previous_reference[MARKER]['sha256']] = previous_reference
        roots[reference[MARKER]['sha256']] = reference
        pins = registry['pinned_heads']
        if expected[0] not in pins:pins = [*pins,expected[0]]
        registry = {**registry,'complete':False,'retained_checkpoints':list(roots.values()),
                    'pinned_heads':pins,'verified_head':candidate,
                    'verified_at':datetime.now(timezone.utc).isoformat()}
        # Registry first: any failed head CAS leaves cleanup blocked by a head
        # mismatch, while both verified recovery points remain reachable.
        _registry_write(journal,key,registry,etag)
        published = journal._publish(candidate,expected[1])
        lease.require()
        return dict(status='compacted_verified',head=published[0],checkpoint_reference=reference,
                    retained_checkpoints=len(roots),objects_deleted=0)
    finally:
        if created:
            with admin.cursor() as cur:
                cur.execute('DROP DATABASE project_r2_compact_verify WITH (FORCE)')
        admin.close()
