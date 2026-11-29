from unittest.mock import MagicMock
import pytest
from maintenance import run_backtest_storage_batch as batch


def setup(monkeypatch, *, changed=False, missing=False):
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    source=dict(selection_snapshot={'plans':[]},invariant='fixed')
    cur.fetchone.side_effect=[source,{**source,'invariant':'changed' if changed else 'fixed'},(1234,)]
    data=[dict(ticker='ABC',data={'bars':[]})]
    cur.fetchall.side_effect=[data,[] if missing else data]
    operation=MagicMock(return_value=dict(run_key='frozen',changed_rows=0))
    monkeypatch.setattr(batch,'migrate',operation)
    return conn,operation


def test_batch_verifies_snapshot_cache_and_run_invariants(monkeypatch):
    conn,operation=setup(monkeypatch)
    report=batch.run_batch(conn,dict(run_keys=['frozen'],cache_limit=1))
    operation.assert_called_once_with(conn,'frozen',mode='apply',limit=1)
    assert report['database_bytes']==1234
    assert report['reports'][0]['frozen_values_verified']


@pytest.mark.parametrize('changed,missing',[(True,False),(False,True)])
def test_batch_stops_when_frozen_state_differs(monkeypatch,changed,missing):
    conn,_=setup(monkeypatch,changed=changed,missing=missing)
    with pytest.raises(ValueError):batch.run_batch(conn,dict(run_keys=['frozen'],cache_limit=1))


@pytest.mark.parametrize('batch_request',[{},dict(run_keys=['x','x']),dict(run_keys=['x'],cache_limit=0),
                                    dict(run_keys=['x'],cache_limit=101)])
def test_invalid_batch_cannot_write(monkeypatch,batch_request):
    conn,operation=setup(monkeypatch)
    with pytest.raises(ValueError):batch.run_batch(conn,batch_request)
    operation.assert_not_called()


def test_paused_batch_does_not_touch_database(monkeypatch):
    conn,operation=setup(monkeypatch)
    assert batch.run_batch(conn,dict(paused=True))==dict(status='paused')
    conn.cursor.assert_not_called()
    operation.assert_not_called()


def test_large_batch_requires_splitting(monkeypatch):
    conn,operation=setup(monkeypatch)
    with pytest.raises(ValueError):batch.run_batch(conn,dict(run_keys=[str(i) for i in range(6)]))
    operation.assert_not_called()
