"""Read-only project object reachability planning. This module never deletes."""
from datetime import timedelta
import re
from uuid import UUID

from common.backtest_storage import MARKER
from common.project_checkpoint import validate_reference
from common.project_journal import Journal
from common.project_row_objects import ENCODING

MANAGED = re.compile(r'project/v1/(?:(?:manifests|transactions|values)/[0-9a-f]{2}/[0-9a-f]{64}\.json\.gz|dumps/[0-9a-f]{64}\.dump)')


def plan(journal, checkpoints, registry, inventory, now, *, grace_days=7):
    if now.tzinfo is None or not 1 <= grace_days <= 365:
        raise ValueError('Timezone-aware time and bounded grace period required')
    if registry.get('version') != 1 or registry.get('complete') is not True:
        return dict(status='blocked_incomplete_reference_registry',dry_run=True,candidates=[])
    if journal.key != 'project/v1/head.json':
        raise ValueError('Production retention cannot manage probe namespaces')
    current = journal.read()
    if registry.get('verified_head') != current[0]:
        return dict(status='blocked_unverified_head',dry_run=True,candidates=[])
    roots = registry.get('retained_checkpoints',[])
    if len({ref[MARKER]['sha256'] for ref in roots}) < 2:
        raise ValueError('Current and previous verified recovery points are required')
    reachable, dumps, root_hashes = set(),{},set()
    phases = {}
    audit_blockers = set()

    def manifest(reference, *, root=False):
        spec = reference[MARKER]
        if root:root_hashes.add(spec['sha256'])
        if spec['key'] in reachable:
            if root and phases.get(spec['key']) != 'shadow_verified':
                raise ValueError('Retention root must be verified')
            return
        value = checkpoints.read(reference)
        if value.get('version') != 1 or value.get('phase') not in ('unverified','shadow_verified'):
            raise ValueError('Unknown checkpoint manifest')
        if root and value['phase'] != 'shadow_verified':
            raise ValueError('Retention root must be verified')
        audit = value.get('reference_inventory')
        if (not isinstance(audit,dict) or audit.get('version') != 1
                or audit.get('scope') != 'public_snapshot_rows'
                or type(audit.get('rows')) is not int
                or audit['rows'] != sum(table['rows'] for table in value.get('tables',{}).values())
                or audit.get('paths') != [] or audit.get('checkpoints') != []
                or audit.get('requires_resolution') is not False):
            audit_blockers.add(spec['key'])
        phases[spec['key']] = value['phase']
        reachable.add(spec['key'])
        validate_reference(value['dump'])
        reachable.add(value['dump']['key'])
        dumps[value['dump']['key']] = value['dump']['bytes']
        if 'recovered_from' in value:
            manifest(value['recovered_from'])

    for reference in roots:manifest(reference,root=True)
    if audit_blockers:
        return dict(status='blocked_checkpoint_provenance',dry_run=True,candidates=[],
                    unaudited_checkpoints=sorted(audit_blockers))
    visited = {}
    for head in [current[0],*registry.get('pinned_heads',[])]:
        Journal.validate(head)
        if head['checkpoint'] not in root_hashes:
            raise ValueError('A pinned transaction lacks its retained checkpoint')
        node,identities = head,set()
        count = 0
        while node['sequence']:
            count+=1
            if count>100000:raise ValueError('Checkpoint compaction required before retention')
            key = node['transaction'][MARKER]['key']
            boundary = (node['checkpoint'],node['sequence'])
            if key in visited:
                if visited[key] != boundary:raise ValueError('Conflicting journal reference')
                break
            record = journal.transaction(node,hydrate=False)
            identity = record['id']
            if str(UUID(identity)) != identity or identity in identities:
                raise ValueError('Invalid transaction identity')
            identities.add(identity)
            payload = record['payload']
            if 'encoding' in payload:
                if payload['encoding'] != ENCODING:raise ValueError('Unknown row encoding')
                journal.rows.unpack(payload)  # Verify every referenced immutable value.
                for change in payload['changes']:
                    for column in ('old','new'):
                        row = change[column]
                        if isinstance(row,dict):
                            for reference in row['_project_row_parts'][1::2]:
                                reachable.add(reference[MARKER]['key'])
            elif set(payload) != {'changes','sequences'}:
                raise ValueError('Unknown transaction payload')
            reachable.add(key)
            visited[key] = boundary
            node = dict(version=1,checkpoint=node['checkpoint'],sequence=node['sequence']-1,
                        transaction=record['previous'])
            Journal.validate(node)
    objects = {}
    for entry in inventory:
        if (type(entry['Size']) is not int or entry['Size']<0
                or entry['LastModified'].tzinfo is None):
            raise ValueError('Invalid inventory metadata')
        if entry['Key'] in objects:raise ValueError('Duplicate inventory entry')
        objects[entry['Key']] = entry
    if reachable-set(objects):
        raise ValueError('Reachable objects are absent from inventory')
    if any(objects[key]['Size'] != size for key,size in dumps.items()):
        raise ValueError('Retained checkpoint dump size differs')
    cutoff = now-timedelta(days=grace_days)
    candidates = sorted(key for key,entry in objects.items() if MANAGED.fullmatch(key)
                        and key not in reachable and entry['LastModified']<=cutoff)
    if journal.read() != current:
        return dict(status='blocked_head_changed',dry_run=True,candidates=[])
    return dict(status='planned',dry_run=True,candidates=candidates,
                candidate_bytes=sum(objects[key]['Size'] for key in candidates),
                retained_objects=len(reachable),retained_checkpoints=len(root_hashes),
                inspected_bytes=sum(entry['Size'] for entry in objects.values()))
