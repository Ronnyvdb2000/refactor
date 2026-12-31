"""Immutable Parquet quote snapshots, outside the project database namespace."""
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import time

import numpy as np
import pandas as pd
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[1]
PREFIX = 'market-data/v1'
MAX_MANIFEST = 1024 * 1024
COLUMNS = ['Date','Ticker','Open','High','Low','Close','Volume']
CONSUMERS = ('bot_00vcp','bot_00mr-eod','bot_00db','bot_00supervar-na','bot_00xxxV2','bot_00ms','bot_00cs','bot_00dm','bot_01cointegr','bot_01marktsent','bot_01beurssign','bot_01volhunter','bot_00oshaughnessy')
QUOTE_ONLY_CONSUMERS = ('bot_00cs','bot_00dm')


class QuoteSnapshotExpired(ValueError):
    """A structurally valid snapshot has expired; it must never be consumed."""
    def __init__(self, manifest):
        super().__init__('Quote snapshot is stale/future or belongs to another day')
        self.manifest = manifest


def verification_scope(consumer):
    if consumer not in CONSUMERS:raise ValueError('Unsupported quote consumer')
    if consumer in QUOTE_ONLY_CONSUMERS:return 'quote_input_only'
    if consumer in ('bot_01marktsent','bot_01beurssign'):return 'technical_only'
    if consumer=='bot_00oshaughnessy':return 'momentum_only'
    return 'calculator'


def policy():
    value=json.loads((ROOT/'config/shared_quotes.json').read_text())
    from common.provider_universe import live_symbols
    if (value['version']!=1 or value['prefix']!=PREFIX
            or value['activation'] not in ('manual_shadow_pilot','limited_live_subset')
            or (value['activation']=='limited_live_subset' and value.get('live_subset_tickers')!=sorted(live_symbols()))
            or not 1<=value['max_snapshot_bytes']<=64*1024**2
            or not value['max_snapshot_bytes']<=value['max_reserved_bytes']<=256*1024**2
            or not 1<=value['max_block_bytes']<=8*1024**2
            or not 1<=value['block_tickers']<=100
            or not 1<=value['max_rows']<=2000000
            or not 1<=value['max_age_hours']<=12
            or set(value['enabled_consumers'])!=set(CONSUMERS)):
        raise ValueError('Invalid reviewed quote policy')
    return value


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def digest(raw):return hashlib.sha256(raw).hexdigest()


def moment(value):
    result=datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.utcoffset()!=timedelta(0):raise ValueError('Quote timestamps must be UTC')
    return result


def value_issues(frame):
    """Allow at most eight float64 steps of representation error; never alter prices."""
    prices=frame[['Open','High','Low','Close']].to_numpy(dtype=np.float64)
    volume=frame.Volume.to_numpy(dtype=np.float64)
    with np.errstate(invalid='ignore',over='ignore'):
        scale=np.maximum(1.0,np.max(np.abs(prices),axis=1))
        tolerance=8.0*(scale-np.nextafter(scale,0.0))
        high_gap=np.max(prices[:,[0,2,3]],axis=1)-prices[:,1]
        low_gap=prices[:,2]-np.min(prices[:,[0,1,3]],axis=1)
        strict=(high_gap>0)|(low_gap>0)
        bad=(~np.isfinite(prices).all(axis=1)|~np.isfinite(volume)
             |(prices<=0).any(axis=1)|(volume<0)
             |(high_gap>tolerance)|(low_gap>tolerance))
    return pd.Series(bad,index=frame.index),pd.Series(strict & ~bad,index=frame.index)


def validate_frame(frame, requested, cutoff, *, max_rows=None):
    if not set(COLUMNS)<=set(frame.columns) or len(frame)>(max_rows or policy()['max_rows']):
        raise ValueError('Invalid quote columns/row limit')
    if list(frame.columns)!=COLUMNS:raise ValueError('Unexpected quote schema')
    if not pd.api.types.is_datetime64_any_dtype(frame.Date) or frame.Date.dt.tz is not None:
        raise ValueError('Quote dates must be naive exchange-session dates')
    if (frame.Date.isna().any() or (frame.Date!=frame.Date.dt.normalize()).any()
            or (frame.Date>pd.Timestamp(cutoff)).any()
            or frame.duplicated(['Ticker','Date']).any()
            or not set(frame.Ticker)<=set(requested)):
        raise ValueError('Invalid quote sessions/tickers/duplicates')
    start=pd.Timestamp(cutoff)+pd.Timedelta(days=1)-pd.DateOffset(years=2)
    if (frame.Date<start).any():raise ValueError('Quote history exceeds requested window')
    for name in ['Open','High','Low','Close','Volume']:
        if not pd.api.types.is_numeric_dtype(frame[name]) or not np.isfinite(frame[name]).all():
            raise ValueError('Missing/nonfinite quote values')
    if value_issues(frame)[0].any():
        raise ValueError('Invalid OHLC/volume')
    return frame


def empty_frame():
    return pd.DataFrame({name:pd.Series(dtype=('datetime64[ns]' if name=='Date' else 'object' if name=='Ticker' else 'float64')) for name in COLUMNS})


def parquet_bytes(frame):
    import pyarrow as pa
    import pyarrow.parquet as pq
    buffer=io.BytesIO()
    pq.write_table(pa.Table.from_pandas(frame,preserve_index=False),buffer,
                   compression='zstd',version='2.6')
    return buffer.getvalue()


def parquet_frame(raw):
    import pyarrow.parquet as pq
    file=pq.ParquetFile(io.BytesIO(raw))
    if file.metadata.num_rows>policy()['max_rows']:
        raise ValueError('Parquet declared rows exceed limit')
    return file.read().to_pandas()


class Quotes:
    def __init__(self, client, bucket):
        self.client,self.bucket=client,bucket
        self.metrics=dict(gets=0,puts=0,lists=0,bytes_read=0,bytes_written=0)

    def get(self,key,limit):
        if not key.startswith(PREFIX+'/'):raise ValueError('Foreign quote key')
        response=self.client.get_object(Bucket=self.bucket,Key=key)
        self.metrics['gets']+=1
        body=response['Body']
        try:raw=body.read(limit+1)
        finally:body.close()
        if len(raw)>limit:raise ValueError('Quote object exceeds byte limit')
        self.metrics['bytes_read']+=len(raw)
        return raw,response.get('ETag')

    def put(self,key,raw,**condition):
        self.client.put_object(Bucket=self.bucket,Key=key,Body=raw,**condition)
        self.metrics['puts']+=1;self.metrics['bytes_written']+=len(raw)

    def immutable(self,key,raw):
        try:self.put(key,raw,IfNoneMatch='*')
        except ClientError as error:
            if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode')!=412:raise
        actual,_=self.get(key,len(raw))
        if actual!=raw:raise ValueError('Immutable quote readback differs')

    def reserve(self, ident, size):
        """CAS reservations include failed/uncertain uploads; never free silently."""
        cfg=policy();key=PREFIX+'/budget.json'
        if not re.fullmatch('[a-f0-9]{64}',ident) or not 0<size<=cfg['max_snapshot_bytes']:
            raise ValueError('Invalid snapshot reservation')
        for attempt in range(5):
            try:
                raw,etag=self.get(key,MAX_MANIFEST);state=json.loads(raw)
            except ClientError as error:
                if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode')!=404:raise
                self.metrics['lists']+=1
                existing=self.client.list_objects_v2(Bucket=self.bucket,Prefix=PREFIX+'/',MaxKeys=1)
                if existing.get('Contents'):raise ValueError('Quote objects exist without a budget ledger')
                state={'version':1,'reservations':{}};etag=None
            reservations=state.get('reservations')
            if (state.get('version')!=1 or not isinstance(reservations,dict)
                    or len(reservations)>1000
                    or any(not re.fullmatch('[a-f0-9]{64}',k) or type(v) is not int or v<=0
                           for k,v in reservations.items())):
                raise ValueError('Invalid quote budget ledger')
            if ident in reservations:
                if reservations[ident]!=size:raise ValueError('Reservation identity conflict')
                return sum(reservations.values())
            # Keep 1 MiB for the ledger itself. Reservations are never auto-deleted.
            if sum(reservations.values())+size+MAX_MANIFEST>cfg['max_reserved_bytes']:
                raise ValueError('Quote storage budget exhausted; no upload')
            reservations[ident]=size
            try:
                self.put(key,canonical(state),**({'IfMatch':etag} if etag else {'IfNoneMatch':'*'}))
                return sum(reservations.values())
            except ClientError as error:
                if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode') not in (409,412):raise
        raise RuntimeError('Quote budget concurrently changed; no upload')

    def publish(self,frame,requested,*,cutoff,started_at,completed_at,identity,universe_hash,rejected=None,provider_sources=None):
        cfg=policy();requested=sorted(set(requested))
        if (not requested or len(requested)>5000
                or any(not isinstance(t,str) or not t or len(t)>80 for t in requested)):
            raise ValueError('Invalid quote universe')
        started,completed=moment(started_at),moment(completed_at)
        routed=provider_sources is not None
        expected=str(completed.date()-timedelta(days=1))
        if routed:
            from common.provider_quotes import expected_cutoff,validate_sources
            validate_sources(provider_sources,set(frame.Ticker),requested)
            expected=expected_cutoff(completed.date(),requested)
        if (started>completed or started.date()!=completed.date()
                or expected!=str(cutoff)):
            raise ValueError('Collection must finish on one UTC day for yesterday cutoff')
        validate_frame(frame,requested,cutoff)
        frame=frame.sort_values(['Ticker','Date']).reset_index(drop=True)
        present=sorted(set(frame.Ticker));missing=sorted(set(requested)-set(present))
        rejected=rejected or {}
        if not set(rejected)<=set(missing):raise ValueError('Rejected tickers cannot have quote rows')
        if not present and not routed:raise ValueError('No valid quotes to publish')
        if routed:
            from common.provider_quotes import validate_history
            for ticker,group in frame.groupby('Ticker'):
                validate_history(ticker,group,cutoff)
        blocks=[];payloads=[]
        for offset in range(0,len(present),cfg['block_tickers']):
            members=present[offset:offset+cfg['block_tickers']]
            part=frame[frame.Ticker.isin(members)].reset_index(drop=True)
            raw=parquet_bytes(part)
            if len(raw)>cfg['max_block_bytes']:raise ValueError('Quote block exceeds budget')
            spec=dict(key=PREFIX+'/blocks/'+digest(raw)+'.parquet',sha256=digest(raw),
                      bytes=len(raw),rows=len(part),tickers=members)
            blocks.append(spec);payloads.append(raw)
        stale={ticker:str(group.Date.max().date()) for ticker,group in frame.groupby('Ticker')
               if group.Date.max().date().isoformat()!=str(cutoff)}
        value=dict(version=1,provider='yahoo',interval='1d',period='2y',auto_adjust=True,
            repair=False,cutoff=str(cutoff),started_at=started_at,available_at=completed_at,
            identity=identity,universe_hash=universe_hash,requested=requested,missing=missing,rejected=rejected,
            stale=stale,quality='partial' if missing or stale else 'complete',
            rows=len(frame),blocks=blocks,rounding_rows=int(value_issues(frame)[1].sum()),
            value_policy='float64_8ulp_v1')
        if routed:
            value.update(version=2,provider='routed',provider_sources=provider_sources,
                routing_policy='free_first_us_v1')
        raw=canonical(value);ident=digest(raw)
        if len(raw)>MAX_MANIFEST:raise ValueError('Quote manifest exceeds limit')
        reserved=self.reserve(ident,sum(len(x) for x in payloads)+len(raw))
        for block,data in zip(blocks,payloads):self.immutable(block['key'],data)
        key=PREFIX+'/manifests/'+ident+'.json'
        self.immutable(key,raw)  # Published only after every block was verified.
        return key,dict(self.metrics,reserved_bytes=reserved,snapshot_bytes=sum(map(len,payloads))+len(raw),
                        rows=len(frame),requested=len(requested),missing=len(missing),stale=len(stale),
                        rounding_rows=value['rounding_rows'])

    def fetch(self,key,folder,*,now=None):
        now=now or datetime.now(timezone.utc);cfg=policy()
        if not re.fullmatch(PREFIX+r'/manifests/[a-f0-9]{64}\.json',key):
            raise ValueError('An exact immutable quote manifest is required')
        folder=Path(folder)
        (folder/'manifest.json').unlink(missing_ok=True)
        raw,_=self.get(key,MAX_MANIFEST)
        if digest(raw)!=key.rsplit('/',1)[1][:-5]:raise ValueError('Manifest digest mismatch')
        value=json.loads(raw)
        expired=None
        try:
            validate_manifest(value,now)
        except QuoteSnapshotExpired as error:
            # Verify blocks as well before classifying a package as expired.
            # Corrupt objects must not be hidden by workflow fallback.
            expired=error
        frames=[];total=0
        for block in value['blocks']:
            data,_=self.get(block['key'],block['bytes']);total+=len(data)
            if len(data)!=block['bytes'] or digest(data)!=block['sha256']:
                raise ValueError('Quote block integrity mismatch')
            part=parquet_frame(data)
            if len(part)!=block['rows'] or sorted(set(part.Ticker))!=block['tickers']:
                raise ValueError('Quote block coverage mismatch')
            frames.append(part)
        frame=(pd.concat(frames,ignore_index=True).sort_values(['Ticker','Date']).reset_index(drop=True) if frames else empty_frame())
        validate_frame(frame,value['requested'],value['cutoff'])
        stale={t:str(g.Date.max().date()) for t,g in frame.groupby('Ticker')
               if g.Date.max().date().isoformat()!=value['cutoff']}
        if (len(frame)!=value['rows'] or sorted(set(value['requested'])-set(frame.Ticker))!=value['missing']
                or stale!=value['stale']
                or (value.get('value_policy')=='float64_8ulp_v1'
                    and value['rounding_rows']!=int(value_issues(frame)[1].sum()))):
            raise ValueError('Quote manifest coverage mismatch')
        if value['version']==2:
            from common.provider_quotes import validate_history
            for ticker,group in frame.groupby('Ticker'):
                validate_history(ticker,group,value['cutoff'])
        if expired is not None:
            raise expired
        folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
        # A local materialization can only be used after full validation.
        (folder/'manifest.json').unlink(missing_ok=True)
        frame.to_parquet(folder/'quotes.parquet',index=False,compression='zstd')
        (folder/'manifest.json').write_bytes(raw)
        (folder/'manifest.sha256').write_text(digest(raw))
        (folder/'quotes.sha256').write_text(digest((folder/'quotes.parquet').read_bytes()))
        return frame,value,dict(self.metrics,snapshot_bytes=total+len(raw))


def validate_manifest(value,now):
    cfg=policy()
    routed=value.get('version')==2
    if routed:
        from common.provider_quotes import validate_sources
        present=[t for b in value['blocks'] for t in b['tickers']]
        validate_sources(value.get('provider_sources'),present,value['requested'])
        if value.get('routing_policy')!='free_first_us_v1':raise ValueError('Unreviewed quote routing policy')
    valid_provider=(value.get('version')==1 and value.get('provider')=='yahoo') or (routed and value.get('provider')=='routed')
    if (not valid_provider or value['interval']!='1d'
            or value['period']!='2y' or value['auto_adjust'] is not True or value['repair'] is not False
            or not isinstance(value['identity'],dict) or not value['identity'].get('GITHUB_SHA')
            or not re.fullmatch('[a-f0-9]{64}',value['universe_hash'])
            or value['requested']!=sorted(set(value['requested'])) or not value['requested']
            or not (0 if routed else 1)<=len(value['blocks'])<=100
            or type(value['rows']) is not int or not (0 if routed else 1)<=value['rows']<=cfg['max_rows']):
        raise ValueError('Invalid quote manifest contract')
    if (value.get('value_policy','strict_v0') not in ('strict_v0','float64_8ulp_v1')
            or type(value.get('rounding_rows',0)) is not int
            or not 0<=value.get('rounding_rows',0)<=value['rows']):
        raise ValueError('Invalid quote value policy/count')
    started,available=moment(value['started_at']),moment(value['available_at'])
    expected=str(now.date()-timedelta(days=1))
    if routed:
        from common.provider_quotes import expected_cutoff
        expected=expected_cutoff(now.date(),value['requested'])
    seen=set();total=0
    for b in value['blocks']:
        if (not re.fullmatch(PREFIX+r'/blocks/[a-f0-9]{64}\.parquet',b['key'])
                or b['key']!=PREFIX+'/blocks/'+b['sha256']+'.parquet'
                or type(b['bytes']) is not int or not 0<b['bytes']<=cfg['max_block_bytes']
                or type(b['rows']) is not int or not 0<b['rows']<=cfg['max_rows']
                or not b['tickers'] or b['tickers']!=sorted(set(b['tickers']))
                or not set(b['tickers'])<=set(value['requested']) or seen.intersection(b['tickers'])):
            raise ValueError('Invalid quote block reference')
        seen.update(b['tickers']);total+=b['bytes']
    if sum(b['rows'] for b in value['blocks'])!=value['rows']:
        raise ValueError('Quote manifest row accounting differs')
    if total+len(canonical(value))>cfg['max_snapshot_bytes']:
        raise ValueError('Quote snapshot exceeds budget')
    if not isinstance(value.get('rejected',{}),dict) or not set(value.get('rejected',{}))<=set(value['missing']):
        raise ValueError('Invalid rejected quote coverage')
    if (sorted(set(value['requested'])-seen)!=value['missing']
            or not set(value['stale'])<=seen
            or value['quality']!=('partial' if value['missing'] or value['stale'] else 'complete')):
        raise ValueError('Invalid quote quality/coverage')
    # Keep corruption/future input distinct from an otherwise valid package
    # expiring in a workflow queue. Low-level readers reject both unchanged.
    cutoff = datetime.strptime(value['cutoff'], '%Y-%m-%d').date().isoformat()
    if (cutoff != value['cutoff'] or not started<=available<=now or started.date()!=available.date()
            or cutoff > expected):
        raise ValueError('Quote snapshot is stale/future or belongs to another day')
    if (available.date()!=now.date()
            or now-available>timedelta(hours=cfg['max_age_hours']) or cutoff!=expected):
        raise QuoteSnapshotExpired(value)


def local_history(folder,tickers,*,period,start,end,auto_adjust,consumer,now=None):
    """Opt-in pilot readers fail closed; never silently download from Yahoo."""
    if consumer not in policy()['enabled_consumers'] or period!='2y' or start or end or auto_adjust is not True:
        raise ValueError('Quote snapshot does not match consumer request')
    path=Path(folder);raw_manifest=(path/'manifest.json').read_bytes()
    if digest(raw_manifest)!=(path/'manifest.sha256').read_text():raise ValueError('Local manifest integrity mismatch')
    value=json.loads(raw_manifest)
    validate_manifest(value,now or datetime.now(timezone.utc))
    if not set(tickers)<=set(value['requested']):raise ValueError('Ticker absent from quote universe')
    raw=(path/'quotes.parquet').read_bytes()
    if digest(raw)!=(path/'quotes.sha256').read_text():raise ValueError('Local quote integrity mismatch')
    frame=parquet_frame(raw)
    validate_frame(frame,value['requested'],value['cutoff'])
    return frame[frame.Ticker.isin(tickers)].copy().reset_index(drop=True)
