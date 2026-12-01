import json
from uuid import uuid4
import pytest

from common.backtest_storage import R2Store
from common.project_journal import Journal
from test_project_journal import MemoryS3


def test_large_unchanged_universe_is_shared_and_rows_restore_byte_exact():
    client = MemoryS3()
    journal = Journal(R2Store(client,'private-test','project/v1/transactions'))
    initial = journal.initialize('a'*64)
    universe = json.dumps(['T'+str(i) for i in range(14000)])
    first = '{"processed":0,"universe":'+universe+',"precise":0.123456789012345678901234567890}'
    second = first.replace('"processed":0','"processed":1')
    payload = dict(changes=[dict(id=1,schema='public',table='cycles',operation='UPDATE',old=first,new=second)],sequences=[])
    saved = journal.append(*initial,str(uuid4()),payload)
    raw = journal.transaction(saved[0],hydrate=False)
    assert raw['payload']['encoding'] == 'project-row-parts-v1'
    assert len(json.dumps(raw)) < len(first)//10
    assert journal.transaction(saved[0])['payload'] == payload
    third = second.replace('"processed":1','"processed":2')
    another = dict(changes=[dict(payload['changes'][0],old=second,new=third)],sequences=[])
    saved = journal.append(*saved,str(uuid4()),another)
    assert journal.transaction(saved[0])['payload'] == another
    assert len([key for key in client.values if '/values/' in key]) == 1


def test_corrupt_large_value_is_never_accepted():
    client = MemoryS3()
    journal = Journal(R2Store(client,'private-test','project/v1/transactions'))
    first = journal.initialize('a'*64)
    value = json.dumps({'data':'a'*100000})
    saved = journal.append(*first,str(uuid4()),dict(changes=[dict(old=None,new=value)],sequences=[]))
    key = next(key for key in client.values if '/values/' in key)
    client.values[key] = (b'corrupt','bad')
    with pytest.raises((ValueError,OSError)):
        journal.transaction(saved[0])


def test_large_transactions_use_bounded_immutable_batches_and_one_atomic_head():
    from common.project_row_objects import RowObjects,BATCH_ENCODING
    client=MemoryS3()
    journal=Journal(R2Store(client,'private-test','project/v1/transactions'))
    journal.rows=RowObjects(journal.rows.objects,batch_bytes=1024)
    initial=journal.initialize('a'*64)
    changes=[dict(id=i,schema='public',table='test',operation='INSERT',old=None,
                  new=json.dumps(dict(id=i,precise='0.123456789012345678901',text='é中'*100))) for i in range(20)]
    payload=dict(changes=changes,sequences=[])
    saved=journal.append(*initial,str(uuid4()),payload)
    record=journal.transaction(saved[0],hydrate=False)
    assert record['payload']['encoding']==BATCH_ENCODING
    assert len(record['payload']['batches'])>1
    assert saved[0]['sequence']==1
    assert journal.transaction(saved[0])['payload']==payload
    assert list(journal.rows.iter_changes(record['payload']))==changes
    # The mutable head contains one small record reference, never all row parts.
    assert len(client.values[journal.key][0])<1024
    assert all(ref['_backtest_object']['raw_bytes']<4096 for ref in record['payload']['batches'])


def test_failure_of_any_batch_never_publishes_partial_transaction(monkeypatch):
    from common.project_row_objects import RowObjects
    client=MemoryS3()
    journal=Journal(R2Store(client,'private-test','project/v1/transactions'))
    journal.rows=RowObjects(journal.rows.objects,batch_bytes=128)
    initial=journal.initialize('a'*64)
    original=journal.rows.objects.write
    calls=[]
    def fail(value):
        calls.append(value)
        if len(calls)==2:raise OSError('second batch unavailable')
        return original(value)
    monkeypatch.setattr(journal.rows.objects,'write',fail)
    with pytest.raises(OSError):journal.append(*initial,str(uuid4()),dict(
        changes=[dict(old=None,new=json.dumps(dict(id=i,text='a'*200))) for i in range(5)],sequences=[]))
    assert journal.read()==initial


def test_corrupt_batch_and_false_change_counts_are_rejected():
    from copy import deepcopy
    from common.project_row_objects import RowObjects
    client=MemoryS3()
    journal=Journal(R2Store(client,'private-test','project/v1/transactions'))
    journal.rows=RowObjects(journal.rows.objects,batch_bytes=128)
    initial=journal.initialize('a'*64)
    saved=journal.append(*initial,str(uuid4()),dict(
        changes=[dict(old=None,new=json.dumps(dict(id=i,text='a'*200))) for i in range(5)],sequences=[]))
    record=journal.transaction(saved[0],hydrate=False)
    payload=deepcopy(record['payload']);payload['change_count']+=1
    with pytest.raises(ValueError,match='count differs'):list(journal.rows.iter_changes(payload))
    key=record['payload']['batches'][-1]['_backtest_object']['key']
    client.values[key]=(b'corrupt','bad')
    with pytest.raises((ValueError,OSError)):journal.transaction(saved[0])


def test_failed_final_head_publication_keeps_all_batches_unacknowledged():
    from common.project_row_objects import RowObjects
    client=MemoryS3()
    journal=Journal(R2Store(client,'private-test','project/v1/transactions'))
    journal.rows=RowObjects(journal.rows.objects,batch_bytes=128)
    initial=journal.initialize('a'*64)
    client.fail_head=True
    with pytest.raises(OSError):journal.append(*initial,str(uuid4()),dict(
        changes=[dict(old=None,new=json.dumps(dict(id=i,text='a'*200))) for i in range(5)],sequences=[]))
    assert journal.read()==initial
    assert len([key for key in client.values if '/values/' in key])>1
