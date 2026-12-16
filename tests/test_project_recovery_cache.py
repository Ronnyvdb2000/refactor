import io
import json
from unittest.mock import MagicMock
from uuid import uuid4
import pytest
from common.backtest_storage import R2Store
from common.project_journal import Journal
from common import project_recovery as recovery
from test_project_journal import MemoryS3
from test_project_changes import db


def history(count=2):
    journal=Journal(R2Store(MemoryS3(),'private-test','project/v1/transactions'))
    head=journal.initialize('a'*64)
    old=None
    for n in range(count):
        new=json.dumps(dict(id=1,amount=3,note=str(n)))
        head=journal.append(*head,str(uuid4()),dict(changes=[dict(schema='public',table='capture_probe',
            operation='INSERT' if n==0 else 'UPDATE',old=old,new=new)],sequences=[]))
        old=new
    return journal,head


@pytest.mark.parametrize('limit,expected_reads',[(0,400),(64*1024**2,200)])
def test_verified_history_is_downloaded_once_with_cache_and_replayed_in_order(monkeypatch,tmp_path,limit,expected_reads):
    monkeypatch.chdir(tmp_path)
    journal,head=history(200)
    original=journal.transaction
    reads=[]
    def transaction(state,**kwargs):
        reads.append(state['sequence'])
        return original(state,**kwargs)
    monkeypatch.setattr(journal,'transaction',transaction)
    monkeypatch.setattr('common.project_sequences._guard',lambda *a:None)
    monkeypatch.setattr(recovery,'pending',lambda *a:[])
    monkeypatch.setattr(recovery,'restore',lambda *a:None)
    applied=[]
    monkeypatch.setattr(recovery,'replay',lambda conn,changes:applied.extend(json.loads(c['new'])['note'] for c in changes))
    conn=MagicMock();conn.autocommit=False
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value=None
    assert recovery.recover(conn,journal,'a'*64,cache_bytes=limit)==head
    assert len(reads)==expected_reads
    assert applied==list(map(str,range(200)))
    assert conn.commit.call_count==201
    report=json.loads((tmp_path/'results/project_r2_recovery.json').read_text())
    assert report['transaction_downloads_avoided']==400-expected_reads
    assert report['status']=='completed' and report['transactions']==200
    assert report['changes']==200 and report['checkpoint']=='a'*64


@pytest.mark.parametrize('limit',[0,64*1024**2])
def test_native_cached_recovery_preserves_rows_and_restart_boundary(db,monkeypatch,tmp_path,limit):
    monkeypatch.chdir(tmp_path)
    journal,head=history()
    original=journal.transaction;reads=[]
    def transaction(state,**kwargs):
        reads.append(state['sequence']);return original(state,**kwargs)
    monkeypatch.setattr(journal,'transaction',transaction)
    assert recovery.recover(db,journal,'a'*64,cache_bytes=limit)==head
    assert reads==([2,1,1,2] if limit==0 else [2,1])
    with db.cursor() as cur:
        cur.execute('SELECT id,amount,note FROM capture_probe')
        assert cur.fetchall()==[(1,3,'1')]
    assert recovery.recover(db,journal,'a'*64,cache_bytes=limit)==head
    assert len(reads)==(4 if limit==0 else 2)


def test_cache_is_bounded_and_rejects_modified_bytes_or_boundary():
    stream=io.BytesIO();cache=recovery.TransactionCache(stream,1000)
    state=dict(sequence=1,transaction={'key':'a'})
    record={'payload':{'small':True}}
    cache.remember(state,record)
    assert cache.read(state)==record
    with pytest.raises(ValueError,match='boundary'):
        cache.read(dict(sequence=1,transaction={'key':'b'}))
    stream.seek(0);stream.write(b'!')
    with pytest.raises(ValueError,match='integrity'):
        cache.read(state)
    before=cache.size
    cache.remember(dict(sequence=2),{'big':'x'*1001})
    assert cache.size==before and cache.read(dict(sequence=2)) is None


@pytest.mark.parametrize('limit',[-1,True,257*1024**2])
def test_cache_rejects_unbounded_configuration(limit):
    with pytest.raises(ValueError):recovery.TransactionCache(io.BytesIO(),limit)


def test_corrupt_cache_aborts_before_row_replay(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    journal,_=history()
    monkeypatch.setattr('common.project_sequences._guard',lambda *a:None)
    monkeypatch.setattr(recovery,'pending',lambda *a:[])
    monkeypatch.setattr(recovery.TransactionCache,'read',lambda *a: (_ for _ in ()).throw(ValueError('cache corrupt')))
    replay=MagicMock();monkeypatch.setattr(recovery,'replay',replay)
    conn=MagicMock();conn.autocommit=False
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value=None
    with pytest.raises(recovery.RecoveryFailure,match='discard disposable'):
        recovery.recover(conn,journal,'a'*64)
    replay.assert_not_called();conn.commit.assert_not_called();conn.rollback.assert_called_once()
