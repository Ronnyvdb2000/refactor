from datetime import datetime,timedelta,timezone
import hashlib
import json
from uuid import uuid4
import pytest

from common.backtest_storage import R2Store,MARKER
from common.project_journal import Journal
from common.project_retention import plan
from test_project_journal import MemoryS3


def setup():
    client = MemoryS3()
    checkpoints = R2Store(client,'private-test','project/v1/manifests')
    roots = []
    for content in (b'PGDMP-old',b'PGDMP-current'):
        digest = hashlib.sha256(content).hexdigest()
        key = 'project/v1/dumps/'+digest+'.dump'
        client.put_object(Bucket='private-test',Key=key,Body=content)
        roots.append(checkpoints.write(dict(version=1,phase='shadow_verified',
                     dump=dict(key=key,sha256=digest,bytes=len(content)),
                     reference_inventory=dict(version=1,scope='public_snapshot_rows',rows=0,
                                              paths=[],checkpoints=[],requires_resolution=False))))
    journal = Journal(R2Store(client,'private-test','project/v1/transactions'))
    state = journal.initialize(roots[-1][MARKER]['sha256'])
    large = json.dumps({'universe':['T'+str(i) for i in range(14000)]})
    state = journal.append(*state,str(uuid4()),dict(changes=[dict(old=None,new=large)],sequences=[]))
    registry = dict(version=1,complete=True,verified_head=state[0],retained_checkpoints=roots,pinned_heads=[])
    now = datetime(2026,11,30,tzinfo=timezone.utc)
    return client,checkpoints,journal,registry,now


def inventory(client,now):
    return [dict(Key=key,Size=len(value[0]),LastModified=now-timedelta(days=14))
            for key,value in client.values.items()]


def test_only_old_unreachable_managed_objects_are_candidates():
    client,checkpoints,journal,registry,now = setup()
    orphan = 'project/v1/values/ff/'+'f'*64+'.json.gz'
    probe = 'project/v1/probes/123/values/ff/'+'e'*64+'.json.gz'
    client.put_object(Bucket='private-test',Key=orphan,Body=b'orphan')
    client.put_object(Bucket='private-test',Key=probe,Body=b'probe evidence')
    before = dict(client.values)
    result = plan(journal,checkpoints,registry,inventory(client,now),now)
    assert result['candidates'] == [orphan]
    assert result['candidate_bytes'] == 6 and result['dry_run'] is True
    assert client.values == before  # Planner contains no deletion operation.


def test_incomplete_registry_or_unverified_head_blocks_cleanup():
    client,checkpoints,journal,registry,now = setup()
    assert plan(journal,checkpoints,{**registry,'complete':False},[],now)['candidates'] == []
    assert plan(journal,checkpoints,{**registry,'verified_head':{}},[],now)['status'] == 'blocked_unverified_head'
    with pytest.raises(ValueError,match='previous'):
        plan(journal,checkpoints,{**registry,'retained_checkpoints':registry['retained_checkpoints'][-1:]},[],now)


def test_missing_reachable_value_blocks_cleanup():
    client,checkpoints,journal,registry,now = setup()
    listed = [entry for entry in inventory(client,now) if '/values/' not in entry['Key']]
    with pytest.raises(ValueError,match='absent'):
        plan(journal,checkpoints,registry,listed,now)


def test_grace_period_preserves_recent_orphans():
    client,checkpoints,journal,registry,now = setup()
    orphan = 'project/v1/values/ff/'+'f'*64+'.json.gz'
    client.put_object(Bucket='private-test',Key=orphan,Body=b'orphan')
    listed = inventory(client,now)
    for item in listed:
        if item['Key'] == orphan:item['LastModified'] = now
    assert plan(journal,checkpoints,registry,listed,now)['candidates'] == []


def test_concurrent_head_change_clears_candidates():
    client,checkpoints,journal,registry,now = setup()
    listed = inventory(client,now)
    def moving_inventory():
        journal.append(*journal.read(),str(uuid4()),dict(changes=[],sequences=[]))
        yield from listed
    result = plan(journal,checkpoints,registry,moving_inventory(),now)
    assert result['status'] == 'blocked_head_changed'
    assert result['candidates'] == []


def test_legacy_or_referenced_checkpoint_blocks_candidates():
    client,checkpoints,journal,registry,now = setup()
    root = checkpoints.read(registry['retained_checkpoints'][0])
    for audit in (None, dict(version=1,scope='public_snapshot_rows',rows=0,
                            paths=['project/v1/manifests/ab/example'],checkpoints=[],
                            requires_resolution=True)):
        changed = dict(root)
        if audit is None:changed.pop('reference_inventory')
        else:changed['reference_inventory'] = audit
        replacement = checkpoints.write(changed)
        changed_registry = {**registry,'retained_checkpoints':[replacement,registry['retained_checkpoints'][1]]}
        result = plan(journal,checkpoints,changed_registry,inventory(client,now),now)
        assert result['status'] == 'blocked_checkpoint_provenance'
        assert result['candidates'] == []


def test_model_checkpoint_reference_is_resolved_and_preserved():
    client,checkpoints,journal,registry,now = setup()
    old = checkpoints.read(registry['retained_checkpoints'][0])
    extra = checkpoints.write({**old,'proof':'model-pinned'})
    root = checkpoints.read(registry['retained_checkpoints'][0])
    root['reference_inventory'].update(checkpoints=[extra[MARKER]['sha256']],requires_resolution=True)
    registry['retained_checkpoints'][0] = checkpoints.write(root)
    result = plan(journal,checkpoints,registry,inventory(client,now),now)
    assert result['status'] == 'planned'
    assert extra[MARKER]['key'] not in result['candidates']


def test_probe_checkpoint_protects_shared_manifest_and_dump():
    client,checkpoints,journal,registry,now = setup()
    old = checkpoints.read(registry['retained_checkpoints'][0])
    content = b'PGDMP-probe-only'
    digest = hashlib.sha256(content).hexdigest()
    dump = dict(key=f'project/v1/dumps/{digest}.dump',sha256=digest,bytes=len(content))
    client.put_object(Bucket=checkpoints.bucket,Key=dump['key'],Body=content)
    reference = checkpoints.write({**old,'dump':dump})
    namespace = 'project/v1/probes/123'
    probe = Journal(R2Store(client,checkpoints.bucket,namespace+'/transactions'),namespace)
    probe.initialize(reference[MARKER]['sha256'],reference)
    result = plan(journal,checkpoints,registry,inventory(client,now),now)
    assert result['status'] == 'planned'
    assert reference[MARKER]['key'] not in result['candidates']
    assert dump['key'] not in result['candidates']


def test_reference_in_live_journal_row_preserves_checkpoint():
    client,checkpoints,journal,registry,now = setup()
    old = checkpoints.read(registry['retained_checkpoints'][0])
    reference = checkpoints.write({**old,'proof':'live-model-row'})
    state = journal.append(*journal.read(),str(uuid4()),dict(changes=[
        dict(old=None,new=json.dumps({'checkpoint':reference[MARKER]['sha256']}))],sequences=[]))
    registry['verified_head'] = state[0]
    result = plan(journal,checkpoints,registry,inventory(client,now),now)
    assert result['status'] == 'planned'
    assert reference[MARKER]['key'] not in result['candidates']


def test_probe_head_change_invalidates_plan(monkeypatch):
    client,checkpoints,journal,registry,now = setup()
    namespace = 'project/v1/probes/123'
    probe = Journal(R2Store(client,checkpoints.bucket,namespace+'/transactions'),namespace)
    reference = registry['retained_checkpoints'][0]
    probe.initialize(reference[MARKER]['sha256'],reference)
    original = Journal.read
    calls = 0
    def moving_read(self):
        nonlocal calls
        result = original(self)
        if self.key == probe.key:
            calls += 1
            if calls == 2:return ({**result[0],'sequence':1},'changed')
        return result
    monkeypatch.setattr(Journal,'read',moving_read)
    result = plan(journal,checkpoints,registry,inventory(client,now),now)
    assert result['status'] == 'blocked_probe_changed'
    assert result['candidates'] == []


def test_bulk_transaction_batches_and_embedded_references_are_not_cleanup_candidates():
    from common.project_row_objects import RowObjects
    client,checkpoints,journal,registry,now=setup()
    journal.rows=RowObjects(journal.rows.objects,batch_bytes=128)
    state=journal.append(*journal.read(),str(uuid4()),dict(changes=[
        dict(old=None,new=json.dumps(dict(id=i,pinned=registry['retained_checkpoints'][0],text='a'*200)))
        for i in range(5)],sequences=[]))
    registry['verified_head']=state[0]
    result=plan(journal,checkpoints,registry,inventory(client,now),now)
    assert result['candidates']==[]
    assert result['status']=='planned'


def test_parallel_reference_and_journal_checks_match_serial_with_overlapping_pins(monkeypatch):
    client, checkpoints, journal, registry, now = setup()
    older = journal.read()[0]
    current = journal.append(*journal.read(), str(uuid4()), dict(changes=[], sequences=[]))
    registry.update(verified_head=current[0], pinned_heads=[older, older])
    listed = inventory(client, now)
    monkeypatch.setenv('PROJECT_RETENTION_WORKERS', '1')
    serial = plan(journal, checkpoints, registry, listed, now)
    monkeypatch.setenv('PROJECT_RETENTION_WORKERS', '8')
    parallel = plan(journal, checkpoints, registry, listed, now)
    assert parallel == serial and parallel['status'] == 'planned'


def test_parallel_validation_rejects_corruption_and_missing_objects(monkeypatch):
    monkeypatch.setenv('PROJECT_RETENTION_WORKERS', '8')
    client, checkpoints, journal, registry, now = setup()
    root = checkpoints.read(registry['retained_checkpoints'][0])
    client.values[root['dump']['key']] = (b'bad', 'bad')
    with pytest.raises(ValueError):
        plan(journal, checkpoints, registry, inventory(client, now), now)


def test_independent_immutable_objects_are_actually_read_in_parallel(monkeypatch):
    from threading import Barrier
    from common.project_references import ReferenceGraph
    monkeypatch.setenv('PROJECT_RETENTION_WORKERS', '2')
    client = MemoryS3()
    values = R2Store(client, 'test', 'project/v1/values')
    refs = [values.write(dict(number=n)) for n in (1, 2)]
    keys = {ref[MARKER]['key'] for ref in refs}
    original = client.get_object
    barrier = Barrier(2, timeout=5)
    def read(**kwargs):
        if kwargs['Key'] in keys:barrier.wait()
        return original(**kwargs)
    client.get_object = read
    objects = {key:dict(Size=len(client.values[key][0])) for key in keys}
    graph = ReferenceGraph(values, objects)
    for key in keys:graph.add(key)
    graph.resolve()
    assert graph.reachable == keys and not graph.unresolved


def test_legacy_root_stops_before_downloading_large_dumps(monkeypatch):
    client, checkpoints, journal, registry, now = setup()
    root = checkpoints.read(registry['retained_checkpoints'][0])
    root.pop('reference_inventory')
    registry['retained_checkpoints'][0] = checkpoints.write(root)
    original = client.get_object
    def no_dump(**kwargs):
        assert '/dumps/' not in kwargs['Key']
        return original(**kwargs)
    client.get_object = no_dump
    result = plan(journal, checkpoints, registry, inventory(client, now), now)
    assert result['status'] == 'blocked_checkpoint_provenance'
    assert result['candidates'] == []


def test_probe_cleanup_scope_never_includes_mutable_heads_or_registries():
    from common.project_retention import MANAGED
    prefix='project/v1/probes/42/'
    assert MANAGED.fullmatch(prefix+'values/aa/'+'a'*64+'.json.gz')
    assert MANAGED.fullmatch(prefix+'transactions/aa/'+'a'*64+'.json.gz')
    for key in ('head.json','retention.json','lease.json','completed.json'):
        assert not MANAGED.fullmatch(prefix+key)


def test_probe_orphans_need_thirty_days_and_existing_reference_proof():
    client, checkpoints, journal, registry, now = setup()
    orphan='project/v1/probes/42/values/ff/'+'f'*64+'.json.gz'
    client.put_object(Bucket='private-test', Key=orphan, Body=b'orphan')
    entries=inventory(client, now)
    assert orphan not in plan(journal,checkpoints,registry,entries,now)['candidates']
    for row in entries:
        if row['Key']==orphan:
            row['LastModified']=now-timedelta(days=31)
    assert orphan in plan(journal,checkpoints,registry,entries,now)['candidates']
    assert not plan(journal,checkpoints,{**registry,'complete':False},entries,now)['candidates']
    assert orphan in client.values


def test_old_probe_value_referenced_by_retained_checkpoint_is_never_candidate():
    client, checkpoints, journal, registry, now = setup()
    values=R2Store(client,'private-test','project/v1/probes/42/values')
    protected=values.write(dict(evidence='required'))
    source=checkpoints.read(registry['retained_checkpoints'][0])
    source['reference_inventory']=dict(version=1,scope='public_snapshot_rows',rows=0,
        paths=[protected[MARKER]['key']],checkpoints=[],requires_resolution=True)
    registry['retained_checkpoints'].append(checkpoints.write(source))
    entries=inventory(client, now)
    for row in entries:
        row['LastModified']=now-timedelta(days=31)
    result=plan(journal,checkpoints,registry,entries,now)
    assert result['status']=='planned'
    assert protected[MARKER]['key'] not in result['candidates']
