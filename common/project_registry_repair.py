"""Complete a retention registry only after the existing reachability proof passes."""
from copy import deepcopy
from datetime import datetime, timezone

from common.backtest_storage import MARKER, R2Store
from common.project_compaction import _registry_read, _registry_write
from common.project_journal import Journal
from common.project_maintenance import coordinated
from common.project_retention import plan
from common.project_storage_usage import inventory


def repair(objects, *, now=None, grace_days=7):
    now = now or datetime.now(timezone.utc)
    journal = Journal(R2Store(objects.client, objects.bucket, 'project/v1/transactions'))
    checkpoints = R2Store(objects.client, objects.bucket, 'project/v1/manifests')
    with coordinated(objects):
        boundary = journal.read()
        key, original, etag = _registry_read(journal)
        candidate = deepcopy(original)
        roots = {r[MARKER]['sha256']: r for r in candidate['retained_checkpoints']}
        head = boundary[0]
        if head.get('checkpoint_reference'):
            roots[head['checkpoint']] = head['checkpoint_reference']
        candidate.update(complete=True, verified_head=head,
                         retained_checkpoints=list(roots.values()))
        # Preserve every existing root and pin. The planner verifies checkpoint
        # provenance, all journal row references and independent probe roots.
        proof = plan(journal, checkpoints, candidate, inventory(objects), now, grace_days=grace_days)
        if proof['status'] != 'planned':
            return dict(status='repair_blocked', proof=proof, registry_changed=False, objects_deleted=0)
        if journal.read() != boundary or _registry_read(journal)[2] != etag:
            raise ValueError('Project changed during registry repair')
        candidate['verified_at'] = now.isoformat()
        _registry_write(journal, key, candidate, etag)
        return dict(status='registry_verified', proof=proof, registry_changed=True, objects_deleted=0)
