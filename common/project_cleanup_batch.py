"""Select a bounded largest-first subset of an otherwise complete proof."""
from common.project_cleanup import digest


def select(plan, entries, *, max_objects=1000, max_bytes=4*1024**3):
    full_digest = digest(plan)
    if type(max_objects) is not int or not 1 <= max_objects <= 10000:
        raise ValueError('Invalid cleanup batch object limit')
    if type(max_bytes) is not int or not 1 <= max_bytes <= 4*1024**3:
        raise ValueError('Invalid cleanup batch byte limit')
    sizes = {entry['Key']: entry['Size'] for entry in entries}
    candidates = plan['candidates']
    if len(candidates) != len(set(candidates)):
        raise ValueError('Duplicate cleanup candidates')
    if any(type(sizes.get(key)) is not int or sizes[key] < 0 for key in candidates):
        raise ValueError('Cleanup candidate inventory is incomplete')
    if sum(sizes[key] for key in candidates) != plan['candidate_bytes']:
        raise ValueError('Cleanup candidate sizes changed')
    keys, size = [], 0
    for key in sorted(candidates, key=lambda key: (-sizes[key], key)):
        if len(keys) >= max_objects:
            break
        if size+sizes[key] <= max_bytes:
            keys.append(key)
            size += sizes[key]
    if candidates and not keys:
        raise ValueError('No candidate fits cleanup batch byte limit')
    return {**plan, 'candidates': keys, 'candidate_bytes': size,
            'full_plan_digest': full_digest,
            'remaining_candidates': len(candidates)-len(keys)}
