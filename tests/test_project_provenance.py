import json

from common.project_provenance import ReferenceInventory


def test_plain_rows_and_nonproject_backtests_do_not_require_resolution():
    audit = ReferenceInventory()
    audit.observe(json.dumps({'model':'backtests/v1/objects/abc', 'score':1.2}))
    assert audit.report() == dict(version=1,scope='public_snapshot_rows',rows=1,
                                 paths=[],checkpoints=[],requires_resolution=False)


def test_nested_and_text_encoded_references_are_reported_without_row_data():
    audit = ReferenceInventory()
    path = 'project/v1/probes/123/head.json'
    digest = 'a'*64
    audit.observe(json.dumps({'secret':'never export me', 'nested':[
        {'checkpoint':digest},json.dumps({'path':path,'checkpoint_hash':digest})]}))
    report = audit.report()
    assert report['paths'] == [path]
    assert report['checkpoints'] == [digest]
    assert report['requires_resolution'] is True
    assert 'never export me' not in json.dumps(report)


def test_paths_are_deduplicated_and_escaped_slashes_are_detected():
    audit = ReferenceInventory()
    audit.observe('{"path":"project\\/v1\\/dumps\\/abc.dump"}')
    audit.observe(json.dumps({'path':'project/v1/dumps/abc.dump'}))
    assert audit.report()['paths'] == ['project/v1/dumps/abc.dump']
    assert audit.report()['rows'] == 2
