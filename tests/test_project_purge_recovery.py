from datetime import datetime, timezone
import pytest
from common.project_cleanup import apply, digest
from common.project_lease import LeaseLost
from common.project_maintenance import read_fence, FENCE
from common.backtest_storage import canonical
from maintenance.project_r2_purge_recovery import recover, verify_stopped
from test_project_cleanup import environment


def blocked():
    objects, plan = environment()
    objects.client.failure = 'after'
    with pytest.raises(OSError):
        apply(objects, lambda:plan, digest(plan), max_objects=1, max_bytes=6)
    return objects


def test_recovery_proves_retained_objects_before_release():
    objects = blocked()
    calls = []
    result = recover(objects, lambda:calls.append('stopped') or {'run_id':1},
                     lambda:calls.append('proof') or {'retention':{'status':'planned','retained_objects':9}})
    assert calls == ['stopped','proof','stopped']
    assert result['status'] == 'recovered' and result['objects_deleted'] == 0
    assert read_fence(objects)[0]['active'] is False


def test_failed_proof_keeps_barrier():
    objects = blocked()
    with pytest.raises(ValueError, match='verification'):
        recover(objects, lambda:{}, lambda:{'retention':{'status':'blocked'}})
    assert read_fence(objects)[0]['active'] is True


def test_changed_fence_is_not_released():
    objects = blocked()
    def proof():
        objects.client.put_object(Bucket=objects.bucket, Key=FENCE,
            Body=canonical({'version':1,'owner':'other','active':True}))
        return {'retention':{'status':'planned'}}
    with pytest.raises(LeaseLost, match='changed'):
        recover(objects, lambda:{}, proof)
    assert read_fence(objects)[0]['active'] is True


def test_live_lease_prevents_recovery():
    from common.project_lease import Lease
    objects = blocked()
    lease = Lease(objects, purpose='maintenance').acquire()
    try:
        with pytest.raises(LeaseLost):
            recover(objects, lambda:{}, lambda:pytest.fail('must not prove'))
    finally:
        lease.release()


@pytest.mark.parametrize('bad', ['running','recent','other','queued'])
def test_rejects_unconfirmed_collector_shutdown(bad):
    def fetch(path):
        if '/jobs?' in path:
            return {'jobs':[{'status':'completed','completed_at':'2026-12-31T12:00:00Z' if bad=='recent' else '2026-12-31T11:00:00Z'}]}
        if '/runs?' in path:
            return {'total_count':1 if bad=='queued' else 0}
        return {'path':'.github/workflows/other.yml' if bad=='other' else '.github/workflows/project_r2_cleanup.yml',
                'head_branch':'main','status':'in_progress' if bad=='running' else 'completed','conclusion':'cancelled'}
    with pytest.raises(ValueError):
        verify_stopped(1, fetch, datetime(2026,12,31,12,1,tzinfo=timezone.utc))
