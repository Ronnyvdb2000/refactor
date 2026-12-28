from datetime import date

import pytest

from maintenance.refresh_sel_par import readiness


@pytest.mark.parametrize('status', ['in_progress', 'queued', 'completed'])
def test_verified_early_next_day_source_does_not_block_previous_day(status):
    row = dict(id=1, path='.github/workflows/run_01hoogl.yml', head_branch='main',
               event='workflow_dispatch', created_at='2026-12-28T19:39:28Z',
               status=status, conclusion='failure',
               display_title='Pipeline source | 2026-12-28T19:55:00+00:00 | Hoogland')
    report = readiness({'run_01hoogl.yml': ['55 19 * * 1-5']}, [row], date(2026, 12, 27))
    assert not report['active'] and not report['failed_sources']
    assert readiness({'run_01hoogl.yml': ['55 19 * * 1-5']}, [row], date(2026, 12, 28))[
        'failed_sources' if status == 'completed' else 'active']


@pytest.mark.parametrize('title', ['', 'Pipeline source | invalid | Hoogland'])
def test_unproven_active_cycle_still_blocks(title):
    row = dict(id=1, path='.github/workflows/run_01hoogl.yml', head_branch='main',
               event='workflow_dispatch', created_at='2026-12-28T19:39:28Z',
               status='in_progress', display_title=title)
    assert readiness({'run_01hoogl.yml': ['55 19 * * 1-5']}, [row], date(2026,12,27))['active']
