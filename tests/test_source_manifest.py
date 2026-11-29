from datetime import date, datetime, timezone
from copy import deepcopy
import pytest

from common.source_manifest import build_manifest, digest, project_source_runs, validate_manifest


def manifest():
    return build_manifest(cycle_id='hoogl:1', bot='hoogl', universe={'a': ['A', 'B']},
        expected_keys=['A', 'B'], config_hash='a'*64,
        rows=[('A', {'quote_date': '2026-11-27'}, '2026-11-29T23:00:00Z'),
              ('B', None, '2026-11-30T01:00:00Z')],
        available_at='2026-11-30T02:00:00Z', origin_run_id='1',
        publication_run_id='2', publication_sha='abc')


def cycle(status='completed'):
    payload, hashed = manifest()
    return dict(cycle_id='hoogl:1', bot='hoogl', origin_run_id='1', attempts=['2'],
                status=status, updated_at='2026-11-30T02:01:00Z', first_seen='2026-11-29T23:00:00Z',
                manifest=payload, manifest_hash=hashed)


def test_multiday_scan_is_available_only_from_actual_decision_day():
    payload, hashed = manifest()
    assert payload['decision_date'] == '2026-11-30'
    assert payload['usable'] == 1 and payload['total'] == 2
    with pytest.raises(ValueError):
        validate_manifest(payload, hashed, date(2026, 11, 29))
    assert validate_manifest(payload, hashed, date(2026, 11, 30)) == payload


@pytest.mark.parametrize('kind', ['digest', 'incomplete', 'backdate', 'future_observation'])
def test_invalid_provenance_never_releases(kind):
    payload, hashed = manifest()
    if kind == 'digest':
        payload['total'] = 3
    elif kind == 'incomplete':
        payload['processed'] = 1
    elif kind == 'backdate':
        payload['decision_date'] = '2026-11-29'
    else:
        payload['last_observed_at'] = '2026-12-01T00:00:00Z'
    if kind != 'digest':
        hashed = digest(payload)
    with pytest.raises(ValueError):
        validate_manifest(payload, hashed, date(2026, 11, 30))


def test_only_registered_attempts_are_superseded_by_completed_snapshot():
    runs = [dict(id=x, status='completed', conclusion='failure') for x in (1, 2, 3)]
    projected = project_source_runs(runs, [cycle()], date(2026, 11, 30))
    assert [r['conclusion'] for r in projected] == ['success', 'success', 'failure']
    assert projected[1]['original_conclusion'] == 'failure'
    assert 'source_manifest' in projected[0]


@pytest.mark.parametrize('status', ['paused', 'running', 'publishing', 'needs_review'])
def test_partial_or_uncertain_cycle_blocks_even_when_origin_not_in_github_window(status):
    projected = project_source_runs([], [cycle(status)], date(2026, 11, 30))
    assert len(projected) == 1
    assert projected[0]['status'] == ('completed' if status == 'needs_review' else 'in_progress')
    assert projected[0]['conclusion'] != 'success'


def test_old_peildatum_cannot_be_healed_by_new_snapshot():
    rows = project_source_runs([dict(id=1)], [cycle()], date(2026, 11, 29))
    assert rows[0]['conclusion'] == 'failure'


def test_frozen_hash_changes_with_observation_time():
    first, first_hash = manifest()
    changed = deepcopy(first)
    changed['last_observed_at'] = '2026-11-30T01:01:00+00:00'
    assert digest(changed) != first_hash
