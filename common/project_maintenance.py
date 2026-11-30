"""Global project writer/collector coordination and a persistent purge barrier.

R2 DeleteObject is not assumed to implement conditional deletion. An uncertain
DELETE leaves the barrier active indefinitely; normal writers cannot resume.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from inspect import signature
import json
from uuid import uuid4

from botocore.exceptions import ClientError
from common.backtest_storage import R2Store,canonical
from common.project_lease import Lease,Heartbeat,LeaseLost

FENCE = 'project/v1/purge-fence.json'
ACTIVE = ContextVar('project_r2_maintenance',default=None)


def read_fence(objects):
    try:response = objects.client.get_object(Bucket=objects.bucket,Key=FENCE)
    except ClientError as error:
        if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode') == 404:return None,None
        raise
    body = response['Body']
    try:raw = body.read(4097)
    finally:body.close()
    if len(raw)>4096:raise LeaseLost('Invalid project purge barrier')
    value = json.loads(raw)
    if (set(value) != {'version','owner','active'} or value['version'] != 1
            or type(value['active']) is not bool or not isinstance(value['owner'],str)):
        raise LeaseLost('Invalid project purge barrier')
    return value,response['ETag']


class Maintenance:
    def __init__(self,objects):
        self.objects = objects
        self.lease = Lease(R2Store(objects.client,objects.bucket,'project/v1/transactions'),purpose='maintenance')
        self.collector = None

    def require(self, *, collector=False):
        self.lease.require()
        fence,_ = read_fence(self.objects)
        if fence and fence['active']:
            if not collector or fence['owner'] != self.collector:
                raise LeaseLost('Project purge barrier is active; writes are blocked')

    def begin_purge(self):
        self.require()
        previous,etag = read_fence(self.objects)
        owner = str(uuid4())
        condition = {'IfMatch':etag} if etag is not None else {'IfNoneMatch':'*'}
        # Do not reconcile uncertain barrier publication into successful cleanup.
        self.objects.client.put_object(Bucket=self.objects.bucket,Key=FENCE,
            Body=canonical(dict(version=1,owner=owner,active=True)),**condition)
        self.collector = owner
        self.require(collector=True)

    def finish_purge(self):
        self.require(collector=True)
        fence,etag = read_fence(self.objects)
        if not fence or fence['owner'] != self.collector or not fence['active']:
            raise LeaseLost('Project purge barrier ownership differs')
        self.objects.client.put_object(Bucket=self.objects.bucket,Key=FENCE,
            Body=canonical({**fence,'active':False}),IfMatch=etag)
        self.collector = None
        self.require()


@contextmanager
def coordinated(objects):
    active = ACTIVE.get()
    if active is not None:
        if active.objects.client is not objects.client or active.objects.bucket != objects.bucket:
            raise ValueError('Nested project operations must share the same R2 store')
        active.require()
        yield active
        active.require()
        return
    # Check before and after acquisition; no writer may bypass a failed purge.
    fence,_ = read_fence(objects)
    if fence and fence['active']:raise LeaseLost('Project purge barrier is active; writes are blocked')
    state = Maintenance(objects)
    state.lease.acquire()
    token = ACTIVE.set(state)
    try:
        with Heartbeat(state.lease):
            state.require()
            yield state
            state.require(collector=state.collector is not None)
    finally:
        ACTIVE.reset(token)
        state.lease.release()


def _objects(function,args,kwargs):
    values = signature(function).bind(*args,**kwargs).arguments
    objects = values.get('objects')
    if objects is not None:return objects
    if 'journal' in values:return values['journal'].objects
    if 'self' in values:return values['self'].objects
    return function.__globals__['object_store']()


def coordinated_write(function):
    @wraps(function)
    def call(*args,**kwargs):
        with coordinated(_objects(function,args,kwargs)):
            return function(*args,**kwargs)
    return call


def coordinated_runtime(function):
    @wraps(function)
    @contextmanager
    def call(*args,**kwargs):
        with coordinated(_objects(function,args,kwargs)):
            with function(*args,**kwargs) as result:yield result
    return call
