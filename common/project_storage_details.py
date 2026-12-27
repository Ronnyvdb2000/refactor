"""Metadata-only dump/probe diagnostics. Age never authorizes deletion."""
from datetime import timedelta
import re


def details(entries, retention, now, *, probe_days=30):
    if now.tzinfo is None or type(probe_days) is not int or not 1 <= probe_days <= 365:
        raise ValueError('Timezone-aware time and bounded probe age required')
    candidates = set(retention.get('candidates', [])) if retention.get('status') == 'planned' else set()
    dumps, probes = [], {}
    seen = set()
    for entry in entries:
        key, size, modified = entry['Key'], entry['Size'], entry['LastModified']
        if key in seen or type(size) is not int or size < 0 or modified.tzinfo is None or modified > now:
            raise ValueError('Invalid storage detail inventory')
        seen.add(key)
        if re.fullmatch(r'project/v1/dumps/[0-9a-f]{64}\.dump', key):
            eligible = key in candidates
            dumps.append(dict(key=key, bytes=size, modified_at=modified.isoformat(),
                cleanup_candidate=eligible, creator_workflow=None,
                provenance_status='creator_not_recorded_in_object_metadata',
                reason='proven_unreferenced' if eligible else 'retained_or_reference_proof_incomplete'))
        match = re.fullmatch(r'project/v1/probes/([0-9]+)/(.*)', key)
        if match:
            run_id, relative = match.groups()
            row = probes.setdefault(run_id, dict(run_id=run_id, objects=0, bytes=0,
                oldest=modified, latest=modified, has_head=False, has_registry=False))
            row['objects'] += 1
            row['bytes'] += size
            row['oldest'], row['latest'] = min(row['oldest'], modified), max(row['latest'], modified)
            row['has_head'] |= relative == 'head.json'
            row['has_registry'] |= relative == 'retention.json'
    result = []
    for row in probes.values():
        row['oldest_at'] = row.pop('oldest').isoformat()
        latest = row.pop('latest')
        row.update(latest_at=latest.isoformat(), age_threshold_reached=latest <= now-timedelta(days=probe_days),
            cleanup_candidate=False, completion_verified=False, references_verified=False,
            reason='retain_until_completion_and_cross_namespace_references_are_verified')
        result.append(row)
    return dict(version=1, measured_at=now.isoformat(), scope='project/v1', objects_deleted=0,
        probe_age_days=probe_days, dumps=sorted(dumps, key=lambda row: (-row['bytes'], row['key'])),
        probes=sorted(result, key=lambda row: int(row['run_id'])),
        dump_bytes=sum(row['bytes'] for row in dumps), probe_bytes=sum(row['bytes'] for row in result))
