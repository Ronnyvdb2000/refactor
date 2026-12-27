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
