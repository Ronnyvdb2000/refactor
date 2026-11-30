from threading import Thread
from uuid import uuid4

import pytest
from common.backtest_storage import R2Store
from common.project_cleanup import apply,digest
from common.project_journal import Journal
from common.project_lease import LeaseLost
from common.project_maintenance import coordinated,read_fence
from test_project_journal import MemoryS3

KEY = 'project/v1/values/ff/'+'f'*64+'.json.gz'


class Deletes(MemoryS3):
    def __init__(self):
        super().__init__()
        self.failure = None
        self.deleted = []

    def delete_object(self, Bucket, Key):
        self.deleted.append(Key)
        if self.failure != 'before':self.values.pop(Key,None)
        if self.failure:raise OSError('uncertain delete')


def environment():
    client = Deletes()
    objects = R2Store(client,'private-test','project/v1/transactions')
    client.put_object(Bucket=objects.bucket,Key=KEY,Body=b'orphan')
    plan = dict(status='planned',dry_run=True,candidates=[KEY],candidate_bytes=6)
    return objects,plan


def test_cleanup_recomputes_plan_deletes_and_releases_barrier():
    objects,plan = environment()
    seen = []
    def rebuild():
        seen.append(True)
        return plan
    result = apply(objects,rebuild,digest(plan),max_objects=1,max_bytes=6)
    assert result['objects_deleted'] == 1 and seen == [True]
    assert objects.client.deleted == [KEY]
    assert read_fence(objects)[0]['active'] is False
    Journal(objects).initialize('a'*64)


@pytest.mark.parametrize('failure',['before','after'])
def test_uncertain_delete_keeps_nonexpiring_barrier_and_blocks_all_writers(failure):
    objects,plan = environment()
    objects.client.failure = failure
    with pytest.raises(OSError,match='uncertain'):
        apply(objects,lambda:plan,digest(plan),max_objects=1,max_bytes=6)
    assert read_fence(objects)[0]['active'] is True
    with pytest.raises(LeaseLost,match='barrier'):Journal(objects).initialize('a'*64)
    with pytest.raises(LeaseLost,match='barrier'):
        apply(objects,lambda:plan,digest(plan),max_objects=1,max_bytes=6)
    assert objects.client.deleted == [KEY]  # No retry, even after an apparent delete.


def test_reviewed_plan_change_or_bounds_never_delete():
    objects,plan = environment()
    with pytest.raises(ValueError,match='changed'):
        apply(objects,lambda:{**plan,'candidate_bytes':7},digest(plan),max_objects=1,max_bytes=9)
    with pytest.raises(ValueError,match='bounds'):
        apply(objects,lambda:plan,digest(plan),max_objects=1,max_bytes=5)
    assert objects.client.deleted == [] and read_fence(objects)[0] is None


def test_live_global_writer_blocks_collector_and_nested_publication_works():
    objects,plan = environment()
    errors = []
    with coordinated(objects):
        Journal(objects).initialize('a'*64)
        def collect():
            try:apply(objects,lambda:plan,digest(plan),max_objects=1,max_bytes=6)
            except BaseException as error:errors.append(error)
        thread = Thread(target=collect)
        thread.start();thread.join(timeout=3)
        assert not thread.is_alive()
        assert len(errors) == 1 and isinstance(errors[0],LeaseLost)
    assert objects.client.deleted == []


def test_active_purge_blocks_even_nested_journal_writes():
    objects,_ = environment()
    with coordinated(objects) as state:
        state.begin_purge()
        with pytest.raises(LeaseLost,match='barrier'):Journal(objects).initialize('a'*64)
        state.finish_purge()
    Journal(objects).initialize('a'*64)


def test_nonmanaged_candidate_and_unconfirmed_delete_are_rejected(monkeypatch):
    objects,plan = environment()
    invalid = {**plan,'candidates':['project/v1/head.json']}
    with pytest.raises(ValueError,match='bounds'):
        apply(objects,lambda:invalid,digest(invalid),max_objects=1,max_bytes=6)
    monkeypatch.setattr(objects.client,'delete_object',lambda **kwargs:None)
    with pytest.raises(RuntimeError,match='remains'):
        apply(objects,lambda:plan,digest(plan),max_objects=1,max_bytes=6)
    assert read_fence(objects)[0]['active'] is True
