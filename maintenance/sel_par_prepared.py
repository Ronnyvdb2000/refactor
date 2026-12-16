"""Data-only provider artifacts. No SQL, credentials, pickle or database image."""
from datetime import datetime, timezone
import hashlib
import json
import math
import numpy as np
from pathlib import Path

import pandas as pd


def frame_data(frame):
    # Python's JSON float representation round-trips the original values.
    finite = frame.replace([float('inf'), float('-inf')], float('nan'))
    clean = finite.astype(object).where(pd.notna(finite), None)
    return dict(columns=list(frame.columns), index=[x.isoformat() for x in frame.index],
                data=clean.values.tolist())


def read_frame(value):
    return pd.DataFrame(value['data'], columns=value['columns'],
                        index=pd.to_datetime(value['index']))


def save_ticker(root, ticker, payload):
    def native(value):
        if isinstance(value, np.generic):
            value = value.item()
        if isinstance(value, dict):
            return {k:native(v) for k,v in value.items()}
        if isinstance(value, (list, tuple)):
            return [native(v) for v in value]
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value
    raw = json.dumps(native(payload), allow_nan=False, separators=(',', ':')).encode()
    name = hashlib.sha256(ticker.encode()).hexdigest()+'.json'
    Path(root, name).write_bytes(raw)
    return dict(file=name, sha256=hashlib.sha256(raw).hexdigest())


class PreparedInputs:
    def __init__(self, path, cutoff):
        self.root = Path(path)
        self.manifest = json.loads((self.root/'manifest.json').read_text())
        if (self.manifest.get('version') != 1 or self.manifest.get('status') != 'completed'
                or self.manifest.get('cutoff') != str(cutoff)):
            raise ValueError('Prepared input is incomplete or belongs to another cutoff')
        age = (datetime.now(timezone.utc)-datetime.fromisoformat(self.manifest['created_at'])).total_seconds()
        if not 0 <= age <= 24*3600:
            raise ValueError('Prepared input is stale; prepare again outside the writer')

    def require_tickers(self, grouped):
        missing = set(grouped)-set(self.manifest['tickers'])
        if missing:
            raise ValueError(f'Current head needs {len(missing)} unprepared tickers; prepare again')

    def load(self, ticker, selections):
        from maintenance.sel_par_direct import DataUnavailable
        entry = self.manifest['tickers'][ticker]
        expected = hashlib.sha256(ticker.encode()).hexdigest()+'.json'
        if entry['file'] != expected:
            raise ValueError('Invalid prepared ticker path')
        raw = (self.root/expected).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry['sha256']:
            raise ValueError('Prepared ticker checksum differs')
        value = json.loads(raw)
        if value['ticker'] != ticker:
            raise ValueError('Prepared ticker identity differs')
        if value.get('error'):
            raise RuntimeError(value['error'])
        if value.get('unavailable'):
            raise DataUnavailable(value['unavailable'])
        if min(str(row['datum']) for row in selections) < value['earliest_selection']:
            raise ValueError('Current head requires earlier history; prepare again')
        if any(not row.get('fundamentals_aanwezig') for row in selections) and not value['fund_requested']:
            raise ValueError('Current head requires unprepared fundamentals; prepare again')
        value['history'] = read_frame(value['history'])
        value['indicators'] = read_frame(value['indicators'])
        return value
