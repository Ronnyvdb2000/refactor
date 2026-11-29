"""Offline integrity, migration and legacy/R2 equivalence checks."""
import copy
import gzip
import io
import json

import pandas as pd
import pytest
from botocore.exceptions import ClientError
from common import backtest_storage as storage
from maintenance.migrate_backtest_storage import migrate


class S3:
    def __init__(self): self.objects={};self.fail=False;self.reads=0;self.writes=0
    def put_object(self, Bucket, Key, Body, **kwargs):
        assert kwargs['IfNoneMatch']=='*'
        self.writes+=1
        if Key in self.objects:
            raise ClientError({'Error':{'Code':'PreconditionFailed'},
                'ResponseMetadata':{'HTTPStatusCode':412}},'PutObject')
        self.objects[Key]=Body
    def get_object(self,Bucket,Key):
        self.reads+=1
        if self.fail: raise OSError('object unavailable')
        return {'Body':io.BytesIO(self.objects[Key])}


@pytest.fixture
def backend(monkeypatch):
    client=S3();store=storage.R2Store(client,'private-bucket')
    monkeypatch.setattr(storage,'store',lambda:store)
    monkeypatch.delenv('BACKTEST_STORAGE_BACKEND',raising=False)
    return client,store


@pytest.fixture
def snapshot():
    frame=pd.DataFrame({'datum':pd.to_datetime(['2026-11-25']),'ticker':['ABC'],'score':[1.25]})
    metadata=pd.DataFrame({'ticker':['ABC'],'sector':['Tech']})
    return dict(raw_frame=json.loads(frame.to_json(orient='split',date_format='iso')),
        metadata=json.loads(metadata.to_json(orient='split')),dtypes={'ticker':'object'},
        plans=[{'universe':['ABC']}],comparison_plans_frozen={'parameter':[]})


def test_database_default_needs_no_r2(backend,snapshot):
    assert storage.pack_snapshot(snapshot) is snapshot
    assert storage.pack_cache({'bars':[]})=={'bars':[]}
    assert backend[0].writes==backend[0].reads==0


def test_snapshot_roundtrip_preserves_dataframe_and_plans(backend,snapshot,monkeypatch):
    from analyses.backtest_parameter import restore_inputs
    expected=restore_inputs(snapshot)
    packed=storage.pack_snapshot(snapshot,force=True)
    assert 'raw_frame' not in packed and 'metadata' not in packed
    assert packed['plans']==snapshot['plans']
    assert packed['comparison_plans_frozen']==snapshot['comparison_plans_frozen']
    assert storage.hydrate_snapshot(packed)==snapshot
    for left,right in zip(expected,restore_inputs(packed)): pd.testing.assert_frame_equal(left,right)
    monkeypatch.setenv('BACKTEST_STORAGE_BACKEND','r2')
    assert storage.pack_snapshot(packed)==packed


def test_cache_roundtrip_and_deduplication(backend):
    value={'currency':'USD','bars':[{'day':'2026-11-25','open':3.5,'close':4.0}]}
    first=storage.pack_cache(value,force=True)
    second=storage.pack_cache(dict(reversed(list(value.items()))),force=True)
    assert first==second and len(backend[0].objects)==1
    assert storage.hydrate_cache(first)==value
    assert storage.pack_cache({'error':'missing'},force=True)=={'error':'missing'}


def test_corruption_missing_and_wrong_bucket_fail_closed(backend):
    client,store=backend;ref=store.write({'bars':[]})
    bad=copy.deepcopy(ref);bad[storage.MARKER]['bucket']='other'
    with pytest.raises(ValueError): store.read(bad)
    key=ref[storage.MARKER]['key'];client.objects[key]=gzip.compress(b'{"bars": [1]}')
    with pytest.raises(ValueError): store.read(ref)
    with pytest.raises(ValueError): store.write({'bars':[]})
    del client.objects[key]
    with pytest.raises(KeyError): store.read(ref)


def test_limits_and_ambiguous_snapshot(backend,snapshot,monkeypatch):
    _,store=backend;ref=store.write({'bars':[]})
    bad=copy.deepcopy(ref);bad[storage.MARKER]['raw_bytes']=storage.MAX_RAW+1
    with pytest.raises(ValueError): store.read(bad)
    packed=storage.pack_snapshot(snapshot,force=True)
    with pytest.raises(ValueError): storage.hydrate_snapshot({**packed,'raw_frame':{}})
    monkeypatch.setattr(storage,'MAX_RAW',2)
    with pytest.raises(ValueError): store.write({'bars':[]})


class Cursor:
    def __init__(self,conn): self.conn=conn;self.rowcount=0
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,params=None):
        self.conn.sql.append(sql)
        if sql.startswith('SELECT selection_snapshot'):
            self.rows=[dict(selection_snapshot=copy.deepcopy(self.conn.snapshot),digest='snapshot-hash')]
        elif sql.startswith('SELECT ticker'):
            external="WHERE run_key=%s AND data ?" in sql
            self.rows=[dict(ticker=t,data=copy.deepcopy(v),digest='cache-hash')
                for t,v in sorted(self.conn.cache.items())
                if (storage.MARKER in v)==external and 'error' not in v][:params[-1]]
        elif sql.startswith('UPDATE'):
            self.rowcount=0 if self.conn.concurrent else 1
            if self.rowcount:
                if 'selection_snapshot=' in sql: self.conn.snapshot=params[0].adapted
                else: self.conn.cache[params[2]]=params[0].adapted
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows


class DB:
    def __init__(self,snapshot):
        self.snapshot=copy.deepcopy(snapshot)
        self.cache={'ABC':{'bars':[]},'DEF':{'bars':[{'day':'2026-11-25','close':4}]}}
        self.sql=[];self.commits=0;self.concurrent=False
    def cursor(self,**kwargs): return Cursor(self)
    def rollback(self): pass
    def commit(self): self.commits+=1


def test_inventory_and_copy_do_not_modify_database(backend,snapshot):
    db=DB(snapshot);before=copy.deepcopy(db.cache)
    assert migrate(db,'frozen',limit=1)['cache_rows']==1
    assert not backend[0].objects
    migrate(db,'frozen',mode='copy',limit=1)
    assert db.snapshot==snapshot and db.cache==before and db.commits==0
    assert len(backend[0].objects)==2
    assert not any(sql.startswith('UPDATE') for sql in db.sql)


def test_apply_batches_and_restore_preserve_frozen_data(backend,snapshot):
    db=DB(snapshot);original=copy.deepcopy(db.cache)
    assert migrate(db,'frozen',mode='apply',limit=1)['changed_rows']==2
    assert 'SET TRANSACTION READ WRITE' in db.sql
    assert 'BEGIN READ WRITE' not in db.sql
    assert not any('default_transaction_read_only' in sql for sql in db.sql)
    assert storage.MARKER in db.cache['ABC'] and 'bars' in db.cache['DEF']
    assert migrate(db,'frozen',mode='apply',limit=1)['changed_rows']==1
    assert migrate(db,'frozen',mode='apply',limit=1)['changed_rows']==0
    for _ in range(2): migrate(db,'frozen',mode='restore',limit=1)
    assert db.snapshot==snapshot and db.cache==original
    for sql in db.sql:
        if sql.startswith('UPDATE'):
            assert 'md5(' in sql
            assert not any(t in sql for t in ('result=','config=','updated_at='))


def test_failed_readback_never_updates_database(backend,snapshot):
    db=DB(snapshot);backend[0].fail=True
    with pytest.raises(OSError): migrate(db,'frozen',mode='apply')
    assert not any(sql.startswith('UPDATE') for sql in db.sql)
    assert db.commits==0


def test_concurrent_change_stops_migration(backend,snapshot):
    db=DB(snapshot);db.concurrent=True
    with pytest.raises(ValueError,match='concurrently'): migrate(db,'frozen',mode='apply')
    assert db.commits==0 and db.snapshot==snapshot


def test_bad_modes_and_limits(backend,snapshot):
    for mode,limit in [('delete',10),('apply',0),('apply',501)]:
        with pytest.raises(ValueError): migrate(DB(snapshot),'frozen',mode,limit)


def test_r2_preserves_net_portfolio_result_including_missing_prices(backend):
    from datetime import date
    from analyses.backtest_parameter import evaluate
    sessions=[str(d.date()) for d in pd.bdate_range('2026-11-03',periods=10)]
    plan=dict(selection_date='2026-11-01',decided_at='2026-11-02T06:00:00+00:00',
        sessions=sessions,universe=['A','B'],books={'a_par:a_par_model_v1':['A'],
        'equal_universe':['A','B'],'benchmark':['SPY']})
    inline={t:dict(currency='USD',bars=[dict(day=d,open=100.,close=110.) for d in sessions])
            for t in ['A','SPY']}
    refs={t:storage.pack_cache(v,force=True) for t,v in inline.items()}
    restored={t:storage.hydrate_cache(v) for t,v in refs.items()}
    expected=evaluate([plan],inline,date(2026,11,20))
    assert evaluate([plan],restored,date(2026,11,20))==expected
    assert expected['periods'][0]['allocations']['equal_universe']['invested_budget']==50000


def test_sdk_supports_immutable_put_and_credentials_are_lazy(monkeypatch):
    import boto3
    from botocore.config import Config
    client=boto3.client('s3',region_name='auto',endpoint_url='https://example.invalid',
        aws_access_key_id='test',aws_secret_access_key='test',
        config=Config(request_checksum_calculation='when_required',response_checksum_validation='when_required'))
    assert 'IfNoneMatch' in client.meta.service_model.operation_model('PutObject').input_shape.members
    monkeypatch.setenv('BACKTEST_STORAGE_BACKEND','typo')
    with pytest.raises(ValueError,match='Unknown'):storage.pack_cache({'bars':[]})


def test_parent_copy_obeys_backend_and_reuses_references(backend,monkeypatch):
    class CopyCursor:
        def __init__(self,rows):self.rows=rows;self.commands=[]
        def execute(self,sql,params):self.commands.append((sql,params))
        def fetchall(self):return self.rows
    inline={'bars':[]}
    ref=storage.pack_cache(inline,force=True)
    cur=CopyCursor([])
    storage.copy_cache(cur,'child','parent')
    assert len(cur.commands)==1 and 'SELECT %s,ticker,data' in cur.commands[0][0]
    monkeypatch.setenv('BACKTEST_STORAGE_BACKEND','r2')
    # Both RealDictCursor and a normal cursor are used by callers.
    for rows in [[('A',inline),('B',ref)],
                 [dict(ticker='A',data=inline),dict(ticker='B',data=ref)]]:
        cur=CopyCursor(rows)
        storage.copy_cache(cur,'child','parent')
        assert len(cur.commands)==3
        assert cur.commands[1][1][2].adapted==ref
        assert cur.commands[2][1][2].adapted==ref
