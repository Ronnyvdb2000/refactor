import copy
import hashlib
import io
import json
import os
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError
from common.backtest_storage import R2Store
from common import research_r2 as research


class S3:
    def __init__(self):self.data={};self.fail=False
    def put_object(self,Bucket,Key,Body,IfMatch=None,IfNoneMatch=None,**kwargs):
        if self.fail:raise OSError('storage unavailable')
        old=self.data.get(Key)
        if (IfNoneMatch=='*' and old) or (IfMatch and (not old or old[1]!=IfMatch)):
            raise ClientError({'Error':{'Code':'PreconditionFailed'},'ResponseMetadata':{'HTTPStatusCode':412}},'PutObject')
        self.data[Key]=(Body,'"'+hashlib.sha256(Body).hexdigest()+'"')
    def get_object(self,Bucket,Key):
        body,etag=self.data[Key]
        return dict(Body=io.BytesIO(body),ETag=etag)


@pytest.fixture
def head():return research.Head(R2Store(S3(),'private-test-bucket'))


def test_atomic_head_rejects_stale_writer(head):
    state=dict(version=1,base={'test':1},events=[])
    etag=head.write(state)
    new={**state,'events':[{'a':1}]}
    new_etag=head.write(new,etag)
    with pytest.raises(ClientError):head.write({**state,'events':[{'a':2}]},etag)
    assert head.read()==(new,new_etag)


def test_head_reconciles_lost_acknowledgement(head,monkeypatch):
    original=head.objects.client.put_object
    def lost(*args,**kwargs):original(*args,**kwargs);raise OSError('ack lost')
    monkeypatch.setattr(head.objects.client,'put_object',lost)
    value=dict(version=1,base={},events=[])
    etag=head.write(value)
    assert head.read()==(value,etag)


def test_local_database_guard_rejects_production(monkeypatch):
    monkeypatch.setenv('LOCAL_BACKTEST_DB_URL','postgresql://user:pass@production.example/postgres')
    with pytest.raises(ValueError,match='isolated'):research.local_connection()


def test_router_never_sends_research_sql_to_source():
    owner=MagicMock();owner.local.cursor.return_value=MagicMock();owner.source.return_value.cursor.return_value=MagicMock()
    with research.ResearchCursor(owner) as cur:
        cur.execute('SELECT * FROM public.research_backtests')
        cur.execute('SELECT pg_try_advisory_lock(741206,42)')
        cur.execute('SELECT * FROM public.sel_par')
    assert owner.local.cursor.return_value.execute.call_count==2
    owner.source.return_value.cursor.return_value.execute.assert_called_once_with('SELECT * FROM public.sel_par',None)


@pytest.fixture
def native(monkeypatch):
    if not os.getenv('LOCAL_BACKTEST_DB_URL'):pytest.skip('Dedicated disposable PostgreSQL service required')
    conn=research.local_connection();research.initialize_schema(conn)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO public.research_backtests(run_key,source_sha,config,selection_snapshot,status,result) "
            "VALUES('native','sha','{\"horizon\":10}',%s::jsonb,'pending_final_period','{}')",
            ('{"raw_frame":{"precise":0.123456789012345678901234567890,"unicode":"é中"},"metadata":{},"plans":[]}',))
        cur.execute("INSERT INTO public.research_backtest_cache(run_key,ticker,data) VALUES('native','A','{\"bars\":[]}')")
        cur.execute("INSERT INTO public.research_backtest_notices(run_key,message_hash,message,status) VALUES('native',%s,'saved','sent')",('a'*64,))
    conn.commit()
    yield conn
    conn.close()


def seed(native,head):
    base,manifest=research.export_base(native,head.objects);native.commit()
    state=dict(version=1,base=base,events=[]);etag=head.write(state)
    return state,etag,manifest


def test_native_restore_preserves_every_row_and_decimal(native,head):
    state,_,manifest=seed(native,head)
    assert manifest['tables']['research_backtests']['rows']==1
    research.restore(native,state,head.objects)
    for table in research.TABLES:
        assert research.fingerprint(native,table)=={k:manifest['tables'][table][k] for k in ('rows','sha256')}
        native.commit()
    with native.cursor() as cur:
        cur.execute("SELECT selection_snapshot->'raw_frame'->>'precise' FROM public.research_backtests")
        assert cur.fetchone()[0]=='0.123456789012345678901234567890'
    native.rollback()


def connected(native,head,monkeypatch):
    seed(native,head)
    monkeypatch.setattr(research,'Head',lambda:head)
    return research.ResearchConnection('unused://source-not-opened')


def test_commits_are_durable_before_external_effects(native,head,monkeypatch):
    conn=connected(native,head,monkeypatch)
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE public.research_backtest_notices SET status='claimed' WHERE run_key='native'")
        conn.commit()
        assert len(head.read()[0]['events'])==1
        conn.close()
        # A fresh working database must replay the durable outbox claim.
        research.initialize_schema(native)
        conn=research.ResearchConnection('unused://source-not-opened')
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM public.research_backtest_notices WHERE run_key='native'")
            assert cur.fetchone()[0]=='claimed'
        assert conn.remote is None
    finally:conn.close()


def test_rollback_has_no_r2_event(native,head,monkeypatch):
    conn=connected(native,head,monkeypatch)
    try:
        with conn.cursor() as cur:cur.execute("UPDATE public.research_backtests SET status='error'")
        conn.rollback();conn.commit()
        assert head.read()[0]['events']==[]
    finally:conn.close()


def test_storage_failure_blocks_claim_and_future_commits(native,head,monkeypatch):
    conn=connected(native,head,monkeypatch)
    try:
        with conn.cursor() as cur:cur.execute("UPDATE public.research_backtest_notices SET status='claimed'")
        head.objects.client.fail=True
        with pytest.raises(OSError):conn.commit()
        with pytest.raises(RuntimeError,match='discarded'):conn.commit()
        assert head.read()[0]['events']==[]
    finally:conn.close()


def test_bulk_cache_copy_replays_with_native_foreign_keys(native,head,monkeypatch):
    conn=connected(native,head,monkeypatch)
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO public.research_backtests(run_key,config,selection_snapshot) VALUES('child','{}','{}')")
            cur.execute("INSERT INTO public.research_backtest_cache SELECT 'child',ticker,data,recorded_at FROM public.research_backtest_cache WHERE run_key='native'")
            cur.execute("UPDATE public.research_backtests SET result='{\"net\":1.25}' WHERE run_key='native'")
        conn.commit();conn.close()
        research.initialize_schema(native)
        conn=research.ResearchConnection('unused://source-not-opened')
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM public.research_backtest_cache WHERE run_key='child'")
            assert cur.fetchone()[0]==1
            cur.execute("SELECT result->>'net' FROM public.research_backtests WHERE run_key='native'")
            assert cur.fetchone()[0]=='1.25'
    finally:conn.close()


def test_source_connection_is_always_read_only(monkeypatch):
    remote=MagicMock()
    monkeypatch.setattr(research.psycopg2,'connect',lambda *a,**k:remote)
    conn=object.__new__(research.ResearchConnection)
    conn.remote=None;conn.dsn='source';conn.kwargs={}
    assert conn.source() is remote
    remote.set_session.assert_called_once_with(readonly=True)


def test_native_failed_compare_and_swap_does_not_publish_changes(native,head,monkeypatch):
    conn=connected(native,head,monkeypatch)
    try:
        state,etag=head.read()
        other={**state,'writer':'other'}
        head.write(other,etag)
        with conn.cursor() as cur:cur.execute("UPDATE public.research_backtests SET result='{\"changed\":true}'")
        with pytest.raises(ClientError):conn.commit()
        assert conn.poisoned
        assert head.read()[0]==other
    finally:conn.close()


def test_canonical_record_preserves_precision_and_ignores_only_json_representation():
    first='{"n":0.123456789012345678901234567890,"a":1.000,"text":"é"}'
    same='{"text":"\\u00e9", "a":1, "n":0.12345678901234567890123456789}'
    different='{"n":0.123456789012345678901234567891,"a":1,"text":"é"}'
    assert research.canonical_record(first)==research.canonical_record(same)
    assert research.canonical_record(first)!=research.canonical_record(different)


def test_snapshot_fingerprint_never_accumulates_all_large_rows(monkeypatch):
    calls=[]
    def rows(conn,table,batch=500):calls.append((table,batch));return iter([])
    monkeypatch.setattr(research,'row_stream',rows)
    research.fingerprint(None,'research_backtests')
    research.fingerprint(None,'research_backtest_cache')
    assert calls==[('research_backtests',1),('research_backtest_cache',500)]


def test_workflow_proof_accepts_the_existing_frozen_cached_runs(native):
    from maintenance.research_r2_smoke import select_source
    from psycopg2.extras import RealDictCursor
    with native.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("UPDATE public.research_backtests SET config='{\"mode\":\"historical_cached_replay\",\"horizon\":10}'")
        row=select_source(cur)
        assert row['run_key']=='native' and row['status']=='pending_final_period'
    native.rollback()
