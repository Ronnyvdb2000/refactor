"""Source admission, coverage and alerts agree on exchange-closed daily slots."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from common import source_calendar as market
from common.run_manifest import source_coverage
from maintenance import pipeline_control as control
from maintenance.pipeline_alerts import alerts
from maintenance.refresh_sel_par import expected_starts, partial_ok, readiness
from maintenance.source_recovery import plan as recovery_plan


HOLIDAY = date(2027, 1, 1)
SATURDAY = datetime(2027, 1, 2, 9, tzinfo=timezone.utc)
PRICE = 'run_00db.yml'
CRON = ['55 19 * * 1-5']


def moment(day=HOLIDAY, hour=20):
    return datetime.combine(day, datetime.min.time(), timezone.utc).replace(hour=hour)


@pytest.mark.parametrize('day', [HOLIDAY, SATURDAY.date()])
@pytest.mark.parametrize('workflow', sorted(market.DAILY_PRICE_SOURCES))
def test_closed_exchange_day_is_not_a_daily_price_slot(day, workflow):
    crons = ['0 6 * * *', '0 13 * * *']
    if workflow != 'run_00supervar.yml':
        crons.append('0 20 * * *')
    actual = expected_starts(crons, day, workflow=workflow)
    # Mail includes Tel Aviv, which is open on this particular New Year's Day.
    if day == HOLIDAY and workflow in market.MAIL_SOURCES:
        assert actual == expected_starts(crons, day)
    else:
        assert actual == []


@pytest.mark.parametrize('workflow', [
    'run_01kasstr.yml', 'run_01marktsent.yml', 'run_01hoogl.yml',
    'run_00graham.yml', 'run_01beurssign.yml', 'run_00fisher.yml',
    'run_01volatieledipscan.yml', 'weekly_run.yml', 'weekly_run_x.yml',
    'a_trade.yml', 'a_trade_q.yml', 'unknown.yml',
])
def test_financial_news_weekly_and_unknown_routes_keep_their_own_calendar(workflow):
    crons = ['0 20 * * *']
    assert expected_starts(crons, HOLIDAY, workflow=workflow) == expected_starts(crons, HOLIDAY)


def test_a_mixed_universe_stays_due_when_some_exchanges_are_open():
    # US Independence Day observed; European and Canadian sessions remain.
    assert expected_starts(CRON, date(2027, 7, 5), workflow=PRICE)
    assert expected_starts(CRON, date(2026, 12, 31), workflow=PRICE)


def test_superbot_uses_the_slot_region_and_utc_day(monkeypatch):
    monkeypatch.setattr(market, '_open', lambda exchange, day: exchange == 'XNYS')
    europe = moment(hour=6)
    america = moment(hour=13)
    assert market.closed_source_slot('run_00supervar.yml', europe)
    assert market.closed_source_slot('run_00supervar.yml', america) is None
    # An unreviewed region/time cannot silently remove a required source.
    assert market.closed_source_slot('run_00supervar.yml', moment(hour=20)) is None
    assert market.closed_source_slot(PRICE, europe.astimezone(timezone(timedelta(hours=9)))) is None


def test_calendar_failure_stops_planning_instead_of_skipping_sources(monkeypatch):
    def broken(*args):
        raise RuntimeError('calendar unavailable')
    monkeypatch.setattr(market, '_open', broken)
    with pytest.raises(RuntimeError, match='calendar unavailable'):
        control.automatic_plan({PRICE: CRON}, [], SATURDAY)


def test_source_lists_include_israel_and_australia_and_keep_mail_due_on_january_first():
    assert {'XTAE', 'XASX'} <= set(market.source_calendars('run_00mail.yml', 19))
    assert market.closed_source_slot('run_00mail.yml', moment()) is None
    assert market.closed_source_slot('run_00ultmail.yml', moment()) is None


def test_unknown_instrument_missing_list_or_empty_universe_stays_due(monkeypatch, tmp_path):
    monkeypatch.setattr(market, 'ROOT', tmp_path)
    root = tmp_path / 'data'
    root.mkdir()
    assert market.closed_source_slot(PRICE, moment()) is None
    for number in range(41, 60):
        (root / f'tickers_{number:03d}x.txt').write_text('')
    assert market.closed_source_slot(PRICE, moment()) is None
    path = root / 'tickers_041x.txt'
    path.write_text('UNKNOWN.XX')
    assert market.closed_source_slot(PRICE, moment()) is None
    path.write_text('AAPL; ABI.BR\n# comment\nFILE CREATION TIME ignored')
    assert market.closed_source_slot(PRICE, moment())


def test_saturday_is_not_replaced_by_the_preceding_open_friday():
    assert expected_starts(['0 20 * * *'], date(2027, 1, 8), workflow=PRICE)
    assert expected_starts(['0 20 * * *'], date(2027, 1, 9), workflow=PRICE) == []


def test_holiday_has_no_missing_source_no_expired_alert_and_keeps_skip_evidence():
    config = {PRICE: CRON}
    report = readiness(config, [], HOLIDAY)
    assert report['missing'] == report['active'] == report['failed_sources'] == []
    assert report['market_closed_sources'] == [dict(
        workflow=PRICE, slot='2027-01-01T19:55:00+00:00', policy=market.POLICY)]
    expired = control.expired_source_slots(config, [], SATURDAY, control.policy())
    assert expired == []
    assert alerts(dict(expired_slots=expired), 'success') == []
    coverage = source_coverage(report)
    assert coverage['status'] == 'complete'
    assert coverage['market_closed_sources'] == report['market_closed_sources']


def test_actual_closed_day_attempts_are_not_hidden_or_marked_successful():
    row = dict(id=17, path='.github/workflows/'+PRICE, head_branch='main',
               event='workflow_dispatch', created_at='2027-01-01T19:56:00Z',
               status='in_progress', conclusion=None)
    config = {PRICE: CRON}
    report = readiness(config, [row], HOLIDAY)
    assert report['active'][0]['id'] == 17
    with pytest.raises(ValueError, match='bezig'):
        source_coverage(report)
    assert control.automatic_plan(config, [row], SATURDAY)['dispatch'] == []
    row.update(status='completed', conclusion='failure')
    assert readiness(config, [row], HOLIDAY)['failed_sources'][0]['id'] == 17
    assert source_coverage(readiness(config, [row], HOLIDAY))['status'] == 'partial'


def test_missing_open_day_source_and_its_alert_remain_visible():
    day = date(2027, 1, 4)
    config = {PRICE: CRON}
    assert readiness(config, [], day)['missing']
    expired = control.expired_source_slots(config, [], moment(date(2027, 1, 5), 9), control.policy())
    assert any(item['workflow'] == PRICE for item in expired)
    assert any('Brondeadline verlopen' in message for _, message in alerts(dict(expired_slots=expired), 'success'))


def test_holiday_changes_dispatch_restart_and_partial_denominator_consistently():
    config = {PRICE: CRON}
    assert PRICE not in control.automatic_plan(config, [], SATURDAY)['dispatch']
    intent = dict(day=HOLIDAY, started=SATURDAY.isoformat(), request_id=5)
    assert PRICE not in control.restart_plan(config, [], SATURDAY, intent)['dispatch']
    # One missing financial source among two is 50%, not 10% among holiday scans.
    config = {name: CRON for name in market.DAILY_PRICE_SOURCES - market.MAIL_SOURCES}
    config.update({'run_01kasstr.yml': CRON, 'run_01marktsent.yml': CRON})
    report = dict(missing=['financial'], active=[], failed_sources=[])
    assert not partial_ok(report, config, HOLIDAY, SATURDAY.replace(hour=17))


def test_fresh_price_recovery_does_not_restart_on_a_closed_day():
    row = dict(id=17, path='.github/workflows/'+PRICE, head_branch='main',
               head_repository={'full_name': 'owner/repo'}, event='workflow_dispatch',
               created_at='2027-01-01T19:56:00Z', updated_at='2027-01-01T20:00:00Z',
               status='completed', conclusion='failure', run_attempt=1)
    assert recovery_plan({PRICE: CRON}, [row], SATURDAY, control.policy(), 'owner/repo') is None


@pytest.mark.parametrize('bad', [None, {}, [dict(workflow=PRICE, slot='not-a-date', policy=market.POLICY)]])
def test_invalid_closed_slot_evidence_cannot_enter_a_release(bad):
    with pytest.raises(ValueError, match='bronkalender'):
        source_coverage(dict(missing=[], active=[], failed_sources=[], market_closed_sources=bad))


def test_read_only_planners_install_the_pinned_calendar_dependency():
    for filename, job in [('pipeline_control.yml', 'control'),
                          ('refresh_sel_par.yml', 'source-preflight'),
                          ('project_cutover_readiness.yml', 'inspect')]:
        doc = yaml.load((Path('.github/workflows')/filename).read_text(), Loader=yaml.BaseLoader)
        assert any('pip install' in step.get('run', '') and '-r requirements-source-planning.txt' in step['run']
                   for step in doc['jobs'][job]['steps'])
