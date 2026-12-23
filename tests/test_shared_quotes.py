"""Quote storage integrity, bounded publication, freshness and real calculators."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
from unittest.mock import patch

from botocore.exceptions import ClientError
import numpy as np
import pandas as pd
import pytest

from common import shared_quotes as quotes
from common.io import download_history
from maintenance.shared_quote_pilot import calculate

NOW=datetime(2026,12,23,12,tzinfo=timezone.utc)
START=NOW-timedelta(minutes=2)


def error(code):return ClientError({'Error':{'Code':str(code)},'ResponseMetadata':{'HTTPStatusCode':code}},'object')


class Objects:
    def __init__(self):self.data={};self.version={};self.fail_key=None
    def get_object(self,Bucket,Key):
        if Key not in self.data:raise error(404)
        return {'Body':io.BytesIO(self.data[Key]),'ETag':str(self.version[Key])}
    def put_object(self,Bucket,Key,Body,IfNoneMatch=None,IfMatch=None):
        if Key==self.fail_key:raise RuntimeError('Synthetic upload failure')
        if IfNoneMatch=='*' and Key in self.data:raise error(412)
        if IfMatch is not None and IfMatch!=str(self.version.get(Key)):raise error(412)
        self.data[Key]=Body;self.version[Key]=self.version.get(Key,0)+1
    def list_objects_v2(self,**kwargs):
        return {'Contents':[{'Key':key} for key in self.data if key.startswith(kwargs['Prefix'])][:1]}


@pytest.fixture
def frame():
    dates=pd.bdate_range(end='2026-12-22',periods=440)
    frames=[]
    for ticker,offset in [('AAA',0),('BBB',20)]:
        close=100+offset+np.arange(len(dates))*.1+np.sin(np.arange(len(dates))/6)
        frames.append(pd.DataFrame(dict(Date=dates,Ticker=ticker,Open=close-.1,High=close+1,
            Low=close-1,Close=close,Volume=np.full(len(dates),1000000,dtype='int64'))))
    return pd.concat(frames,ignore_index=True)[quotes.COLUMNS]


def publish(objects,frame,requested=None):
    store=quotes.Quotes(objects,'bucket')
    key,metrics=store.publish(frame,requested or ['AAA','BBB'],cutoff='2026-12-22',
        started_at=START.isoformat(),completed_at=NOW.isoformat(),
        identity={'GITHUB_SHA':'code','GITHUB_RUN_ID':'42','GITHUB_RUN_ATTEMPT':'1'},universe_hash='a'*64)
    return store,key,metrics


def test_two_actual_calculators_preserve_results_without_provider_access(frame,tmp_path,monkeypatch):
    objects=Objects();store,key,metrics=publish(objects,frame)
    fetched,manifest,reads=store.fetch(key,tmp_path,now=NOW)
    pd.testing.assert_frame_equal(frame,fetched,check_exact=True)
    monkeypatch.setenv('SHARED_QUOTES_PATH',str(tmp_path))
    with patch('yfinance.download',side_effect=AssertionError('No Yahoo access')):
        for consumer in ['bot_00vcp','bot_00mr-eod']:
            monkeypatch.setenv('SHARED_QUOTES_CONSUMER',consumer)
            class Clock(datetime):
                @classmethod
                def now(cls,tz=None):return NOW
            with patch.object(quotes,'datetime',Clock):
                shared=download_history(['AAA','BBB'])
            assert calculate(shared,consumer)==calculate(frame,consumer)
    assert manifest['quality']=='complete'
    assert reads['gets']>0 and metrics['snapshot_bytes']>0
    assert all(k.startswith('market-data/v1/') for k in objects.data)
    assert metrics['reserved_bytes']<256*1024**2


@pytest.mark.parametrize('change',['nan','negative','future','duplicate','foreign','ohlc'])
def test_bad_data_cannot_reserve_or_publish(frame,change):
    if change=='nan':frame.loc[0,'Close']=float('nan')
    elif change=='negative':frame.loc[0,'Volume']=-1
    elif change=='future':frame.loc[0,'Date']=pd.Timestamp('2026-12-24')
    elif change=='duplicate':frame=pd.concat([frame,frame.iloc[:1]],ignore_index=True)
    elif change=='foreign':frame.loc[0,'Ticker']='FOREIGN'
    elif change=='ohlc':frame.loc[0,'High']=1
    objects=Objects()
    with pytest.raises(ValueError):publish(objects,frame)
    assert objects.data=={}


def test_gaps_and_stale_dates_remain_explicit(frame,tmp_path):
    objects=Objects();frame=frame.loc[frame.Date<pd.Timestamp('2026-12-22')]
    store,key,_=publish(objects,frame,['AAA','BBB','MISSING'])
    _,manifest,_=store.fetch(key,tmp_path,now=NOW)
    assert manifest['quality']=='partial' and manifest['missing']==['MISSING']
    assert manifest['stale']=={'AAA':'2026-12-21','BBB':'2026-12-21'}


@pytest.mark.parametrize('hours',[13,24,-1])
def test_stale_cross_day_and_future_reads_are_rejected(frame,tmp_path,hours):
    store,key,_=publish(Objects(),frame)
    with pytest.raises(ValueError):store.fetch(key,tmp_path,now=NOW+timedelta(hours=hours))
    assert not (tmp_path/'manifest.json').exists()


def test_manifest_and_block_digest_rejections(frame,tmp_path):
    objects=Objects();store,key,_=publish(objects,frame)
    manifest=json.loads(objects.data[key]);block=manifest['blocks'][0]['key']
    objects.data[block]+=b'corrupt'
    with pytest.raises(ValueError):store.fetch(key,tmp_path,now=NOW)
    objects.data[key]+=b' '
    with pytest.raises(ValueError,match='digest'):store.fetch(key,tmp_path,now=NOW)


def test_foreign_object_and_oversized_manifest_are_rejected(frame,tmp_path):
    objects=Objects();store,key,_=publish(objects,frame)
    value=json.loads(objects.data[key]);value['blocks'][0]['key']='project/v1/database'
    raw=quotes.canonical(value);bad=quotes.PREFIX+'/manifests/'+quotes.digest(raw)+'.json'
    objects.data[bad]=raw;objects.version[bad]=1
    with pytest.raises(ValueError):store.fetch(bad,tmp_path,now=NOW)
    value['blocks'][0]['key']=json.loads(objects.data[key])['blocks'][0]['key']
    value['blocks'][0]['bytes']=9*1024**2
    raw=quotes.canonical(value);bad=quotes.PREFIX+'/manifests/'+quotes.digest(raw)+'.json'
    objects.data[bad]=raw;objects.version[bad]=1
    with pytest.raises(ValueError):store.fetch(bad,tmp_path,now=NOW)


def test_snapshot_request_contract_rejects_mismatch_and_never_falls_back(frame,tmp_path,monkeypatch):
    store,key,_=publish(Objects(),frame);store.fetch(key,tmp_path,now=NOW)
    for change in [dict(period='5y'),dict(auto_adjust=False),dict(tickers=['FOREIGN']),dict(consumer='other')]:
        args=dict(tickers=['AAA'],period='2y',start=None,end=None,auto_adjust=True,consumer='bot_00vcp',now=NOW)
        args.update(change)
        with pytest.raises(ValueError):quotes.local_history(tmp_path,**args)
    monkeypatch.setenv('SHARED_QUOTES_PATH',str(tmp_path/'missing'))
    monkeypatch.setenv('SHARED_QUOTES_CONSUMER','bot_00vcp')
    with patch('yfinance.download',side_effect=AssertionError('No fallback')):
        with pytest.raises(FileNotFoundError):download_history(['AAA'])


def test_budget_exhaustion_happens_before_any_snapshot_upload(frame,monkeypatch):
    original=quotes.policy;cfg=original()
    sample_bytes=len(quotes.parquet_bytes(frame))
    cfg['max_reserved_bytes']=quotes.MAX_MANIFEST+sample_bytes//2
    monkeypatch.setattr(quotes,'policy',lambda:cfg)
    objects=Objects()
    with pytest.raises(ValueError,match='budget exhausted'):publish(objects,frame)
    assert not objects.data


def test_reservations_idempotent_and_concurrent_conflict_rechecked(frame):
    objects=Objects();store,key,metrics=publish(objects,frame)
    _,key2,metrics2=publish(objects,frame)
    assert key==key2 and metrics['reserved_bytes']==metrics2['reserved_bytes']
    assert json.loads(objects.data[quotes.PREFIX+'/budget.json'])['reservations']
    version=objects.version[quotes.PREFIX+'/budget.json']
    assert version==1


def test_failed_block_upload_keeps_reservation_without_publishing_manifest(frame):
    objects=Objects();objects.fail_key=quotes.PREFIX+'/blocks/'+quotes.digest(quotes.parquet_bytes(frame))+'.parquet'
    with pytest.raises(RuntimeError,match='upload failure'):publish(objects,frame)
    assert quotes.PREFIX+'/budget.json' in objects.data
    assert not any('/manifests/' in k for k in objects.data)


def test_orphans_without_budget_block_new_writes(frame):
    objects=Objects();objects.data[quotes.PREFIX+'/blocks/orphan']=b'old';objects.version[quotes.PREFIX+'/blocks/orphan']=1
    with pytest.raises(ValueError,match='without a budget ledger'):publish(objects,frame)


def test_local_corruption_is_detected(frame,tmp_path):
    store,key,_=publish(Objects(),frame);store.fetch(key,tmp_path,now=NOW)
    (tmp_path/'quotes.parquet').write_bytes(b'broken')
    with pytest.raises(ValueError,match='integrity'):
        quotes.local_history(tmp_path,['AAA'],period='2y',start=None,end=None,
            auto_adjust=True,consumer='bot_00vcp',now=NOW)


def test_concurrent_budget_reservation_cannot_overspend():
    class Racing(Objects):
        def put_object(self,**kwargs):
            if kwargs['Key']==quotes.PREFIX+'/budget.json' and kwargs.get('IfNoneMatch')=='*':
                state={'version':1,'reservations':{str(n)*64:63*1024**2 for n in range(1,5)}}
                super().put_object(Bucket=kwargs['Bucket'],Key=kwargs['Key'],Body=quotes.canonical(state))
                raise error(412)
            return super().put_object(**kwargs)
    objects=Racing();store=quotes.Quotes(objects,'bucket')
    with pytest.raises(ValueError,match='budget exhausted'):store.reserve('a'*64,4*1024**2)
    ledger=json.loads(objects.data[quotes.PREFIX+'/budget.json'])
    assert 'a'*64 not in ledger['reservations']


def test_partial_upload_does_not_replace_previously_published_snapshot(frame,tmp_path):
    objects=Objects();store,key,_=publish(objects,frame)
    original=objects.data[key]
    modified=frame.copy();modified[['Open','High','Low','Close']]+=1
    objects.fail_key=quotes.PREFIX+'/blocks/'+quotes.digest(quotes.parquet_bytes(modified))+'.parquet'
    with pytest.raises(RuntimeError):publish(objects,modified)
    assert objects.data[key]==original
    fetched,_,_=store.fetch(key,tmp_path,now=NOW)
    pd.testing.assert_frame_equal(frame,fetched)


def test_failed_refresh_invalidates_old_local_materialization(frame,tmp_path):
    objects=Objects();store,key,_=publish(objects,frame);store.fetch(key,tmp_path,now=NOW)
    objects.data[key]+=b'bad'
    with pytest.raises(ValueError):store.fetch(key,tmp_path,now=NOW)
    assert not (tmp_path/'manifest.json').exists()


def test_pilot_workflow_is_manual_and_outside_database_writer():
    import yaml
    workflow=yaml.load(Path('.github/workflows/shared_quote_pilot.yml').read_text(),Loader=yaml.BaseLoader)
    assert set(workflow['on'])=={'workflow_dispatch'}
    assert workflow['jobs']['collect']['if']=="github.ref == 'refs/heads/main'"
    assert workflow['jobs']['collect']['concurrency']['group']=='refactor-yahoo-daily'
    assert workflow['jobs']['verify']['strategy']['matrix']['consumer']==['bot_00vcp','bot_00mr-eod']
    assert 'project-r2-writer' not in Path('.github/workflows/shared_quote_pilot.yml').read_text()


def test_collect_then_both_verify_drivers_share_one_collection(frame,tmp_path,monkeypatch):
    from maintenance import shared_quote_pilot as pilot
    from common import io as quote_io
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pilot,'datetime',Clock)
    monkeypatch.setattr(quotes,'datetime',Clock)
    monkeypatch.setenv('GITHUB_REF','refs/heads/main')
    monkeypatch.setenv('GITHUB_OUTPUT',str(tmp_path/'output'))
    monkeypatch.setenv('GITHUB_SHA','code')
    monkeypatch.setenv('GITHUB_RUN_ID','42')
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','1')
    monkeypatch.setattr(quote_io,'bouw_bestandslijst',lambda:['synthetic'])
    monkeypatch.setattr(quote_io,'load_active_tickers_from_file',lambda p:['AAA','BBB'])
    original=quote_io.download_history
    downloader=patch.object(quote_io,'download_history',return_value=frame)
    objects=Objects()
    monkeypatch.setattr(pilot,'storage',lambda:quotes.Quotes(objects,'bucket'))
    with downloader as provider:
        pilot.collect(50)
        assert provider.call_count==1
        assert provider.call_args.kwargs['end']=='2026-12-23'
    key=(tmp_path/'output').read_text().strip().split('=',1)[1]
    for consumer in ['bot_00vcp','bot_00mr-eod']:
        pilot.verify(key,consumer)
        report=json.loads(Path('quote-pilot/verification-'+consumer+'.json').read_text())
        assert report['frame_equal'] and report['calculations_equal']
        assert report['mode']=='shadow_only'
    assert quote_io.download_history is original


@pytest.mark.parametrize('all_bad',[False,True])
def test_collector_quarantines_whole_bad_ticker_and_preserves_diagnostics(frame,tmp_path,monkeypatch,all_bad):
    from maintenance import shared_quote_pilot as pilot
    from common import io as quote_io
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pilot,'datetime',Clock)
    monkeypatch.setenv('GITHUB_REF','refs/heads/main')
    monkeypatch.setenv('GITHUB_OUTPUT',str(tmp_path/'output'))
    monkeypatch.setenv('GITHUB_SHA','code')
    monkeypatch.setenv('GITHUB_RUN_ID','42')
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT','1')
    monkeypatch.setattr(quote_io,'bouw_bestandslijst',lambda:['synthetic'])
    monkeypatch.setattr(quote_io,'load_active_tickers_from_file',lambda p:['AAA','BBB'])
    bad=frame.copy();bad.loc[bad.Ticker=='AAA','High']=1
    if all_bad:bad.loc[bad.Ticker=='BBB','High']=1
    monkeypatch.setattr(quote_io,'download_history',lambda *a,**k:bad)
    objects=Objects();monkeypatch.setattr(pilot,'storage',lambda:quotes.Quotes(objects,'bucket'))
    if all_bad:
        with pytest.raises(ValueError,match='All collected tickers'):pilot.collect(50)
        assert objects.data=={}
    else:
        pilot.collect(50)
        key=(tmp_path/'output').read_text().strip().split('=',1)[1]
        clean,value,_=quotes.Quotes(objects,'bucket').fetch(key,tmp_path/'cache',now=NOW)
        assert set(clean.Ticker)=={'BBB'} and value['missing']==['AAA']
        assert value['quality']=='partial' and set(value['rejected'])=={'AAA'}
        assert value['rejected']['AAA']['removed_rows']==440
    diagnosis=json.loads(Path('quote-pilot/collection_diagnostics.json').read_text())
    assert float(diagnosis['rejected']['AAA']['samples'][0]['High'])==1.0
    assert diagnosis['rule']=='whole_ticker_quarantine_no_older_row_fallback'


@pytest.mark.parametrize('scale',[0.001,1.0,31.74646949768066,1000000.0])
def test_representation_tolerance_is_small_bounded_and_preserves_prices(frame,scale):
    row=frame.iloc[:1].copy()
    row[['Open','High','Low','Close']]=scale
    original=row.copy()
    row['Close']=np.nextafter(scale,np.inf)
    quotes.validate_frame(row,['AAA'],'2026-12-22')
    assert quotes.value_issues(row)[1].sum()==1
    assert row.Close.iloc[0]==np.nextafter(scale,np.inf)  # No rounding/clamping.
    row['Close']=scale+max(1.0,scale)*1e-10
    with pytest.raises(ValueError):quotes.validate_frame(row,['AAA'],'2026-12-22')


def test_observed_false_rejections_pass_but_real_provider_contradictions_do_not(frame):
    examples=[
        (3.9271463038998116,3.981342637742524,3.8937947750091557,3.8937947750091553,False),
        (30.917129778363876,31.74646949768066,30.66639617124725,31.746469497680664,False),
        (15.709732494074526,15.836095773243953,15.447978019714357,15.447978019714355,False),
        (303.84834635416667,300.8498429361979,297.85133951822917,299.850341796875,True),
        (283,295,277,301.79998779296875,True),
        (282,275,272,272,True)]
    for op,hi,lo,cl,invalid in examples:
        row=frame.iloc[:1].copy();row[['Open','High','Low','Close']]=[op,hi,lo,cl]
        bad,rounding=quotes.value_issues(row)
        assert bool(bad.iloc[0]) is invalid
        assert bool(rounding.iloc[0]) is not invalid


def test_tolerance_does_not_accept_missing_or_negative_values(frame):
    for col,value in [('Open',float('nan')),('High',float('inf')),('Volume',-1)]:
        row=frame.iloc[:1].copy();row[col]=value
        bad,rounding=quotes.value_issues(row)
        assert bad.iloc[0] and not rounding.iloc[0]


@pytest.mark.parametrize('direction',[0.0,float('inf')])
@pytest.mark.parametrize('steps',[8,9])
def test_exact_eight_step_boundary(frame,direction,steps):
    row=frame.iloc[:1].copy();row[['Open','High','Low','Close']]=1.0
    close=1.0
    for _ in range(steps):close=np.nextafter(close,direction)
    row['Close']=close
    bad,rounding=quotes.value_issues(row)
    assert bool(bad.iloc[0]) is (steps==9)
    assert bool(rounding.iloc[0]) is (steps==8)
