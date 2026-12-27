"""Bounded runner-only cache of immutable R2 objects during one cleanup run."""
import hashlib
from pathlib import Path
import re
import time
from threading import RLock

IMMUTABLE = re.compile(r'project/v1/(?:(?:probes/[0-9]+/)?(?:manifests|transactions|values)/[0-9a-f]{2}/[0-9a-f]{64}\.json\.gz|dumps/[0-9a-f]{64}\.dump)')


class ReadCache:
    def __init__(self, client, folder, *, max_bytes=6*1024**3):
        if type(max_bytes) is not int or not 1 <= max_bytes <= 6*1024**3:
            raise ValueError('Invalid local cleanup cache limit')
        self.client, self.folder, self.limit = client, Path(folder), max_bytes
        self.folder.mkdir(parents=True, exist_ok=True)
        self.entries = {}
        self.lock = RLock()
        self.key_locks = {}
        self.bytes = self.downloads = self.hits = 0
        self.last_notice = time.monotonic()

    def __getattr__(self, name):
        return getattr(self.client, name)

    def get_object(self, **kwargs):
        key = (kwargs.get('Bucket'), kwargs.get('Key'))
        with self.lock:
            guard = self.key_locks.setdefault(key, RLock())
        with guard:
            return self._get_object(**kwargs)

    def _get_object(self, **kwargs):
        key = (kwargs.get('Bucket'), kwargs.get('Key'))
        if set(kwargs) != {'Bucket', 'Key'} or not IMMUTABLE.fullmatch(key[1] or ''):
            return self.client.get_object(**kwargs)
        if key in self.entries:
            metadata, path = self.entries[key]
            self.hits += 1
            return dict(metadata, Body=path.open('rb'))
        response = self.client.get_object(**kwargs)
        size = response.get('ContentLength')
        if type(size) is not int or size < 0:
            return response
        with self.lock:
            if self.bytes + size > self.limit:return response
            self.bytes += size
        path = self.folder / hashlib.sha256((key[0]+'\0'+key[1]).encode()).hexdigest()
        body, count = response['Body'], 0
        try:
            with path.open('xb') as output:
                while True:
                    chunk = body.read(min(1024**2, size-count+1))
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > size:
                        raise ValueError('Immutable cache object exceeds declared length')
                    output.write(chunk)
            if count != size:
                raise ValueError('Immutable cache object is truncated')
        except BaseException:
            with self.lock:self.bytes -= size
            path.unlink(missing_ok=True)
            raise
        finally:
            body.close()
        metadata = {k:v for k,v in response.items() if k != 'Body'}
        self.entries[key] = (metadata, path)
        self.downloads += 1
        if self.downloads % 100 == 0 or time.monotonic()-self.last_notice >= 15:
            print(f'Cleanup read progress: {self.downloads} immutable downloads, '
                  f'{self.bytes} cached bytes, {self.hits} local reads', flush=True)
            self.last_notice = time.monotonic()
        return dict(metadata, Body=path.open('rb'))

    def delete_object(self, **kwargs):
        key = (kwargs.get('Bucket'), kwargs.get('Key'))
        with self.lock:
            guard = self.key_locks.setdefault(key, RLock())
        with guard:
            return self._delete_object(**kwargs)

    def _delete_object(self, **kwargs):
        # Never let the cleanup's mandatory absent-object readback see cached data.
        key = (kwargs.get('Bucket'), kwargs.get('Key'))
        if key in self.entries:
            _, path = self.entries.pop(key)
            path.unlink(missing_ok=True)
        return self.client.delete_object(**kwargs)
