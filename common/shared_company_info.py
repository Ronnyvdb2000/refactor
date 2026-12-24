"""Bounded, opt-in Yahoo company packages; never combine provider definitions."""
from datetime import datetime, timedelta, timezone
import json
import math
import re
from common.shared_quotes import Quotes, canonical, digest
from botocore.exceptions import ClientError

PREFIX='market-data/v1/company-info'
POINTER=PREFIX+'/latest.json'
MAX_BYTES=2*1024*1024
MAX_TICKERS=4096
MAX_AGE=timedelta(hours=1)
FIELDS=frozenset(('currentPrice','regularMarketPrice','currency','regularMarketTime',
    'bookValue','trailingEps','forwardEps','returnOnEquity','forwardPE','marketCap',
    'numberOfAnalystOpinions','financialCurrency','dividendYield'))


def utc(value):
    result=datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.utcoffset()!=timedelta(0):raise ValueError('Company time must be UTC')
    return result


def symbol(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Z0-9.^=_-]{1,40}',value):
        raise ValueError('Invalid company symbol')
    return value


def package(value):
    if not isinstance(value,dict):raise ValueError('Invalid company package')
    result={k:v for k,v in value.items() if k in FIELDS}
    for key,value in result.items():
        if key in ('currency','financialCurrency'):
            if value is not None and (not isinstance(value,str) or len(value)>12):
                raise ValueError('Invalid company currency')
        elif value is not None and (isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value)):
            raise ValueError('Invalid company numeric field')
    return result


class CompanyInfo:
    def __init__(self,client,bucket,*,clock=lambda:datetime.now(timezone.utc)):
        self.storage=Quotes(client,bucket);self.clock=clock
        self.entries={};self.etag=None;self.loaded=False;self.dirty=False
        self.metrics=dict(hits=0,misses=0,provider_calls=0)

    def load(self):
        now=self.clock()
        try:raw,self.etag=self.storage.get(POINTER,4096)
        except ClientError as error:
            if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode')!=404:raise
            self.loaded=True;return
        pointer=json.loads(raw)
        sha=pointer.get('sha256','')
        if (pointer.get('version')!=1 or not re.fullmatch('[a-f0-9]{64}',sha)
                or pointer.get('key')!=PREFIX+'/objects/'+sha+'.json'):
            raise ValueError('Invalid company pointer')
        raw,_=self.storage.get(pointer['key'],MAX_BYTES)
        if digest(raw)!=sha:raise ValueError('Company object integrity mismatch')
        bundle=json.loads(raw)
        if bundle.get('version')!=1 or bundle.get('provider')!='yahoo' or not isinstance(bundle.get('entries'),dict) or len(bundle['entries'])>MAX_TICKERS:
            raise ValueError('Invalid company bundle')
        for ticker,entry in bundle['entries'].items():
            symbol(ticker)
            observed=utc(entry['retrieved_at'])
            if observed>now:raise ValueError('Future company observation')
            info=package(entry['info'])
            if info!=entry['info']:raise ValueError('Unexpected company fields')
            if now-observed<=MAX_AGE:self.entries[ticker]=entry
        self.loaded=True

    def get(self,ticker,loader):
        symbol(ticker)
        if not self.loaded:self.load()
        now=self.clock();entry=self.entries.get(ticker)
        if entry and timedelta(0)<=now-utc(entry['retrieved_at'])<=MAX_AGE:
            self.metrics['hits']+=1
            return dict(entry['info'])
        self.metrics['misses']+=1;self.metrics['provider_calls']+=1
        from common.yahoo import stop_on_throttle
        with stop_on_throttle():
            info=loader()  # Logged throttling also aborts before any cache write.
        clean=package(info)
        price=clean.get('currentPrice') or clean.get('regularMarketPrice')
        if (clean.get('currency') and isinstance(price,(int,float)) and price>0
                and isinstance(clean.get('regularMarketTime'),(int,float))):
            if ticker not in self.entries and len(self.entries)>=MAX_TICKERS:
                raise ValueError('Company cache ticker budget exhausted')
            self.entries[ticker]=dict(retrieved_at=self.clock().isoformat(),info=clean)
            self.dirty=True
        return clean

    def flush(self):
        if not self.dirty:return
        now=self.clock()
        entries={k:v for k,v in self.entries.items() if timedelta(0)<=now-utc(v['retrieved_at'])<=MAX_AGE}
        raw=canonical(dict(version=1,provider='yahoo',entries=entries))
        if len(raw)>MAX_BYTES:raise ValueError('Company snapshot byte budget exhausted')
        sha=digest(raw);key=PREFIX+'/objects/'+sha+'.json'
        self.storage.reserve(sha,len(raw))  # Same reviewed 256 MiB ledger as quote pilot.
        self.storage.immutable(key,raw)
        reread,_=self.storage.get(key,MAX_BYTES)
        if reread!=raw:raise ValueError('Company readback mismatch')
        self.storage.put(POINTER,canonical(dict(version=1,key=key,sha256=sha)),
                         **({'IfMatch':self.etag} if self.etag else {'IfNoneMatch':'*'}))
        self.dirty=False
        self.loaded=False  # A further use must re-read the winning CAS pointer.
