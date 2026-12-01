from uuid import uuid4
import pytest
from botocore.exceptions import ClientError
from common.backtest_storage import R2Store
from common.project_journal import Journal
from common.project_lease import Lease,LeaseLost
from test_project_journal import MemoryS3


def environment():
    objects = R2Store(MemoryS3(),'private-test','project/v1/transactions')
    now = [1000]
    return objects,now


def test_only_one_writer_and_expired_owner_cannot_resume():
    objects,now = environment()
    first = Lease(objects,ttl=60,clock=lambda:now[0]).acquire()
    second = Lease(objects,ttl=60,clock=lambda:now[0])
    with pytest.raises(LeaseLost): second.acquire()
    now[0]+=61
    second.acquire()
    for action in (first.require,first.renew,first.release):
        with pytest.raises(LeaseLost): action()
    second.require()


def test_renew_release_and_lost_acknowledgement(monkeypatch):
    objects,now = environment()
    original = objects.client.put_object
    def lost(**kwargs):
        original(**kwargs)
        raise OSError('response lost')
    monkeypatch.setattr(objects.client,'put_object',lost)
    first = Lease(objects,ttl=60,clock=lambda:now[0]).acquire()
    now[0]+=30
    first.renew()
    now[0]+=40
    first.require()
    first.release()
    with pytest.raises(LeaseLost):first.require()
    Lease(objects,ttl=60,clock=lambda:now[0]).acquire()


def test_head_fencing_stops_stale_runner_and_preserves_history():
    objects,now = environment()
    journal = Journal(objects)
    initial = journal.initialize('a'*64)
    first = Lease(objects,ttl=60,clock=lambda:now[0]).acquire()
    fenced = journal.fence(*initial,first.owner)
    now[0]+=61
    second = Lease(objects,ttl=60,clock=lambda:now[0]).acquire()
    newer = journal.fence(*fenced,second.owner)
    with pytest.raises(ClientError):
        journal.append(*fenced,str(uuid4()),{'changes':[1]})
    assert journal.read() == newer
    saved = journal.append(*newer,str(uuid4()),{'changes':[2]})
    assert saved[0]['writer'] == second.owner
    assert journal.transaction(saved[0])['payload'] == {'changes':[2]}


def test_live_probe_namespaces_cannot_touch_production_head_or_lease():
    objects,now = environment()
    first_objects = R2Store(objects.client,objects.bucket,'project/v1/probes/1/transactions')
    second_objects = R2Store(objects.client,objects.bucket,'project/v1/probes/2/transactions')
    production = Journal(objects).initialize('a'*64)
    first = Journal(first_objects,'project/v1/probes/1').initialize('b'*64)
    second = Journal(second_objects,'project/v1/probes/2').initialize('c'*64)
    Lease(first_objects,clock=lambda:now[0]).acquire()
    Lease(second_objects,clock=lambda:now[0]).acquire()
    assert Journal(objects).read() == production
    assert first != second


def test_heartbeat_renews_during_computation_and_stops(monkeypatch):
    from threading import Event
    from common.project_lease import Heartbeat
    objects,now = environment()
    lease = Lease(objects,ttl=60,clock=lambda:now[0]).acquire()
    observed = Event()
    original = lease.renew
    def renewed():
        original()
        observed.set()
    monkeypatch.setattr(lease,'renew',renewed)
    with Heartbeat(lease,interval=.01) as heartbeat:
        now[0]+=30
        assert observed.wait(timeout=2)
        now[0]+=40  # Original lease would be expired.
        heartbeat.check()
    assert not heartbeat.thread.is_alive()


def test_heartbeat_failure_invalidates_local_writer(monkeypatch):
    from common.project_lease import Heartbeat
    objects,now = environment()
    lease = Lease(objects,ttl=60,clock=lambda:now[0]).acquire()
    def failed():
        raise OSError('R2 unavailable')
    monkeypatch.setattr(lease,'renew',failed)
    heartbeat = Heartbeat(lease,interval=.01)
    with pytest.raises(LeaseLost):
        with heartbeat:
            assert heartbeat.failed.wait(timeout=2)
            heartbeat.check()
    with pytest.raises(LeaseLost):lease.require()


def test_heartbeat_does_not_replace_primary_failure_after_writer_invalidation():
    from common.project_lease import Heartbeat
    objects,now=environment()
    lease=Lease(objects,ttl=60,clock=lambda:now[0]).acquire()
    with pytest.raises(ValueError,match='primary failure'):
        with Heartbeat(lease):
            lease.invalidate()
            raise ValueError('primary failure')
    with pytest.raises(LeaseLost):lease.require()
