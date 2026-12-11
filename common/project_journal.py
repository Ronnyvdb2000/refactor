"""Immutable project transaction chain; not yet connected to production SQL.

The caller must hold the project writer lease and retain its expected head for
retries. No success is returned until the published head has been read back.
"""
from common.project_maintenance import coordinated_write
import json
import re
from uuid import UUID

from common.backtest_storage import canonical,R2Store
from common.project_row_objects import RowObjects

LIMIT = 64 * 1024


class Journal:
    def __init__(self, objects, namespace='project/v1'):
        if (not re.fullmatch(r'project/v1(?:/probes/[0-9]+)?',namespace)
                or objects.prefix != namespace+'/transactions'):
            raise ValueError('Project journal requires isolated transaction prefix')
        self.objects = objects
        self.key = namespace+'/head.json'
        self.publication_metrics = None
        self._counted_publications = set()
        self.rows = RowObjects(R2Store(objects.client,objects.bucket,namespace+'/values'))

    @staticmethod
    def validate(state):
        required = {'version','checkpoint','sequence','transaction'}
        if (not required <= set(state) or set(state)-required-{'writer','checkpoint_reference'}                or state['version'] != 1 or type(state['sequence']) is not int
                or state['sequence'] < 0
                or not isinstance(state['checkpoint'], str)
                or not re.fullmatch('[0-9a-f]{64}', state['checkpoint'])
                or (state['sequence'] == 0) != (state['transaction'] is None)):
            raise ValueError('Invalid project journal head')
        if 'checkpoint_reference' in state:
            from common.backtest_storage import MARKER
            spec = state['checkpoint_reference'][MARKER]
            if (spec['sha256'] != state['checkpoint']
                    or spec['key'] != 'project/v1/manifests/'+spec['sha256'][:2]+'/'+spec['sha256']+'.json.gz'):
                raise ValueError('Checkpoint reference differs from project head')
        if 'writer' in state and str(UUID(state['writer'])) != state['writer']:
            raise ValueError('Invalid project writer identity')

    def read(self):
        response = self.objects.client.get_object(Bucket=self.objects.bucket, Key=self.key)
        body = response['Body']
        try:
            raw = body.read(LIMIT + 1)
        finally:
            body.close()
        if len(raw) > LIMIT:
            raise ValueError('Project journal head exceeds limit')
        state = json.loads(raw)
        self.validate(state)
        return state, response['ETag']

    @coordinated_write
    def _publish(self, state, etag):
        self.validate(state)
        raw = canonical(state)
        if len(raw) > LIMIT:
            raise ValueError('Project journal head exceeds limit')
        condition = {'IfMatch': etag} if etag is not None else {'IfNoneMatch': '*'}
        try:
            self.objects.client.put_object(Bucket=self.objects.bucket, Key=self.key,
                Body=raw, ContentType='application/json', **condition)
        except Exception:
            # A failed response may follow a successful PUT. Only this exact
            # candidate is acknowledgement; a different winner stays an error.
            actual, actual_etag = self.read()
            if canonical(actual) != raw:
                raise
            return actual, actual_etag
        actual, actual_etag = self.read()
        if canonical(actual) != raw:
            raise RuntimeError('Project journal publication is not confirmed')
        return actual, actual_etag

    def initialize(self, checkpoint, checkpoint_reference=None):
        value = dict(version=1,checkpoint=checkpoint,sequence=0,transaction=None)
        if checkpoint_reference is not None:value['checkpoint_reference'] = checkpoint_reference
        return self._publish(value,None)

    def fence(self, expected, etag, owner):
        self.validate(expected)
        if not etag or str(UUID(owner)) != owner:
            raise ValueError('Canonical writer UUID and expected head required')
        return self._publish({**expected,'writer':owner},etag)

    @coordinated_write
    def append(self, expected, etag, transaction_id, payload):
        self.validate(expected)
        if not etag or str(UUID(transaction_id)) != transaction_id:
            raise ValueError('Expected head and canonical transaction UUID required')
        if not isinstance(payload, dict) or not payload:
            raise ValueError('Transaction payload must be a nonempty object')
        # R2Store writes immutable content-addressed bytes and verifies readback.
        # Including the parent binds retries to this exact database boundary.
        record = dict(version=1, id=transaction_id, checkpoint=expected['checkpoint'],
                      sequence=expected['sequence'] + 1,
                      previous=expected['transaction'], payload=self.rows.pack(payload))
        reference = self.objects.write(record)
        candidate = {**expected,'sequence':record['sequence'],'transaction':reference}
        if 'writer' in expected:
            candidate['writer'] = expected['writer']
        changes = payload.get('changes')
        change_count = len(changes) if isinstance(changes, list) else 0
        confirmed = self._publish(candidate, etag)
        # Only count immutable transactions whose head publication was read back.
        # Identical retries must not inflate the prospective recovery workload.
        if not self.publication_metrics or self.publication_metrics['checkpoint'] != expected['checkpoint']:
            self.publication_metrics = dict(status='confirmed', checkpoint=expected['checkpoint'], changes=0)
            self._counted_publications.clear()
        identity = (record['sequence'], transaction_id)
        if identity not in self._counted_publications:
            self.publication_metrics['changes'] += change_count
            self._counted_publications.add(identity)
        return confirmed

    def transaction(self, state, *, hydrate=True):
        self.validate(state)
        if state['sequence'] == 0:
            return None
        record = self.objects.read(state['transaction'])
        if (record.get('version') != 1 or record.get('sequence') != state['sequence']
                or record.get('checkpoint') != state['checkpoint']):
            raise ValueError('Transaction does not match project head')
        if hydrate:
            record['payload'] = self.rows.unpack(record['payload'])
        return record
