import gzip

import pytest
from common.backtest_storage import MARKER,R2Store
from common.project_references import ReferenceGraph
from test_project_retention import setup,inventory


def graph_case():
    client,store,journal,registry,now = setup()
    return client,store,journal,registry,now


def test_manifest_links_preserve_previous_checkpoint_and_dump():
    client,store,journal,registry,now = graph_case()
    previous,current = registry['retained_checkpoints']
    value = store.read(current)
    audit = value['reference_inventory']
    audit.update(checkpoints=[previous[MARKER]['sha256']],requires_resolution=True)
    reference = store.write(value)
    graph = ReferenceGraph(store,{v['Key']:v for v in inventory(client,now)})
    graph.add(reference[MARKER]['key'])
    graph.resolve()
    assert previous[MARKER]['key'] in graph.reachable
    assert store.read(previous)['dump']['key'] in graph.reachable
    assert not graph.unresolved and not graph.unaudited


def test_transitive_json_text_values_are_verified_and_followed():
    import json
    client,store,journal,registry,now = graph_case()
    values = R2Store(client,store.bucket,'project/v1/values')
    leaf = values.write({'payload':'safe'})
    root = values.write({'payload':json.dumps({'nested':leaf})})
    graph = ReferenceGraph(store,{v['Key']:v for v in inventory(client,now)})
    graph.add(root[MARKER]['key'])
    graph.resolve()
    assert leaf[MARKER]['key'] in graph.reachable
    assert not graph.unresolved


@pytest.mark.parametrize('kind',['dump','json'])
def test_corruption_blocks_graph(kind):
    client,store,journal,registry,now = graph_case()
    reference = registry['retained_checkpoints'][0]
    key = store.read(reference)['dump']['key'] if kind == 'dump' else reference[MARKER]['key']
    bad = b'corrupt' if kind == 'dump' else gzip.compress(b'{"changed":true}')
    client.put_object(Bucket=store.bucket,Key=key,Body=bad)
    graph = ReferenceGraph(store,{v['Key']:v for v in inventory(client,now)})
    graph.add(reference[MARKER]['key'])
    with pytest.raises(ValueError,match='integrity|size differs'):graph.resolve()


def test_missing_reference_unknown_mutable_key_and_read_budget_fail_closed():
    client,store,journal,registry,now = graph_case()
    entries = {v['Key']:v for v in inventory(client,now)}
    graph = ReferenceGraph(store,entries)
    graph.add('project/v1/head.json')
    graph.resolve()
    assert graph.unresolved == {'project/v1/head.json'}
    graph.add('project/v1/values/ff/'+'f'*64+'.json.gz')
    with pytest.raises(ValueError,match='absent'):graph.resolve()
    graph = ReferenceGraph(store,entries,max_read_bytes=1)
    graph.add(registry['retained_checkpoints'][0][MARKER]['key'])
    with pytest.raises(ValueError,match='budget'):graph.resolve()
