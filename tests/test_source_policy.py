"""Paused sources stay explicit; unrelated failures and freshness checks stay strict."""
from datetime import date, datetime, timezone
import json

import pytest

from common.source_policy import SourceSchedule, load_source_suspensions
from common.run_manifest import source_coverage
from common.feature_pipeline import source_coverage_notice
from maintenance.refresh_sel_par import readiness, require_source_coverage, sources


PAUSE = dict(workflow='run_01hoogl_full.yml', reason='operator pause', policy_id='test-pause')


def scan(name, ident, status='completed', conclusion='success'):
    return dict(id=ident, path='.github/workflows/' + name, head_branch='main',
                created_at='2026-12-27T20:05:00Z', event='workflow_dispatch',
                status=status, conclusion=conclusion)


def test_paused_scan_does_not_block_or_masquerade_as_full_coverage():
    config = SourceSchedule({'run_01hoogl_full.yml': ['0 20 * * *'],
                             'other.yml': ['0 20 * * *']}, [PAUSE])
    paused = scan('run_01hoogl_full.yml', 1, 'in_progress', None)
    paused['source_cycle_id'] = 'paused-cycle'
    paused['source_manifest'] = {'must_not_be_released': True}
    report = readiness(config, [paused, scan('other.yml', 2)], date(2026, 12, 27))
    assert not report['active'] and not report['missing'] and not report['failed_sources']
    assert report['suspended_sources'] == [PAUSE]
    assert 'source_manifests' not in report
    require_source_coverage(report, True)
    coverage = source_coverage(report)
    assert coverage['status'] == 'partial'
    assert source_coverage(coverage) == coverage
    notice = source_coverage_notice({'readiness': {'source_coverage': coverage}})
    assert 'tijdelijk gepauzeerd: run_01hoogl_full.yml' in notice
    # The original durable/GitHub cycle was never changed to completed.
    assert paused['status'] == 'in_progress' and paused['conclusion'] is None


@pytest.mark.parametrize('status,conclusion', [('in_progress', None), ('completed', 'failure')])
def test_other_required_sources_remain_blocking(status, conclusion):
    config = SourceSchedule({'run_01hoogl_full.yml': ['0 20 * * *'],
                             'other.yml': ['0 20 * * *']}, [PAUSE])
    report = readiness(config, [scan('other.yml', 2, status, conclusion)], date(2026, 12, 27))
    with pytest.raises(RuntimeError, match='Onvolledige brondekking'):
        require_source_coverage(report, True)


def test_resuming_source_restores_original_requirements():
    schedules = {'run_01hoogl_full.yml': ['0 20 * * *']}
    config = SourceSchedule(schedules, [])
    report = readiness(config, [], date(2026, 12, 27))
    assert report['missing'] and 'suspended_sources' not in report
    assert schedules['run_01hoogl_full.yml'] == ['0 20 * * *']


def test_repository_policy_shared_with_planner_and_resume_controller():
    from maintenance.source_bot_dispatch import enabled_bots
    config = sources()
    assert 'run_01hoogl_full.yml' not in config and 'weekly_run.yml' not in config
    assert 'run_01hoogl.yml' in config and 'weekly_run_x.yml' in config
    assert 'hoogl' not in enabled_bots() and 'beurssign' in enabled_bots()
    from maintenance.pipeline_control import plan
    now = datetime(2026, 12, 28, 8, tzinfo=timezone.utc)
    reduced = SourceSchedule({'run_01hoogl_full.yml': ['0 20 * * *']}, [PAUSE])
    result = plan(reduced, [scan('run_01hoogl_full.yml', 1, 'in_progress', None)],
                  date(2026, 12, 27), now)
    assert result['dispatch'] == ['refresh_sel_par.yml']
    assert result['source_status']['suspended_sources'] == [PAUSE]


@pytest.mark.parametrize('previously_completed', [False, True])
def test_manual_refresh_with_pause_does_not_authorize_other_missing_sources(monkeypatch, previously_completed):
    from unittest.mock import MagicMock
    from maintenance import refresh_sel_par as module
    monkeypatch.setattr('sys.argv', ['refresh', '--wait-minutes', '0'])
    monkeypatch.setenv('REFRESH_STARTED_AT', '2026-12-28T07:00:00+00:00')
    monkeypatch.setenv('GITHUB_REPOSITORY', 'owner/repo')
    monkeypatch.setenv('GH_TOKEN', 'unused')
    monkeypatch.setattr('common.project_db.connect', lambda **kw: MagicMock())
    previous = dict(bronruns=dict(missing=[], active=[], failed_sources=[])) if previously_completed else None
    monkeypatch.setattr(module, 'completed_refresh', lambda *args: previous)
    monkeypatch.setattr(module, 'write_report', lambda *args: None)
    monkeypatch.setattr(module, 'sources', lambda: SourceSchedule({}, [PAUSE]))
    monkeypatch.setattr(module, 'wait_for_sources', lambda *args: dict(
        missing=['other.yml@2026-12-27'], active=[], failed_sources=[], suspended_sources=[PAUSE]))
    with pytest.raises(RuntimeError, match='Onvolledige brondekking'):
        module._run()


def test_manual_preflight_with_pause_still_requires_other_sources(monkeypatch, tmp_path):
    from maintenance import project_r2_source_preflight as module
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('GITHUB_EVENT_NAME', 'workflow_dispatch')
    monkeypatch.setenv('GITHUB_REPOSITORY', 'owner/repo')
    monkeypatch.setenv('GH_TOKEN', 'unused')
    monkeypatch.setenv('SOURCE_WAIT', '0')
    monkeypatch.setattr(module, 'sources', lambda: SourceSchedule({}, [PAUSE]))
    def blocked(*args, **kwargs):
        assert kwargs['require_all'] is True
        raise module.SourcePreflightBlocked('missing other source', {})
    monkeypatch.setattr(module, 'wait', blocked)
    with pytest.raises(module.SourcePreflightBlocked):
        module.main()


@pytest.mark.parametrize('entries', [None, [{}], [dict(PAUSE, workflow='other.yml')], [PAUSE, PAUSE]])
def test_malformed_policy_fails_closed(tmp_path, entries):
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/source_suspensions.json').write_text(json.dumps(
        dict(schema_version=1, policy_id='test', suspended_sources=entries)))
    with pytest.raises(ValueError):
        load_source_suspensions(tmp_path)
