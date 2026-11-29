"""Content-addressed R2 storage for frozen backtests; database writes are default."""
import gzip
import hashlib
import io
import json
import os
import re
from functools import lru_cache

MAX_RAW = 256 * 1024 * 1024
MAX_COMPRESSED = 64 * 1024 * 1024
MARKER = '_backtest_object'
INPUT_FIELDS = ('raw_frame', 'metadata', 'dtypes')


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True,
                      allow_nan=False).encode('utf-8')


class R2Store:
    def __init__(self, client, bucket, prefix='backtests/v1'):
        if not bucket or not re.fullmatch(r'[a-zA-Z0-9/_-]+', prefix):
            raise ValueError('Invalid R2 bucket/prefix')
        self.client, self.bucket, self.prefix = client, bucket, prefix.rstrip('/')

    def _key(self, digest):
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('Invalid object digest')
        return f'{self.prefix}/{digest[:2]}/{digest}.json.gz'

    def read(self, reference):
        spec = reference[MARKER]
        if (set(reference) != {MARKER} or spec.get('version') != 1
                or spec.get('bucket') != self.bucket
                or spec.get('key') != self._key(spec.get('sha256'))):
            raise ValueError('Invalid backtest object reference')
        size = spec.get('raw_bytes')
        if type(size) is not int or not 0 <= size <= MAX_RAW:
            raise ValueError('Invalid object size')
        response = self.client.get_object(Bucket=self.bucket, Key=spec['key'])
        body = response['Body']
        try:
            packed = body.read(MAX_COMPRESSED + 1)
        finally:
            body.close()
        if len(packed) > MAX_COMPRESSED:
            raise ValueError('Compressed object exceeds limit')
        with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:
            raw = stream.read(size + 1)
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != spec['sha256']:
            raise ValueError('Backtest object integrity check failed')
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError('Backtest object must contain a JSON object')
        return value

    def write(self, value):
        raw = canonical(value)
        if len(raw) > MAX_RAW:
            raise ValueError('Backtest object exceeds raw size limit')
        digest = hashlib.sha256(raw).hexdigest()
        reference = {MARKER: dict(version=1, bucket=self.bucket, key=self._key(digest),
                                  sha256=digest, raw_bytes=len(raw))}
        packed = gzip.compress(raw, mtime=0)
        if len(packed) > MAX_COMPRESSED:
            raise ValueError('Backtest object exceeds compressed size limit')
        from botocore.exceptions import ClientError
        try:
            self.client.put_object(Bucket=self.bucket, Key=self._key(digest), Body=packed,
                                   ContentType='application/gzip', IfNoneMatch='*')
        except ClientError as exc:
            if exc.response.get('ResponseMetadata', {}).get('HTTPStatusCode') != 412:
                raise
            # Existing immutable object must pass the same readback verification.
        if canonical(self.read(reference)) != raw:
            raise ValueError('R2 readback differs from source')
        return reference


@lru_cache(maxsize=1)
def store():
    import boto3
    from botocore.config import Config
    endpoint = os.environ['R2_ENDPOINT_URL']
    if not re.fullmatch(r'https://[a-f0-9]{32}(?:\.eu|\.fedramp)?\.r2\.cloudflarestorage\.com', endpoint):
        raise ValueError('Expected an HTTPS Cloudflare R2 endpoint')
    client = boto3.client('s3', endpoint_url=endpoint, region_name='auto',
        aws_access_key_id=os.environ['R2_ACCESS_KEY_ID'],
        aws_secret_access_key=os.environ['R2_SECRET_ACCESS_KEY'],
        config=Config(signature_version='s3v4', connect_timeout=10, read_timeout=60,
            retries={'max_attempts': 3}, request_checksum_calculation='when_required',
            response_checksum_validation='when_required'))
    return R2Store(client, os.environ['R2_BUCKET'], os.getenv('R2_PREFIX', 'backtests/v1'))


def enabled():
    backend = os.getenv('BACKTEST_STORAGE_BACKEND', 'database') or 'database'
    if backend not in ('database', 'r2'):
        raise ValueError('Unknown BACKTEST_STORAGE_BACKEND')
    return backend == 'r2'


def hydrate_cache(value):
    return store().read(value) if MARKER in value else value


def pack_cache(value, *, force=False):
    if MARKER in value or 'error' in value or not (force or enabled()):
        return value
    return store().write(value)


def hydrate_snapshot(value):
    if 'inputs_blob' not in value:
        return value
    payload = store().read(value['inputs_blob'])
    if not {'raw_frame', 'metadata'} <= payload.keys() or set(payload) - set(INPUT_FIELDS):
        raise ValueError('Invalid frozen input payload')
    if set(INPUT_FIELDS).intersection(value):
        raise ValueError('Ambiguous inline and external inputs')
    return {**{k: v for k, v in value.items() if k != 'inputs_blob'}, **payload}


def pack_snapshot(value, *, force=False):
    if not (force or enabled()) or 'raw_frame' not in value:
        return value
    if 'metadata' not in value:
        raise ValueError('Snapshot metadata missing')
    payload = {k: value[k] for k in INPUT_FIELDS if k in value}
    reference = store().write(payload)
    return {**{k: v for k, v in value.items() if k not in INPUT_FIELDS}, 'inputs_blob': reference}


def snapshot_json(value):
    from psycopg2.extras import Json
    return Json(pack_snapshot(value))


def cache_json(value):
    from psycopg2.extras import Json
    return Json(pack_cache(value))


def copy_cache(cursor, target_run, source_run):
    """Reuse references; offload inline parent data when R2 writes are enabled."""
    if not enabled():
        cursor.execute('INSERT INTO public.research_backtest_cache(run_key,ticker,data) '
                       'SELECT %s,ticker,data FROM public.research_backtest_cache WHERE run_key=%s',
                       (target_run, source_run))
        return
    cursor.execute('SELECT ticker,data FROM public.research_backtest_cache WHERE run_key=%s',
                   (source_run,))
    rows = cursor.fetchall()
    for row in rows:
        ticker, value = (row['ticker'], row['data']) if hasattr(row, 'keys') else row
        cursor.execute('INSERT INTO public.research_backtest_cache(run_key,ticker,data) VALUES(%s,%s,%s)',
                       (target_run, ticker, cache_json(value)))
