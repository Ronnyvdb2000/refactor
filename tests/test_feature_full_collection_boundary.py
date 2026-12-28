"""An unpublished collection cannot supply past data or block unrelated days forever."""
from copy import deepcopy
from datetime import date

import pytest

from common.source_manifest import project_source_runs
from common.run_manifest import source_coverage
from common.feature_pipeline import source_coverage_notice
from maintenance.refresh_sel_par import readiness, require_source_coverage

WORKFLOW = 'run_01beurssignfull.yml'
CONFIG = {WORKFLOW: ['40 22 * * 5']}


def collection(status='paused', manifest=None):
    return dict(cycle_id='beurssign:123', bot='beurssign', origin_run_id='123',
                attempts=[], status=status, first_seen='2026-12-26T06:46:00Z',
                updated_at='2026-12-26T07:04:00Z', manifest=manifest, manifest_hash=None)


def run():
    return dict(id=123, path='.github/workflows/'+WORKFLOW, head_branch='main',
                event='workflow_dispatch', created_at='2026-12-26T06:46:00Z',
                status='completed', conclusion='success')


def test_old_paused_unpublished_full_scan_is_explicit_partial_input_on_unscheduled_day():
    cycle = collection()
    rows = project_source_runs([run()], [cycle], date(2026, 12, 27))
    report = readiness(CONFIG, rows, date(2026, 12, 27))
    assert not report['missing'] and not report['active'] and not report['failed_sources']
    require_source_coverage(report, True)
    coverage = source_coverage(report)
    assert coverage['status'] == 'partial'
    assert source_coverage(coverage) == coverage
    assert coverage['pending_full_cycles'][0]['cycle_id'] == cycle['cycle_id']
    assert 'source_manifests' not in report
    assert cycle['status'] == 'paused' and rows[0]['status'] == 'in_progress'
    assert WORKFLOW in source_coverage_notice({'readiness': {'source_coverage': coverage}})


def test_late_full_scan_still_blocks_its_required_friday_even_after_default_deadline():
    rows = project_source_runs([run()], [collection()], date(2026, 12, 25))
    report = readiness(CONFIG, rows, date(2026, 12, 25))
    assert report['active']
    assert 'pending_full_cycles' not in report
    with pytest.raises(RuntimeError):
        require_source_coverage(report, True)


@pytest.mark.parametrize('status,manifest', [('running', None), ('publishing', None), ('paused', {'publication_started': True})])
def test_running_or_uncertain_publication_remains_blocking(status, manifest):
    rows = project_source_runs([run()], [collection(status, manifest)], date(2026, 12, 27))
    report = readiness(CONFIG, rows, date(2026, 12, 27))
    assert report['active'] and 'pending_full_cycles' not in report


def test_same_day_manual_collection_is_not_deferred():
    row = run()
    row['created_at'] = '2026-12-27T06:46:00Z'
    rows = project_source_runs([row], [collection()], date(2026, 12, 27))
    assert readiness(CONFIG, rows, date(2026, 12, 27))['active']


def test_pending_collection_is_bound_to_the_exact_released_manifest():
    from test_run_manifest import context, released
    from common.run_manifest import manifest_hash, validate_stored
    report = readiness(CONFIG, project_source_runs([run()], [collection()], date(2026,12,27)), date(2026,12,27))
    ctx = context()
    ctx['readiness']['source_coverage'] = source_coverage(report)
    value = released(ctx)
    value['bronruns'] = report
    value['manifest_hash'] = manifest_hash(ctx)
    assert validate_stored(value, ctx) is value
    changed = deepcopy(ctx)
    changed['readiness']['source_coverage'].pop('pending_full_cycles')
    changed['readiness']['source_coverage']['status'] = 'complete'
    with pytest.raises(RuntimeError):
        validate_stored(value, changed)
