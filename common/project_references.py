"""Bounded, read-only traversal of immutable project provenance references."""
import gzip
import hashlib
import io
import json
import re
import os
from concurrent.futures import ThreadPoolExecutor
from threading import RLock

from common.backtest_storage import MAX_COMPRESSED, MAX_RAW, canonical
from common.project_checkpoint import validate_reference
from common.project_provenance import ReferenceInventory

IMMUTABLE = re.compile(r'project/v1(?:/probes/[0-9]+)?/(manifests|transactions|values|provenance)/([0-9a-f]{2})/([0-9a-f]{64})\.json\.gz')
DUMP = re.compile(r'project/v1/dumps/([0-9a-f]{64})\.dump')


class ReferenceGraph:
    def __init__(self, objects, inventory, *, max_objects=100000, max_read_bytes=None, checkpoint_audits=None):
        self.workers = int(os.getenv('PROJECT_RETENTION_WORKERS', '1'))
        if not 1 <= self.workers <= 8:raise ValueError('Invalid reference worker limit')
        configured_budget = (int(os.getenv('PROJECT_RETENTION_READ_BUDGET', str(8*1024**3)))
                             if max_read_bytes is None else max_read_bytes)
        if type(configured_budget) is not int or not 1 <= configured_budget <= 32*1024**3:
            raise ValueError('Invalid reference read budget')
        self._counter_lock = RLock()
        self.objects = objects
        self.inventory = inventory
        self.max_objects = max_objects
        self.max_read_bytes = configured_budget
        self.read_bytes = 0
        self.reachable = set()
        self.unresolved = set()
        self.unaudited = set()
        self.verified = set()
        self.queue = []
        self.checkpoint_audits = {} if checkpoint_audits is None else checkpoint_audits

    def manifest_audit(self, key, manifest):
        from common.project_checkpoint_audit import reference_inventory
        return reference_inventory(self.objects, key, manifest, self.checkpoint_audits)

    def add(self, key):
        if key not in self.reachable:self.queue.append(key)

    def observe(self, value):
        scan = ReferenceInventory()
        scan.observe(canonical(value).decode())
        self.audit_references(scan.report())

    def audit_references(self, audit):
        for key in audit['paths']:self.add(key)
        for digest in audit['checkpoints']:
            self.add(f'project/v1/manifests/{digest[:2]}/{digest}.json.gz')

    def _account(self, size):
        with self._counter_lock:
            self.read_bytes += size
            if self.read_bytes > self.max_read_bytes:
                raise ValueError('Project reference read budget exceeded')

    def _read(self, key, limit):
        response = self.objects.client.get_object(Bucket=self.objects.bucket,Key=key)
        body = response['Body']
        chunks = []
        count = 0
        try:
            while True:
                chunk = body.read(min(1024**2,limit-count+1))
                if not chunk:break
                count += len(chunk)
                self._account(len(chunk))
                if count > limit or self.read_bytes > self.max_read_bytes:
                    raise ValueError('Project reference read budget exceeded')
                chunks.append(chunk)
        finally:body.close()
        if count != self.inventory[key]['Size']:
            raise ValueError('Project reference inventory size differs')
        return b''.join(chunks)

    def _dump(self, key, digest):
        # Stream large dumps; never retain their contents in memory.
        response = self.objects.client.get_object(Bucket=self.objects.bucket,Key=key)
        body = response['Body']
        sha = hashlib.sha256()
        count = 0
        try:
            while True:
                chunk = body.read(1024**2)
                if not chunk:break
                count += len(chunk)
                self._account(len(chunk))
                if count > self.inventory[key]['Size'] or self.read_bytes > self.max_read_bytes:
                    raise ValueError('Project reference read budget exceeded')
                sha.update(chunk)
        finally:body.close()
        if count != self.inventory[key]['Size'] or sha.hexdigest() != digest:
            raise ValueError('Referenced checkpoint dump integrity differs')

    def _load(self, key):
        match, dump = IMMUTABLE.fullmatch(key), DUMP.fullmatch(key)
        if dump:
            self._dump(key,dump[1])
            return None
        if match[2] != match[3][:2]:raise ValueError('Invalid project object shard')
        packed = self._read(key,MAX_COMPRESSED)
        with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:
            raw = stream.read(MAX_RAW+1)
        self._account(len(raw))
        if len(raw) > MAX_RAW or hashlib.sha256(raw).hexdigest() != match[3]:
            raise ValueError('Referenced project object integrity differs')
        return raw  # Parse one object at a time on the graph owner thread.

    def resolve(self):
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            while self.queue:
                batch = []
                while self.queue and len(batch) < self.workers:
                    key = self.queue.pop(0)
                    if key in self.reachable:continue
                    match, dump = IMMUTABLE.fullmatch(key), DUMP.fullmatch(key)
                    if not match and not dump:
                        self.unresolved.add(key)
                        return self
                    if key not in self.inventory:
                        raise ValueError('Referenced project object is absent from inventory')
                    if len(self.reachable) >= self.max_objects:
                        raise ValueError('Project reference object budget exceeded')
                    self.reachable.add(key)
                    batch.append(key)
                values = pool.map(self._load, batch) if self.workers > 1 else map(self._load, batch)
                for key, value in zip(batch, values):
                    if value is None:continue
                    value = json.loads(value)
                    if not isinstance(value,dict):raise ValueError('Project object must be a JSON object')
                    match = IMMUTABLE.fullmatch(key)
                    if match[1] == 'manifests':
                        if value.get('version') != 1 or value.get('phase') not in ('unverified','shadow_verified'):
                            raise ValueError('Unknown referenced checkpoint manifest')
                        if value['phase'] == 'shadow_verified':self.verified.add(key)
                        validate_reference(value['dump'])
                        dump_ref = value['dump']
                        if (dump_ref['key'] not in self.inventory
                                or self.inventory[dump_ref['key']]['Size'] != dump_ref['bytes']):
                            raise ValueError('Referenced checkpoint dump size differs')
                        audit = self.manifest_audit(key, value)
                        if audit is None:
                            self.unaudited.add(key)
                            return self
                        else:self.audit_references(audit)
                    # Include references in manifests outside public rows, row-value
                    # parts and previous transaction links, including JSON text fields.
                    self.observe(value)
        return self


def valid_audit(audit, tables):
    if not isinstance(audit,dict):return False
    paths,checkpoints = audit.get('paths'),audit.get('checkpoints')
    return (audit.get('version') == 1 and audit.get('scope') == 'public_snapshot_rows'
            and type(audit.get('rows')) is int
            and audit['rows'] == sum(table['rows'] for table in tables.values())
            and isinstance(paths,list) and all(isinstance(p,str) for p in paths)
            and isinstance(checkpoints,list)
            and all(isinstance(d,str) and re.fullmatch('[0-9a-f]{64}',d) for d in checkpoints)
            and audit.get('requires_resolution') is bool(paths or checkpoints))
