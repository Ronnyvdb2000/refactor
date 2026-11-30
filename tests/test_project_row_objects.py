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
