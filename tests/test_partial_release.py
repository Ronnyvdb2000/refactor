"""Versoepeling: na 16:00 UTC is een dag met minstens 70% geslaagde bronnen genoeg."""
from datetime import date, datetime, timedelta, timezone

from maintenance import pipeline_control as control
from maintenance.refresh_sel_par import partial_ok

DAY = date(2026, 12, 31)
FINAL = datetime(2027, 1, 1, 16, 0, tzinfo=timezone.utc)
CONFIG = {f'run_00_{n}.yml': ['0 20 * * *'] for n in range(10)}


def report(missing=0, failed=0, active=0):
    return dict(missing=['x'] * missing, failed_sources=['x'] * failed, active=['x'] * active)


def test_floor_is_seventy_percent():
    assert partial_ok(report(missing=2, failed=1), CONFIG, DAY, FINAL)
    assert not partial_ok(report(missing=4), CONFIG, DAY, FINAL)
    assert not partial_ok(report(missing=2, failed=2), CONFIG, DAY, FINAL)


def test_waits_until_all_deadlines_passed():
    assert not partial_ok(report(missing=1), CONFIG, DAY, FINAL - timedelta(seconds=1))


def test_active_or_unknown_source_set_blocks():
    assert not partial_ok(report(missing=1, active=1), CONFIG, DAY, FINAL)
    assert not partial_ok(report(), {}, DAY, FINAL)


def test_every_deadline_is_before_the_boundary():
    rules = control.policy()
    for name, crons in control.sources().items():
        for slot in control.expected_starts(crons, DAY):
            assert control.source_slot_deadline(name, slot, rules) <= FINAL, name


def test_controller_dispatches_feature_for_mostly_complete_day(monkeypatch):
    monkeypatch.setattr(control, 'readiness', lambda *a: report(missing=1))
    monkeypatch.setattr(control, 'day_closure', lambda *a: None)
    assert control.feature_handoff(CONFIG, [], DAY, FINAL)['dispatch'] == [control.FEATURE]
    assert control.feature_handoff(CONFIG, [], DAY, FINAL - timedelta(hours=1)) is None
