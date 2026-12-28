"""Durable row acknowledgements for one closed feature day."""
import hashlib
import json


def acknowledgement(row, cutoff):
    # Source identity changes invalidate the acknowledgement. Derived features
    # are deliberately excluded: enriching them must not reopen the same work.
    identity = {key: str(row.get(key)) for key in (
        'ticker', 'datum', 'koers_selectiedatum', 'rendement_basis_koers')}
    return {'version': 1, 'cutoff': str(cutoff),
            'input_hash': hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()}


def pending_rows(rows, cutoff):
    return [row for row in rows if (row.get('verrijking_status') or {}).get(
        'feature_attempt') != acknowledgement(row, cutoff)]
