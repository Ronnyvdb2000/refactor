from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import Mock

import psycopg2
import pytest

from common.backtest_storage import MARKER, R2Store, canonical
from common import project_checkpoint as checkpoint
from common import project_checkpoint_audit as audit
from common.project_compaction import _registry_read
from common.project_journal import Journal
from common.project_retention import plan
from test_project_retention import setup, inventory
from test_project_checkpoint import native, objects

LOCAL = 'postgresql://runner:local-only@127.0.0.1/project_r2_verify'


def legacy_environment(monkeypatch):
    client, objects, journal, registry, now = setup()
    manifest = objects.read(registry['retained_checkpoints'][0])
    references = manifest.pop('reference_inventory')
    manifest['schema'] = {}
    manifest.setdefault('tables', {})
    reference = objects.write(manifest)
    registry['retained_checkpoints'][0] = reference
    registry['complete'] = False
    client.put_object(Bucket=objects.bucket, Key='project/v1/retention.json', Body=canonical(registry))
    monkeypatch.setattr(audit, 'inventory', lambda objects: inventory(client, now))
    return client, objects, journal, registry, now, manifest, reference, references


def test_verified_sidecar_repairs_old_reference_proof_without_rewriting_snapshot(monkeypatch):
    client, objects, journal, registry, now, manifest, reference, references = legacy_environment(monkeypatch)
    capture = Mock(return_value=references)
    monkeypatch.setattr(audit, 'capture', capture)
    key = reference[MARKER]['key']
    original = client.values[key]
    original_head = journal.read()
    result = audit.repair(objects, [key], LOCAL)
    assert result['status'] == 'legacy_reference_audits_verified'
    assert result['objects_deleted'] == 0
    assert client.values[key] == original and journal.read() == original_head
    actual = _registry_read(journal)[1]
    assert actual['complete'] is False
    assert actual['retained_checkpoints'] == registry['retained_checkpoints']
    proof = plan(journal, objects, {**actual, 'complete': True}, inventory(client, now), now)
    assert proof['status'] == 'planned'
    assert key not in proof['candidates'] and manifest['dump']['key'] not in proof['candidates']
    again = audit.repair(objects, [key], LOCAL)
    assert again['registry_changed'] is False
    assert capture.call_count == 1


def test_failed_restore_never_publishes_any_audit_or_marks_registry_complete(monkeypatch):
    client, objects, journal, registry, now, manifest, reference, references = legacy_environment(monkeypatch)
    monkeypatch.setattr(audit, 'capture', Mock(side_effect=ValueError('restore mismatch')))
    with pytest.raises(ValueError, match='restore mismatch'):
        audit.repair(objects, [reference[MARKER]['key']], LOCAL)
    assert _registry_read(journal)[1] == registry


def test_restored_row_references_continue_to_protect_model_objects(monkeypatch):
    client, objects, journal, registry, now, manifest, reference, references = legacy_environment(monkeypatch)
    model = R2Store(client, objects.bucket, 'project/v1/values').write(dict(model='must remain'))
    manifest['tables'] = dict(model_rows=dict(rows=1))
    reference = objects.write(manifest)
    registry['retained_checkpoints'][0] = reference
    client.put_object(Bucket=objects.bucket, Key='project/v1/retention.json', Body=canonical(registry))
    references.update(rows=1, paths=[model[MARKER]['key']], requires_resolution=True)
    monkeypatch.setattr(audit, 'capture', Mock(return_value=references))
    audit.repair(objects, [reference[MARKER]['key']], LOCAL)
    actual = _registry_read(journal)[1]
    proof = plan(journal, objects, {**actual, 'complete': True}, inventory(client, now), now)
    assert proof['status'] == 'planned'
    assert model[MARKER]['key'] not in proof['candidates']


@pytest.mark.parametrize('field', ['manifest_sha256', 'dump', 'tables', 'schema', 'sequence_states'])
def test_evidence_for_different_snapshot_or_metadata_is_rejected(monkeypatch, field):
    client, objects, journal, registry, now, manifest, reference, references = legacy_environment(monkeypatch)
    monkeypatch.setattr(audit, 'capture', Mock(return_value=references))
    key = reference[MARKER]['key']
    audit.repair(objects, [key], LOCAL)
    actual = _registry_read(journal)[1]
    evidence_store = R2Store(client, objects.bucket, 'project/v1/provenance')
    evidence = evidence_store.read(actual['checkpoint_audits'][reference[MARKER]['sha256']])
    evidence[field] = 'different'
    actual['checkpoint_audits'][reference[MARKER]['sha256']] = evidence_store.write(evidence)
    with pytest.raises(ValueError, match='differs'):
        plan(journal, objects, {**actual, 'complete': True}, inventory(client, now), now)


def test_audit_target_and_database_are_strictly_bounded(monkeypatch):
    client, objects, journal, registry, now, manifest, reference, references = legacy_environment(monkeypatch)
    with pytest.raises(ValueError, match='isolated'):
        audit.repair(objects, [reference[MARKER]['key']], 'postgresql://u@production.example/project_r2_verify')
    with pytest.raises(ValueError, match='bounded'):
        audit.repair(objects, [], LOCAL)
    with pytest.raises(ValueError, match='target'):
        audit.repair(objects, ['project/v1/head.json'], LOCAL)


def test_missing_nested_audit_stops_before_downloading_dump_or_entire_history(monkeypatch):
    from common.project_references import ReferenceGraph
    client, objects, journal, registry, now, manifest, reference, references = legacy_environment(monkeypatch)
    get = Mock(wraps=client.get_object)
    monkeypatch.setattr(client, 'get_object', get)
    graph = ReferenceGraph(objects, {entry['Key']: entry for entry in inventory(client, now)})
    graph.add(reference[MARKER]['key'])
    graph.resolve()
    assert graph.unaudited == {reference[MARKER]['key']}
    assert not any(call.kwargs['Key'].endswith('.dump') for call in get.call_args_list)


def test_native_real_restore_rebuilds_reference_inventory_and_rejects_bad_rows(native, objects, monkeypatch):
    source_dsn, local_dsn = native
    model = R2Store(objects.client, objects.bucket, 'project/v1/values').write(dict(model='retained'))
    connection = psycopg2.connect(source_dsn)
    with connection, connection.cursor() as cur:
        cur.execute('UPDATE public.parent SET payload=%s::jsonb WHERE id=1', (json.dumps(model),))
    connection.close()
    exported = checkpoint.export_and_verify(source_dsn, local_dsn, objects=objects)
    manifest = objects.read(exported['manifest'])
    expected = manifest.pop('reference_inventory')
    legacy = objects.write(manifest)
    journal = Journal(R2Store(objects.client, objects.bucket, 'project/v1/transactions'))
    head = journal.initialize(legacy[MARKER]['sha256'], legacy)[0]
    registry = dict(version=1, complete=False, verified_head=head,
                    retained_checkpoints=[legacy], pinned_heads=[])
    objects.client.put_object(Bucket=objects.bucket, Key='project/v1/retention.json', Body=canonical(registry))
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(audit, 'inventory', lambda store: [dict(Key=key, Size=len(raw),
        LastModified=now-timedelta(days=14)) for key, raw in objects.client.data.items()])
    result = audit.repair(objects, [legacy[MARKER]['key']], local_dsn)
    assert result['status'] == 'legacy_reference_audits_verified'
    evidence_refs = _registry_read(journal)[1]['checkpoint_audits']
    rebuilt = audit.reference_inventory(objects, legacy[MARKER]['key'], manifest, evidence_refs)
    assert rebuilt == expected and model[MARKER]['key'] in rebuilt['paths']
    broken = deepcopy(manifest)
    broken['tables']['parent']['rows'] += 1
    with pytest.raises(ValueError, match='rows differ'):
        audit.capture(objects, broken, local_dsn)
