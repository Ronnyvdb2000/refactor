import json
from common.backtest_storage import R2Store, canonical
from common.project_compaction import _registry_read
from common import project_registry_repair as repair
from test_project_retention import setup, inventory


def environment(monkeypatch):
    client, checkpoints, journal, registry, now = setup()
    registry['complete'] = False
    key = 'project/v1/retention.json'
    client.put_object(Bucket=checkpoints.bucket, Key=key, Body=canonical(registry))
    monkeypatch.setattr(repair, 'inventory', lambda objects: inventory(client, now))
    return client, checkpoints, journal, registry, now


def test_repairs_only_after_full_graph_proof_and_preserves_every_pin(monkeypatch):
    client, objects, journal, original, now = environment(monkeypatch)
    result = repair.repair(objects, now=now)
    assert result['status'] == 'registry_verified'
    _, actual, _ = _registry_read(journal)
    assert actual['complete'] is True
    assert actual['retained_checkpoints'] == original['retained_checkpoints']
    assert actual['pinned_heads'] == original['pinned_heads']
    assert result['objects_deleted'] == 0


def test_legacy_provenance_never_gets_marked_complete(monkeypatch):
    client, objects, journal, original, now = environment(monkeypatch)
    manifest = objects.read(original['retained_checkpoints'][0])
    manifest.pop('reference_inventory')
    original['retained_checkpoints'][0] = objects.write(manifest)
    client.put_object(Bucket=objects.bucket, Key='project/v1/retention.json', Body=canonical(original))
    result = repair.repair(objects, now=now)
    assert result['status'] == 'repair_blocked'
    assert result['proof']['status'] == 'blocked_checkpoint_provenance'
    assert _registry_read(journal)[1]['complete'] is False
