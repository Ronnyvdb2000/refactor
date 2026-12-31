import pytest
from common.project_cleanup_batch import select
from common.project_cleanup import digest
from common.project_references import ReferenceGraph


def test_largest_objects_are_selected_and_every_candidate_remains_in_proof_digest():
    entries = [dict(Key=key, Size=size) for key, size in [('small', 1), ('large', 9), ('middle', 4)]]
    plan = dict(status='planned', dry_run=True, candidates=['small', 'large', 'middle'],
                candidate_bytes=14, inspected_bytes=100)
    batch = select(plan, entries, max_objects=1)
    assert batch['candidates'] == ['large'] and batch['candidate_bytes'] == 9
    assert batch['remaining_candidates'] == 2
    assert digest(select({**plan, 'inspected_bytes': 101}, entries, max_objects=1)) == digest(batch)
    changed = {**plan, 'candidates': ['large', 'middle'], 'candidate_bytes': 13}
    assert digest(select(changed, entries, max_objects=1)) != digest(batch)
    assert plan['candidates'] == ['small', 'large', 'middle']


def test_bytes_and_object_limits_and_changed_inventory_are_enforced():
    plan = dict(status='planned', dry_run=True, candidates=['a', 'b', 'c'], candidate_bytes=13)
    entries = [dict(Key=key, Size=size) for key, size in [('a', 8), ('b', 3), ('c', 2)]]
    batch = select(plan, entries, max_bytes=5)
    assert batch['candidates'] == ['b', 'c'] and batch['candidate_bytes'] == 5
    with pytest.raises(ValueError, match='changed'):
        select({**plan, 'candidate_bytes': 14}, entries)
    with pytest.raises(ValueError, match='incomplete'):
        select(plan, entries[:1])
    with pytest.raises(ValueError, match='successful'):
        select(dict(status='blocked'), entries)


def test_reference_read_budget_stays_bounded_and_explicit_test_limits_win(monkeypatch):
    monkeypatch.setenv('PROJECT_RETENTION_READ_BUDGET', str(16*1024**3))
    graph = ReferenceGraph(None, {})
    assert graph.max_read_bytes == 16*1024**3
    with pytest.raises(ValueError, match='budget exceeded'):
        ReferenceGraph(None, {}, max_read_bytes=1)._account(2)
    monkeypatch.setenv('PROJECT_RETENTION_READ_BUDGET', str(33*1024**3))
    with pytest.raises(ValueError, match='Invalid reference read budget'):
        ReferenceGraph(None, {})


def test_revalidation_uses_reviewed_age_boundary_without_skipping_head_checks(monkeypatch):
    from datetime import timedelta
    from common.backtest_storage import canonical
    from maintenance import project_r2_storage_report as storage
    from test_project_retention import setup, inventory
    client, objects, journal, registry, now = setup()
    client.put_object(Bucket=objects.bucket, Key='project/v1/retention.json', Body=canonical(registry))
    orphan = 'project/v1/values/ff/'+'f'*64+'.json.gz'
    client.put_object(Bucket=objects.bucket, Key=orphan, Body=b'orphan')
    entries = inventory(client, now)
    for entry in entries:
        if entry['Key'] == orphan:
            entry['LastModified'] = now-timedelta(days=7)+timedelta(minutes=1)
    monkeypatch.setattr(storage, 'inventory', lambda objects: entries)
    first = storage.report(objects, now=now)['retention']
    later = storage.report(objects, now=now+timedelta(minutes=2))['retention']
    assert orphan not in first['candidates'] and orphan in later['candidates']
    assert digest(storage.report(objects, now=now)['retention']) == digest(first)
    registry['verified_head'] = {}
    client.put_object(Bucket=objects.bucket, Key='project/v1/retention.json', Body=canonical(registry))
    assert storage.report(objects, now=now)['retention']['status'] == 'blocked_unverified_head'


def test_registry_repair_then_cleanup_accepts_later_metadata_without_aging_candidates(monkeypatch):
    from datetime import datetime, timedelta
    from common.backtest_storage import canonical
    from common.project_maintenance import read_fence
    from common import project_registry_repair as repair
    from maintenance import project_r2_cleanup as runner, project_r2_storage_report as storage
    from test_project_retention import setup

    client, objects, journal, registry, proof_time = setup()
    measured = proof_time + timedelta(minutes=5)
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return measured
    monkeypatch.setattr(storage, 'datetime', Clock)
    modified, deleted = {}, []
    put = client.put_object
    def write(**kwargs):
        put(**kwargs)
        modified[kwargs['Key']] = measured
    def remove(Bucket, Key):
        client.values.pop(Key)
        deleted.append(Key)
    monkeypatch.setattr(client, 'put_object', write)
    monkeypatch.setattr(client, 'delete_object', remove, raising=False)
    def entries(_):
        return [dict(Key=k, Size=len(v[0]), LastModified=modified.get(k, proof_time-timedelta(days=14)))
                for k, v in client.values.items()]
    for module in (repair, storage, runner):
        monkeypatch.setattr(module, 'inventory', entries)
    client.put_object(Bucket=objects.bucket, Key='project/v1/retention.json', Body=canonical(registry))
    old = 'project/v1/values/ff/' + 'f'*64 + '.json.gz'
    young = old.replace('f'*64, 'e'*64)
    for key in (old, young):
        client.put_object(Bucket=objects.bucket, Key=key, Body=b'orphan')
    modified[old] = proof_time-timedelta(days=14)
    # This object crosses the age threshold during repair, but was not reviewed.
    modified[young] = proof_time-timedelta(days=7)+timedelta(minutes=1)

    repaired = repair.repair(objects, now=proof_time)
    assert repaired['status'] == 'registry_verified'
    report = storage.report(objects, now=proof_time)
    assert report['retention_planned_at'] == proof_time.isoformat()
    assert report['details']['measured_at'] == measured.isoformat()
    assert report['retention']['candidates'] == [old]
    result = runner.drain(objects, lambda: storage.report(objects, now=proof_time)['retention'])
    assert result['objects_deleted'] == 1 and deleted == [old]
    assert young in client.values and not read_fence(objects)[0]['active']
    # Separating clocks must not legitimize genuinely future inventory metadata.
    modified[young] = measured+timedelta(seconds=1)
    with pytest.raises(ValueError, match='Invalid storage detail inventory'):
        storage.report(objects, now=proof_time)


def test_drain_rebuilds_after_each_batch_and_stops_at_the_object_bound(monkeypatch):
    from maintenance import project_r2_cleanup as runner
    from test_project_cleanup import environment, KEY
    objects, _ = environment()
    second = KEY.replace('f'*64, 'e'*64)
    objects.client.put_object(Bucket=objects.bucket, Key=second, Body=b'second')
    def entries(_):
        return [dict(Key=k, Size=len(v[0])) for k,v in objects.client.values.items()
                if k in (KEY, second)]
    monkeypatch.setattr(runner, 'inventory', entries)
    def plan():
        rows = entries(objects)
        return dict(status='planned', dry_run=True, candidates=[r['Key'] for r in rows],
                    candidate_bytes=sum(r['Size'] for r in rows))
    progress = []
    first = runner.drain(objects, plan, max_objects=1, max_batches=1,
                         progress=lambda count, batches, left: progress.append((count, left)))
    assert first['objects_deleted'] == 1 and first['remaining_candidates'] == 1
    assert progress == [(1, 1)]
    second_run = runner.drain(objects, plan, max_objects=1)
    assert second_run['objects_deleted'] == 1 and second_run['remaining_candidates'] == 0
    assert len(objects.client.deleted) == 2
    assert runner.drain(objects, plan)['objects_deleted'] == 0


def test_drain_finishes_multiple_batches_without_repeating_deletes(monkeypatch):
    from maintenance import project_r2_cleanup as runner
    from test_project_cleanup import environment, KEY
    objects, _ = environment()
    second = KEY.replace('f'*64, 'e'*64)
    objects.client.put_object(Bucket=objects.bucket, Key=second, Body=b'second')
    def entries(_):
        return [dict(Key=k, Size=len(v[0])) for k,v in objects.client.values.items()
                if k in (KEY, second)]
    monkeypatch.setattr(runner, 'inventory', entries)
    def plan():
        rows = entries(objects)
        return dict(status='planned', dry_run=True, candidates=[r['Key'] for r in rows],
                    candidate_bytes=sum(r['Size'] for r in rows))
    result = runner.drain(objects, plan, max_objects=1)
    assert result['objects_deleted'] == 2 and result['remaining_candidates'] == 0
    assert len(result['batches']) == 2 and len(set(objects.client.deleted)) == 2


def test_drain_stops_after_uncertain_delete_without_retry_or_false_progress(monkeypatch):
    from maintenance import project_r2_cleanup as runner
    from common.project_maintenance import read_fence
    from test_project_cleanup import environment, KEY
    objects, _ = environment()
    second = KEY.replace('f'*64, 'e'*64)
    objects.client.put_object(Bucket=objects.bucket, Key=second, Body=b'second')
    def entries(_):
        return [dict(Key=k, Size=len(v[0])) for k,v in objects.client.values.items()
                if k in (KEY, second)]
    monkeypatch.setattr(runner, 'inventory', entries)
    def plan():
        rows = entries(objects)
        return dict(status='planned', dry_run=True, candidates=[r['Key'] for r in rows],
                    candidate_bytes=sum(r['Size'] for r in rows))
    confirmed = []
    def progress(count, batches, left):
        confirmed.append(count)
        objects.client.failure = 'after'
    with pytest.raises(OSError, match='uncertain'):
        runner.drain(objects, plan, max_objects=1, progress=progress)
    assert confirmed == [1] and len(objects.client.deleted) == 2
    assert read_fence(objects)[0]['active'] is True


def test_cleanup_can_stop_between_confirmed_deletes_and_release_fence():
    from common.project_cleanup import apply, digest
    from common.project_maintenance import read_fence
    from test_project_cleanup import environment, KEY
    objects, _ = environment()
    second = KEY.replace('f'*64, 'e'*64)
    objects.client.put_object(Bucket=objects.bucket, Key=second, Body=b'second')
    plan = dict(status='planned', dry_run=True, candidates=[KEY, second], candidate_bytes=12)
    result = apply(objects, lambda:plan, digest(plan), max_objects=2, max_bytes=12,
                   stop_requested=lambda: bool(objects.client.deleted))
    assert result['objects_deleted'] == 1 and objects.client.deleted == [KEY]
    assert second in objects.client.values
    assert read_fence(objects)[0]['active'] is False
