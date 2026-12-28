"""Explicit operator source pauses shared by planning, features and resumption.

A pause changes the required source set, never a cycle's completion state.
Published manifests retain the pause so consumers cannot mistake it for full
coverage. Removing an entry restores the original schedule and durable checks.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAUSABLE = frozenset(('run_01hoogl_full.yml', 'weekly_run.yml'))


def load_source_suspensions(root=ROOT):
    path = Path(root) / 'config/source_suspensions.json'
    if not path.exists():
        return []
    policy = json.loads(path.read_text())
    entries = policy.get('suspended_sources')
    if (policy.get('schema_version') != 1 or not isinstance(entries, list)
            or not isinstance(policy.get('policy_id'), str) or not policy['policy_id'].strip()):
        raise ValueError('Ongeldig bronpauzebeleid')
    result = []
    for entry in entries:
        if (not isinstance(entry, dict) or entry.get('workflow') not in PAUSABLE
                or not isinstance(entry.get('reason'), str) or not entry['reason'].strip()):
            raise ValueError('Ongeldige bronpauze')
        result.append(dict(workflow=entry['workflow'], reason=entry['reason'],
                           policy_id=policy['policy_id']))
    if len({x['workflow'] for x in result}) != len(result):
        raise ValueError('Dubbele bronpauze')
    return sorted(result, key=lambda x: x['workflow'])


class SourceSchedule(dict):
    def __init__(self, schedules, suspended_sources):
        super().__init__(schedules)
        self.suspended_sources = suspended_sources
        for entry in suspended_sources:
            self.pop(entry['workflow'], None)
