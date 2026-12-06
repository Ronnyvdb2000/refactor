"""Run-scoped, checksummed Yahoo inputs; bounded retries without publishing files."""
from contextlib import contextmanager
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import time

import pandas as pd

from common.yahoo import YahooRateLimited,YahooInputCacheInvalid,stop_on_throttle
from research import filter_ab as ab


class Resume:
    def __init__(self,root,*,identity,files,backend):
        self.root=Path(root);self.backend=backend
        self.hits=self.downloads=0
        self.root.mkdir(parents=True,exist_ok=True)
        manifest=self.root/'resume.json'
        if manifest.exists():
            self.state=self.read(manifest)
            if self.state['identity']!=identity or set(self.state['files'])!=set(files):
                raise ValueError('MRA resume source/run/protocol differs')
            started=datetime.fromisoformat(self.state['started_at'])
            now=datetime.now(timezone.utc)
            if not 0<=(now-started).total_seconds()<=86400 or now.date()!=started.date():
                raise ValueError('MRA resume expired; start a new source-day run')
        else:
            baseline={name:Path('data',name).read_text() if Path('data',name).exists() else None for name in sorted(files)}
            self.state=dict(identity=identity,files=baseline,started_at=datetime.now(timezone.utc).isoformat())
            self.write(manifest,self.state)
        # Never age the active master twice after a stopped preparation.
        for name,value in self.state['files'].items():
            target=Path('data',name)
            if value is None:
                target.unlink(missing_ok=True)
            else:
                target.parent.mkdir(exist_ok=True)
                target.write_text(value)

    @staticmethod
    def write(path,value):
        raw=json.dumps(ab.clean(value),sort_keys=True,allow_nan=False).encode()
        envelope=dict(sha256=hashlib.sha256(raw).hexdigest(),value=json.loads(raw))
        # Each worker owns a distinct request key. Replace only complete JSON.
        path.parent.mkdir(parents=True,exist_ok=True)
        temp=path.with_suffix('.tmp')
        temp.write_text(json.dumps(envelope,sort_keys=True,allow_nan=False))
        temp.replace(path)

    @staticmethod
    def read(path):
        try:
            envelope=json.loads(path.read_text());value=envelope['value']
            raw=json.dumps(value,sort_keys=True,allow_nan=False).encode()
            if hashlib.sha256(raw).hexdigest()!=envelope['sha256']:
                raise ValueError()
            return value
        except (ValueError,TypeError,KeyError):
            raise YahooInputCacheInvalid('MRA resume checksum differs') from None

    def cached(self,kind,key,fetch):
        raw=json.dumps([kind,key],sort_keys=True).encode()
        path=self.root/'inputs'/(hashlib.sha256(raw).hexdigest()+'.json')
        if path.exists():
            self.hits+=1
            return self.read(path)
        with stop_on_throttle():
            value=fetch()
        # No error, partial 429 response or exception is ever stored as success.
        self.write(path,value)
        self.downloads+=1
        return value

    def Ticker(self,ticker):
        cache=self
        class CachedTicker:
            @property
            def info(self):
                return cache.cached('info',ticker,lambda:cache.backend.Ticker(ticker).info)
            @property
            def fast_info(self):
                value=cache.cached('fast_info',ticker,lambda:dict(last_price=cache.backend.Ticker(ticker).fast_info.last_price))
                return SimpleNamespace(**value)
        return CachedTicker()

    def download(self,tickers,**kwargs):
        def fetch():
            frame=self.backend.download(tickers,**kwargs)
            # Keep MultiIndex layout and binary-float round trips without pickle.
            clean=frame.replace([float('inf'),float('-inf')],float('nan')).astype(object)
            clean=clean.where(pd.notna(clean),None)
            return dict(index=[i.isoformat() for i in frame.index],data=clean.values.tolist(),
                        columns=list(frame.columns),names=list(frame.columns.names),multi=isinstance(frame.columns,pd.MultiIndex))
        value=self.cached('ohlcv',[tickers,kwargs],fetch)
        columns=pd.MultiIndex.from_tuples([tuple(c) for c in value['columns']],names=value['names']) if value['multi'] else pd.Index(value['columns'],name=value['names'][0])
        return pd.DataFrame(value['data'],index=pd.to_datetime(value['index']),columns=columns)



def retry_prepare(root,*,prepare,files,protocol,backend,provider_session,pauses=(60,180,600),sleep=time.sleep):
    import os
    identity=dict(version=1,sha=os.environ['GITHUB_SHA'],run_id=os.environ['GITHUB_RUN_ID'],protocol=protocol)
    for attempt in range(len(pauses)+1):
        cache=Resume('mra-resume',identity=identity,files=files,backend=backend)
        try:
            with provider_session(cache):
                return prepare(root,progress=cache,workers=2 if attempt==0 else 1)
        except YahooRateLimited:
            print('::warning::Yahoo beperkt aanvragen; voortgang bewaard, geen filterbestanden vrijgegeven',flush=True)
            if attempt==len(pauses):
                raise
            delay=pauses[attempt]
            print(f'MRA hervat na {delay} seconden; herpoging {attempt+1}/{len(pauses)}; cache hits={cache.hits}',flush=True)
            sleep(delay)
