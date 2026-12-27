import io
from unittest.mock import Mock
import pytest
from common.project_read_cache import ReadCache

KEY = 'project/v1/values/ab/'+'ab'*32+'.json.gz'


def backend(data=b'abc'):
    client = Mock()
    client.get_object.side_effect = lambda **kw: dict(Body=io.BytesIO(data), ContentLength=len(data), ETag='tag')
    return client


def test_immutable_reuse_returns_independent_streams_but_mutable_heads_are_fresh(tmp_path):
    client = backend(); cache = ReadCache(client, tmp_path)
    for _ in range(3):
        response = cache.get_object(Bucket='bucket', Key=KEY)
        assert response['Body'].read() == b'abc'
        response['Body'].close()
    assert client.get_object.call_count == 1 and cache.hits == 2
    for _ in range(2):
        cache.get_object(Bucket='bucket', Key='project/v1/head.json')['Body'].close()
    assert client.get_object.call_count == 3


def test_delete_invalidates_before_required_absence_check(tmp_path):
    client = backend(); cache = ReadCache(client, tmp_path)
    cache.get_object(Bucket='bucket', Key=KEY)['Body'].close()
    cache.delete_object(Bucket='bucket', Key=KEY)
    client.get_object.side_effect = RuntimeError('remote object absent')
    with pytest.raises(RuntimeError, match='absent'):
        cache.get_object(Bucket='bucket', Key=KEY)
    client.delete_object.assert_called_once()


def test_quota_and_conditional_requests_bypass_cache(tmp_path):
    client = backend(); cache = ReadCache(client, tmp_path, max_bytes=1)
    for _ in range(2):
        cache.get_object(Bucket='bucket', Key=KEY)['Body'].close()
    assert cache.bytes == 0 and client.get_object.call_count == 2
    cache.get_object(Bucket='bucket', Key=KEY, IfMatch='tag')['Body'].close()
    assert client.get_object.call_count == 3


def test_truncated_object_is_never_reused(tmp_path):
    client = Mock(); client.get_object.return_value = dict(Body=io.BytesIO(b'a'), ContentLength=3)
    cache = ReadCache(client, tmp_path)
    with pytest.raises(ValueError, match='truncated'):
        cache.get_object(Bucket='bucket', Key=KEY)
    assert cache.entries == {} and list(tmp_path.iterdir()) == []


def test_real_cleanup_readback_bypasses_the_previously_cached_deleted_object(tmp_path):
    from common.backtest_storage import R2Store
    from common.project_cleanup import apply, digest
    from test_project_cleanup import environment
    original, plan = environment()
    remote_get = original.client.get_object
    def get(**kwargs):
        response = remote_get(**kwargs)
        response['ContentLength'] = len(response['Body'].getvalue())
        return response
    original.client.get_object = get
    cache = ReadCache(original.client, tmp_path)
    objects = R2Store(cache, original.bucket, original.prefix)
    cache.get_object(Bucket=objects.bucket, Key=plan['candidates'][0])['Body'].close()
    result = apply(objects, lambda:plan, digest(plan), max_objects=1, max_bytes=6)
    assert result['objects_deleted'] == 1


def test_mutable_lease_size_change_does_not_invalidate_identical_deletion_plan():
    from common.project_cleanup import apply, digest
    from test_project_cleanup import environment
    objects, plan = environment()
    reviewed = dict(plan, inspected_bytes=100)
    rebuilt = dict(plan, inspected_bytes=109)
    assert digest(reviewed) == digest(rebuilt)
    result = apply(objects, lambda:rebuilt, digest(reviewed), max_objects=1, max_bytes=6)
    assert result['objects_deleted'] == 1
    assert digest(dict(plan, candidate_bytes=7)) != digest(plan)


def test_production_entrypoint_repairs_deletes_and_measures_actual_remaining_storage(tmp_path, monkeypatch):
    import json
    import sys
    from datetime import datetime, timedelta, timezone
    from common.backtest_storage import R2Store, canonical, MARKER
    from maintenance import project_r2_cleanup as command
    from test_project_retention import setup
    client, checkpoints, journal, registry, _ = setup()
    registry['complete'] = False
    client.put_object(Bucket=checkpoints.bucket, Key='project/v1/retention.json', Body=canonical(registry))
    orphan = R2Store(client, checkpoints.bucket, 'project/v1/values').write(dict(unused=list(range(1000))))
    remote_get = client.get_object
    def get(**kwargs):
        response = remote_get(**kwargs)
        response['ContentLength'] = len(response['Body'].getvalue())
        return response
    client.get_object = get
    old = datetime.now(timezone.utc)-timedelta(days=14)
    client.list_objects_v2 = lambda **kwargs: dict(IsTruncated=False, Contents=[
        dict(Key=k, Size=len(v[0]), LastModified=old) for k,v in client.values.items()
        if k.startswith(kwargs['Prefix'])])
    deleted = []
    def delete(**kwargs):
        deleted.append(kwargs['Key'])
        client.values.pop(kwargs['Key'])
    client.delete_object = delete
    monkeypatch.setattr(command, 'store', lambda:R2Store(client, checkpoints.bucket))
    monkeypatch.setenv('GITHUB_REF', 'refs/heads/main')
    monkeypatch.setattr(sys, 'argv', ['cleanup'])
    monkeypatch.chdir(tmp_path)
    (tmp_path/'config').mkdir()
    (tmp_path/'config/project_runtime.json').write_text(json.dumps(dict(max_project_bytes=4*1024**3)))
    command.main()
    result = json.loads((tmp_path/'results/project_r2_cleanup.json').read_text())
    assert result['status'] == 'completed' and result['objects_deleted'] == 1
    assert deleted == [orphan[MARKER]['key']]
    assert result['after']['storage']['project_bytes'] < result['before']['storage']['project_bytes']
    assert result['local_cache']['hits'] > 0
    assert journal.read()[0] == registry['verified_head']


def test_busy_lease_is_retried_without_forcing_or_repeating_a_delete(monkeypatch):
    from maintenance import project_r2_cleanup as command
    from common.project_lease import LeaseBusy
    calls = Mock(side_effect=[LeaseBusy('still owned'), dict(status='registry_verified')])
    monkeypatch.setattr(command, 'repair', calls)
    sleep = Mock(); monkeypatch.setattr(command.time, 'sleep', sleep)
    notice = Mock()
    result = command.repair_when_available(object(), grace_days=7, notify=notice)
    assert result['status'] == 'registry_verified' and calls.call_count == 2
    sleep.assert_called_once()
    notice.assert_called_once_with('waiting_for_writer_lease')


def test_busy_lease_wait_is_bounded_and_other_fatal_leases_are_not_retried(monkeypatch):
    from maintenance import project_r2_cleanup as command
    from common.project_lease import LeaseBusy, LeaseLost
    monkeypatch.setattr(command, 'repair', Mock(side_effect=LeaseBusy('busy')))
    monkeypatch.setattr(command.time, 'monotonic', Mock(side_effect=[0, 1000]))
    sleep = Mock(); monkeypatch.setattr(command.time, 'sleep', sleep)
    with pytest.raises(LeaseBusy):
        command.repair_when_available(object(), grace_days=7, notify=Mock())
    sleep.assert_not_called()
    monkeypatch.setattr(command.time, 'monotonic', lambda:0)
    monkeypatch.setattr(command, 'repair', Mock(side_effect=LeaseLost('barrier active')))
    with pytest.raises(LeaseLost):
        command.repair_when_available(object(), grace_days=7, notify=Mock())
    sleep.assert_not_called()


def test_concurrent_reads_share_one_cache_entry_and_respect_the_total_quota(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    client = backend(); cache = ReadCache(client, tmp_path, max_bytes=3)
    def read(_):
        response = cache.get_object(Bucket='bucket', Key=KEY)
        try:return response['Body'].read()
        finally:response['Body'].close()
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(read, range(16))) == [b'abc']*16
    assert client.get_object.call_count == 1 and cache.bytes == 3
