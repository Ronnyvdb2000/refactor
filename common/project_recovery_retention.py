"""Expire recovery history roots before proving live model/probe reachability.

Compaction's pinned heads are recovery history. Removing an expired recovery
root never makes it a deletion candidate by itself: the complete reference
planner must still follow every reference from retained snapshots and probes.
"""
from copy import deepcopy
from datetime import timedelta

from common.backtest_storage import MARKER
from common.project_journal import Journal


def rotate(registry, head, entries, now, days):
    if type(days) is not int or not 1 <= days <= 365 or now.tzinfo is None:
        raise ValueError('Bounded recovery retention and timezone-aware time required')
    roots = {ref[MARKER]['sha256']: ref for ref in registry['retained_checkpoints']}
    if head['checkpoint'] not in roots or len(roots) < 2:
        raise ValueError('Current and previous recovery checkpoints are required')
    listed = {entry['Key']: entry for entry in entries}
    dates = {}
    for digest, ref in roots.items():
        expected = f'project/v1/manifests/{digest[:2]}/{digest}.json.gz'
        if ref[MARKER]['key'] != expected or expected not in listed:
            raise ValueError('Recovery checkpoint is absent or invalid')
        dates[digest] = listed[expected]['LastModified']
        if dates[digest].tzinfo is None:
            raise ValueError('Recovery timestamp must be timezone aware')
    previous = max((key for key in roots if key != head['checkpoint']),
                   key=lambda key: (dates[key], key))
    keep = {head['checkpoint'], previous}
    keep.update(key for key in roots if dates[key] > now-timedelta(days=days))
    pins = []
    for pin in registry['pinned_heads']:
        Journal.validate(pin)
        if pin['checkpoint'] not in roots:
            raise ValueError('Recovery pin lacks a known checkpoint')
        if pin['checkpoint'] in keep:
            pins.append(pin)
    candidate = deepcopy(registry)
    candidate['retained_checkpoints'] = [ref for key, ref in roots.items() if key in keep]
    candidate['pinned_heads'] = pins
    candidate['recovery_policy'] = dict(version=1, days=days, minimum_checkpoints=2)
    return candidate, dict(expired_checkpoint_roots=len(roots)-len(keep),
                          expired_recovery_heads=len(registry['pinned_heads'])-len(pins),
                          days=days, minimum_checkpoints=2)
