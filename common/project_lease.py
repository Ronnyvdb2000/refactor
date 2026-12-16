"""Conditional R2 writer lease; head fencing is also required before restoring."""
import json
import re
import time
from functools import wraps
from threading import RLock,Event,Thread
from uuid import uuid4

from botocore.exceptions import ClientError
from common.backtest_storage import canonical

KEY = 'project/v1/writer-lease.json'


class LeaseLost(BaseException):
    """Fatal: this runner no longer owns the mutable project database."""


class LeaseBusy(LeaseLost):
    """An unexpired owner still holds the lease; acquisition may be retried."""


def synchronized(method):
    @wraps(method)
    def locked(self,*args,**kwargs):
        if self._invalidated.is_set():
            raise LeaseLost('Project writer was permanently invalidated')
        with self._lock:
            if self._invalidated.is_set():
                raise LeaseLost('Project writer was permanently invalidated')
            return method(self,*args,**kwargs)
    return locked


class Lease:
    def __init__(self, objects, *, ttl=900, clock=time.time, purpose="writer"):
        if type(ttl) is not int or not 60 <= ttl <= 3600:
            raise ValueError('Writer lease TTL must be 60..3600 seconds')
        namespace = objects.prefix.removesuffix('/transactions')
        if (not objects.prefix.endswith('/transactions')
                or not re.fullmatch(r'project/v1(?:/probes/[0-9]+)?',namespace)):
            raise ValueError('Invalid project lease namespace')
        if purpose not in ('writer','maintenance') or (purpose == 'maintenance' and namespace != 'project/v1'):
            raise ValueError('Invalid project lease purpose')
        self.key = namespace+'/'+purpose+'-lease.json'
        self.objects, self.ttl, self.clock = objects, ttl, clock
        self.owner = str(uuid4())
        self.etag = None
        self._lock = RLock()
        self._invalidated = Event()

    def invalidate(self):
        self._invalidated.set()

    def _read(self):
        try:
            response = self.objects.client.get_object(Bucket=self.objects.bucket,Key=self.key)
        except ClientError as error:
            if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode') == 404:
                return None,None
            raise
        body = response['Body']
        try:
            raw = body.read(4097)
        finally:
            body.close()
        if len(raw)>4096:
            raise LeaseLost('Invalid writer lease')
        value = json.loads(raw)
        if (set(value) != {'version','owner','expires_at'} or value['version'] != 1
                or not isinstance(value['owner'],str) or type(value['expires_at']) is not int):
            raise LeaseLost('Invalid writer lease')
        return value,response['ETag']

    def _write(self, value, etag):
        raw = canonical(value)
        condition = {'IfMatch':etag} if etag is not None else {'IfNoneMatch':'*'}
        try:
            self.objects.client.put_object(Bucket=self.objects.bucket,Key=self.key,
                Body=raw,ContentType='application/json',**condition)
        except Exception:
            actual, actual_etag = self._read()
            if actual != value:
                raise
            self.etag = actual_etag
            return
        actual, self.etag = self._read()
        if actual != value:
            self.etag = None
            raise LeaseLost('Writer lease publication is unconfirmed')

    @synchronized
    def acquire(self):
        current, etag = self._read()
        now = int(self.clock())
        if current is not None and current['expires_at'] > now:
            raise LeaseBusy('Another runner holds the project writer lease')
        self._write(dict(version=1,owner=self.owner,expires_at=now+self.ttl),etag)
        self.require()
        return self

    @synchronized
    def require(self):
        current, etag = self._read()
        if (self.etag is None or etag != self.etag or current is None
                or current['owner'] != self.owner or current['expires_at'] <= int(self.clock())):
            raise LeaseLost('Project writer lease was lost or expired')
        return current

    @synchronized
    def renew(self):
        self.require()
        self._write(dict(version=1,owner=self.owner,expires_at=int(self.clock())+self.ttl),self.etag)
        self.require()

    @synchronized
    def release(self):
        self.require()
        self._write(dict(version=1,owner=self.owner,expires_at=0),self.etag)
        self.etag = None


class Heartbeat:
    """Keep a writer lease alive during long computations without SQL commits."""
    def __init__(self, lease, interval=None):
        self.lease = lease
        self.interval = lease.ttl/3 if interval is None else interval
        if not 0 < self.interval < lease.ttl/2:
            raise ValueError('Heartbeat interval must be positive and shorter than half the lease TTL')
        self.stopped,self.failed = Event(),Event()
        self.thread = None

    def _run(self):
        while not self.stopped.wait(self.interval):
            try:
                self.lease.renew()
            except BaseException:
                # Make subsequent native commits fail even if a caller ignores
                # the heartbeat context exception. Never pretend renewal worked.
                self.lease.invalidate()
                self.failed.set()
                return

    def check(self):
        if self.failed.is_set():
            raise LeaseLost('Project writer heartbeat failed; discard working database')
        self.lease.require()

    def __enter__(self):
        if self.thread is not None:
            raise ValueError('Heartbeat cannot be restarted')
        self.check()
        self.thread = Thread(target=self._run,name='project-r2-writer-heartbeat',daemon=True)
        self.thread.start()
        return self

    def __exit__(self,kind,value,traceback):
        self.stopped.set()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            self.failed.set()
            self.lease.invalidate()
            raise LeaseLost('Writer heartbeat did not stop; discard working database')
        if kind is None:self.check()
        return False
