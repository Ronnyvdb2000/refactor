from datetime import timedelta
import hashlib

import pytest

from common.backtest_storage import MARKER, R2Store, canonical
from common.project_journal import Journal
from common.project_recovery_retention import rotate
from common.project_retention import plan
from test_project_retention import setup, inventory


def checkpoint(objects, content):
    digest = hashlib.sha256(content).hexdigest()
    key = f'project/v1/dumps/{digest}.dump'
    objects.client.put_object(Bucket=objects.bucket, Key=key, Body=content)
    return objects.write(dict(version=1, phase='shadow_verified',
        dump=dict(key=key, sha256=digest, bytes=len(content)),
        reference_inventory=dict(version=1, scope='public_snapshot_rows', rows=0,
                                 paths=[], checkpoints=[], requires_resolution=False)))


def history():
    client, objects, journal, registry, now = setup()
    recent = checkpoint(objects, b'recent recovery')
    expired = checkpoint(objects, b'expired recovery')
    registry['retained_checkpoints'].extend([recent, expired])
    registry['pinned_heads'] = [dict(version=1, checkpoint=ref[MARKER]['sha256'],
        sequence=0, transaction=None) for ref in registry['retained_checkpoints']]
    entries = inventory(client, now)
    for entry in entries:
        if entry['Key'] == recent[MARKER]['key']:
            entry['LastModified'] = now-timedelta(days=1)
    return client, objects, journal, registry, entries, now, recent, expired


def test_expires_only_old_recovery_roots_and_keeps_current_previous_and_recent():
    client, objects, journal, registry, entries, now, recent, expired = history()
    candidate, result = rotate(registry, journal.read()[0], entries, now, 7)
    assert candidate['retained_checkpoints'] == [registry['retained_checkpoints'][1], recent]
    assert len(candidate['pinned_heads']) == 2
    assert result['expired_checkpoint_roots'] == 2
    assert result['expired_recovery_heads'] == 2
    assert len(registry['retained_checkpoints']) == 4
    proof = plan(journal, objects, candidate, entries, now)
    assert proof['status'] == 'planned'
    assert expired[MARKER]['key'] in proof['candidates']
    assert objects.read(expired)['dump']['key'] in proof['candidates']


def test_current_and_previous_are_kept_even_when_both_are_older_than_policy():
    client, objects, journal, registry, now = setup()
    candidate, report = rotate(registry, journal.read()[0], inventory(client, now), now, 7)
    assert candidate['retained_checkpoints'] == registry['retained_checkpoints']
    assert report['expired_checkpoint_roots'] == 0


def test_expired_recovery_referenced_by_live_snapshot_is_never_a_candidate():
    client, objects, journal, registry, entries, now, recent, expired = history()
    current = objects.read(registry['retained_checkpoints'][1])
    current['reference_inventory'].update(paths=[expired[MARKER]['key']], requires_resolution=True)
    current_ref = objects.write(current)
    registry['retained_checkpoints'][1] = current_ref
    head = dict(version=1, checkpoint=current_ref[MARKER]['sha256'], sequence=0, transaction=None)
    client.put_object(Bucket=objects.bucket, Key=journal.key, Body=canonical(head))
    registry.update(verified_head=head, pinned_heads=[])
    entries = inventory(client, now)
    candidate, _ = rotate(registry, head, entries, now, 7)
    assert expired not in candidate['retained_checkpoints']
    proof = plan(journal, objects, candidate, entries, now)
    assert proof['status'] == 'planned'
    assert expired[MARKER]['key'] not in proof['candidates']
    assert objects.read(expired)['dump']['key'] not in proof['candidates']


def test_unknown_pin_and_missing_checkpoint_inventory_block_rotation():
    client, objects, journal, registry, entries, now, recent, expired = history()
    registry['pinned_heads'].append(dict(version=1, checkpoint='f'*64, sequence=0, transaction=None))
    with pytest.raises(ValueError, match='known checkpoint'):
        rotate(registry, journal.read()[0], entries, now, 7)
    registry['pinned_heads'].pop()
    with pytest.raises(ValueError, match='absent'):
        rotate(registry, journal.read()[0], [], now, 7)


def test_independent_probe_keeps_an_expired_production_recovery_alive():
    client, objects, journal, registry, entries, now, recent, expired = history()
    namespace = 'project/v1/probes/123'
    probe = Journal(R2Store(client, objects.bucket, namespace+'/transactions'), namespace)
    probe.initialize(expired[MARKER]['sha256'], expired)
    entries = inventory(client, now)
    for entry in entries:
        if entry['Key'] == recent[MARKER]['key']:
            entry['LastModified'] = now-timedelta(days=1)
    candidate, _ = rotate(registry, journal.read()[0], entries, now, 7)
    assert expired not in candidate['retained_checkpoints']
    proof = plan(journal, objects, candidate, entries, now)
    assert proof['status'] == 'planned'
    assert expired[MARKER]['key'] not in proof['candidates']
    assert objects.read(expired)['dump']['key'] not in proof['candidates']


def test_rotation_is_published_only_after_successful_full_reference_proof(monkeypatch):
    from common import project_registry_repair
    from common.project_compaction import _registry_read
    client, objects, journal, registry, entries, now, recent, expired = history()
    registry['complete'] = False
    client.put_object(Bucket=objects.bucket, Key='project/v1/retention.json', Body=canonical(registry))
    monkeypatch.setattr(project_registry_repair, 'inventory', lambda objects: entries)
    result = project_registry_repair.repair(objects, now=now, recovery_days=7)
    assert result['status'] == 'registry_verified'
    assert result['recovery_rotation']['expired_checkpoint_roots'] == 2
    assert _registry_read(journal)[1]['complete'] is True
    assert expired not in _registry_read(journal)[1]['retained_checkpoints']


def test_unknown_live_reference_prevents_publishing_any_root_expiration(monkeypatch):
    from common import project_registry_repair
    from common.project_compaction import _registry_read
    client, objects, journal, registry, entries, now, recent, expired = history()
    current = objects.read(registry['retained_checkpoints'][1])
    current['reference_inventory'].update(paths=['project/v1/unknown'], requires_resolution=True)
    reference = objects.write(current)
    registry['retained_checkpoints'][1] = reference
    head = dict(version=1, checkpoint=reference[MARKER]['sha256'], sequence=0, transaction=None)
    client.put_object(Bucket=objects.bucket, Key=journal.key, Body=canonical(head))
    registry.update(complete=False, verified_head=head, pinned_heads=[])
    client.put_object(Bucket=objects.bucket, Key='project/v1/retention.json', Body=canonical(registry))
    monkeypatch.setattr(project_registry_repair, 'inventory', lambda objects: inventory(client, now))
    result = project_registry_repair.repair(objects, now=now, recovery_days=7)
    assert result['status'] == 'repair_blocked'
    assert result['proof']['unresolved_references'] == ['project/v1/unknown']
    assert _registry_read(journal)[1] == registry
