from datetime import datetime,timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from common.project_storage_usage import inventory,usage,require_capacity


def entry(key,size=7):
    return dict(Key='project/v1/'+key,Size=size,LastModified=datetime.now(timezone.utc))


def objects(*pages):
    return SimpleNamespace(bucket='private-test',client=SimpleNamespace(
        list_objects_v2=Mock(side_effect=pages)))


def test_inventory_follows_every_page_and_limits_scope():
    first,second = entry('dumps/a.dump'),entry('probes/123/head.json',11)
    store = objects(dict(Contents=[first],IsTruncated=True,NextContinuationToken='next'),
                    dict(Contents=[second],IsTruncated=False))
    result = inventory(store)
    assert result == [first,second]
    calls = store.client.list_objects_v2.call_args_list
    assert calls[0].kwargs == dict(Bucket='private-test',Prefix='project/v1/',MaxKeys=1000)
    assert calls[1].kwargs['ContinuationToken'] == 'next'
    report = usage(result,max_bytes=19)
    assert report['project_bytes'] == 18 and report['remaining_bytes'] == 1
    assert report['groups']['probes'] == dict(objects=1,bytes=11)
    require_capacity(report)
    with pytest.raises(RuntimeError,match='admission limit'):
        require_capacity(usage(result,max_bytes=18))


@pytest.mark.parametrize('bad',[
    {},dict(IsTruncated=True),dict(IsTruncated=True,NextContinuationToken=''),
    dict(Contents=[entry('x'),entry('x')],IsTruncated=False),
    dict(Contents=[{**entry('x'),'Key':'backtests/v1/keep'}],IsTruncated=False),
    dict(Contents=[{**entry('x'),'Size':True}],IsTruncated=False),
    dict(Contents=[{**entry('x'),'LastModified':datetime(2026,1,1)}],IsTruncated=False),
])
def test_incomplete_or_invalid_inventory_is_never_reported_as_complete(bad):
    with pytest.raises(ValueError):
        inventory(objects(bad))


def test_cyclic_pagination_and_object_cap_fail_closed():
    page = dict(IsTruncated=True,NextContinuationToken='same')
    with pytest.raises(ValueError,match='cyclic'):
        inventory(objects(page,page))
    with pytest.raises(ValueError,match='no partial report'):
        inventory(objects(dict(Contents=[entry('x'),entry('y')],IsTruncated=False)),max_objects=1)


def test_storage_failure_is_not_an_empty_inventory():
    with pytest.raises(OSError):
        inventory(objects(OSError('unavailable')))


def test_report_is_written_before_capacity_rejection(tmp_path):
    from maintenance.project_r2_run import storage_report
    import json
    path = tmp_path/'usage.json'
    store = objects(dict(Contents=[entry('values/a',8)],IsTruncated=False))
    with pytest.raises(RuntimeError,match='admission limit'):
        storage_report(store,7,path)
    assert json.loads(path.read_text())['project_bytes'] == 8


def test_incomplete_registry_reports_usage_but_never_cleanup_candidates(monkeypatch):
    from maintenance.project_r2_storage_report import report
    store = objects(dict(Contents=[entry('dumps/orphan.dump',8)],IsTruncated=False))
    registry = dict(version=1,complete=False,retained_checkpoints=[],pinned_heads=[])
    read = Mock(return_value=('project/v1/retention.json',registry,None))
    monkeypatch.setattr('maintenance.project_r2_storage_report._registry_read',read)
    result = report(store,max_bytes=10)
    assert result['storage']['project_bytes'] == 8
    assert result['retention']['status'] == 'blocked_incomplete_reference_registry'
    assert result['retention']['candidates'] == [] and result['objects_deleted'] == 0


def test_concurrent_registry_change_invalidates_the_report(monkeypatch):
    from maintenance.project_r2_storage_report import report
    store = objects(dict(Contents=[],IsTruncated=False))
    registry = dict(version=1,complete=False,retained_checkpoints=[],pinned_heads=[])
    read = Mock(side_effect=[('registry',registry,'old'),('registry',registry,'new')])
    monkeypatch.setattr('maintenance.project_r2_storage_report._registry_read',read)
    result = report(store,max_bytes=10)
    assert result['retention']['status'] == 'blocked_registry_changed'
    assert result['retention']['candidates'] == []
