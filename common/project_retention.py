"""Read-only project object reachability planning. This module never deletes."""
from datetime import timedelta
import re
from uuid import UUID
from threading import RLock
from concurrent.futures import ThreadPoolExecutor
from common.project_provenance import ReferenceInventory
from common.backtest_storage import canonical

from common.backtest_storage import MARKER,R2Store
from common.project_journal import Journal
from common.project_references import ReferenceGraph, valid_audit

MANAGED = re.compile(r'project/v1/(?:(?:manifests|transactions|values)/[0-9a-f]{2}/[0-9a-f]{64}\.json\.gz|dumps/[0-9a-f]{64}\.dump|probes/[0-9]+/(?:transactions|values)/[0-9a-f]{2}/[0-9a-f]{64}\.json\.gz)')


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
    objects = {}
    for entry in inventory:
        if (type(entry['Size']) is not int or entry['Size']<0
                or entry['LastModified'].tzinfo is None):
            raise ValueError('Invalid inventory metadata')
        if entry['Key'] in objects:raise ValueError('Duplicate inventory entry')
        objects[entry['Key']] = entry
    graph = ReferenceGraph(checkpoints,objects,checkpoint_audits=registry.get('checkpoint_audits', {}))
    root_hashes = set()
    for reference in roots:
        value = checkpoints.read(reference)
        if value.get('phase') != 'shadow_verified':raise ValueError('Retention root must be verified')
        if graph.manifest_audit(reference[MARKER]['key'], value) is None:
            return dict(status='blocked_checkpoint_provenance', dry_run=True, candidates=[],
                        unaudited_checkpoints=[reference[MARKER]['key']], unresolved_references=[])
        root_hashes.add(reference[MARKER]['sha256'])
        graph.add(reference[MARKER]['key'])
    # Probe heads and their recovery registries share global dumps/manifests.
    # They are independent roots, even when absent from the production registry.
    from common.project_compaction import _registry_read
    probe_boundaries = []
    for key in sorted(objects):
        if re.fullmatch(r'project/v1/probes/[0-9]+/head.json',key):
            namespace = key.rsplit('/',1)[0]
            probe = Journal(R2Store(checkpoints.client,checkpoints.bucket,namespace+'/transactions'),namespace)
            boundary = probe.read()
            _,probe_registry,registry_etag = _registry_read(probe)
            graph.observe(boundary[0])
            graph.observe(probe_registry)
            probe_boundaries.append((probe,boundary,registry_etag))
    graph.resolve()
    if graph.unaudited or graph.unresolved:
        return dict(status='blocked_checkpoint_provenance',dry_run=True,candidates=[],
                    unaudited_checkpoints=sorted(graph.unaudited),
                    unresolved_references=sorted(graph.unresolved))
    visited = {}
    visited_lock = RLock()
    def trace(head):
        Journal.validate(head)
        if head['checkpoint'] not in root_hashes:
            raise ValueError('A pinned transaction lacks its retained checkpoint')
        reader = journal if graph.workers == 1 else Journal(journal.objects)
        scan = ReferenceInventory()
        keys = []
        node,identities = head,set()
        count = 0
        while node['sequence']:
            count+=1
            if count>100000:raise ValueError('Checkpoint compaction required before retention')
            key = node['transaction'][MARKER]['key']
            boundary = (node['checkpoint'],node['sequence'])
            with visited_lock:
                if key in visited:
                    if visited[key] != boundary:raise ValueError('Conflicting journal reference')
                    break
                visited[key] = boundary
            record = reader.transaction(node,hydrate=False)
            identity = record['id']
            if str(UUID(identity)) != identity or identity in identities:
                raise ValueError('Invalid transaction identity')
            identities.add(identity)
            payload = record['payload']
            if 'encoding' in payload:
                # Follow the immutable batches and row-value references, then
                # verify their decoded rows without materializing a bulk record.
                scan.observe(canonical(payload).decode())
                for change in reader.rows.iter_changes(payload):scan.observe(canonical(change).decode())
            elif set(payload) != {'changes','sequences'}:
                raise ValueError('Unknown transaction payload')
            else:scan.observe(canonical(payload).decode())
            keys.append(key)
            node = dict(version=1,checkpoint=node['checkpoint'],sequence=node['sequence']-1,
                        transaction=record['previous'])
            Journal.validate(node)
        return keys, scan.report()
    heads = [current[0], *registry.get('pinned_heads', [])]
    with ThreadPoolExecutor(max_workers=graph.workers) as pool:
        traces = pool.map(trace, heads) if graph.workers > 1 else map(trace, heads)
        for keys, audit in traces:
            for key in keys:graph.add(key)
            graph.audit_references(audit)
    graph.resolve()
    if graph.unaudited or graph.unresolved:
        return dict(status='blocked_checkpoint_provenance',dry_run=True,candidates=[],
                    unaudited_checkpoints=sorted(graph.unaudited),
                    unresolved_references=sorted(graph.unresolved))
    reachable = graph.reachable
    cutoff = now-timedelta(days=grace_days)
    candidates = sorted(key for key,entry in objects.items() if MANAGED.fullmatch(key)
                        and key not in reachable and entry['LastModified']<=cutoff
                        and ('/probes/' not in key or entry['LastModified']<=now-timedelta(days=30)))
    if any(probe.read() != boundary or _registry_read(probe)[2] != etag
           for probe,boundary,etag in probe_boundaries):
        return dict(status='blocked_probe_changed',dry_run=True,candidates=[])
    if journal.read() != current:
        return dict(status='blocked_head_changed',dry_run=True,candidates=[])
    return dict(status='planned',dry_run=True,candidates=candidates,
                candidate_bytes=sum(objects[key]['Size'] for key in candidates),
                retained_objects=len(reachable),retained_checkpoints=len(root_hashes),
                inspected_bytes=sum(entry['Size'] for entry in objects.values()))
