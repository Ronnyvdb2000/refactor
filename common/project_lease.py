"""Conditional R2 writer lease; head fencing is also required before restoring."""
import json
import re
import time
from uuid import uuid4

from botocore.exceptions import ClientError
from common.backtest_storage import canonical

KEY = 'project/v1/writer-lease.json'


class LeaseLost(BaseException):
    """Fatal: this runner no longer owns the mutable project database."""


class Lease:
    def __init__(self, objects, *, ttl=900, clock=time.time):
        if type(ttl) is not int or not 60 <= ttl <= 3600:
            raise ValueError('Writer lease TTL must be 60..3600 seconds')
        namespace = objects.prefix.removesuffix('/transactions')
        if (not objects.prefix.endswith('/transactions')
                or not re.fullmatch(r'project/v1(?:/probes/[0-9]+)?',namespace)):
            raise ValueError('Invalid project lease namespace')
        self.key = namespace+'/writer-lease.json'
        self.objects, self.ttl, self.clock = objects, ttl, clock
        self.owner = str(uuid4())
        self.etag = None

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

    def acquire(self):
        current, etag = self._read()
        now = int(self.clock())
        if current is not None and current['expires_at'] > now:
            raise LeaseLost('Another runner holds the project writer lease')
        self._write(dict(version=1,owner=self.owner,expires_at=now+self.ttl),etag)
        self.require()
        return self

    def require(self):
        current, etag = self._read()
        if (self.etag is None or etag != self.etag or current is None
                or current['owner'] != self.owner or current['expires_at'] <= int(self.clock())):
            raise LeaseLost('Project writer lease was lost or expired')
        return current

    def renew(self):
        self.require()
        self._write(dict(version=1,owner=self.owner,expires_at=int(self.clock())+self.ttl),self.etag)
        self.require()

    def release(self):
        self.require()
        self._write(dict(version=1,owner=self.owner,expires_at=0),self.etag)
        self.etag = None
