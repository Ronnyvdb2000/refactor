from datetime import date, datetime, timezone
import json
from unittest.mock import Mock, patch

import pytest
import yaml

from maintenance import parameter_weekly_report as weekly


@pytest.mark.parametrize('utc,cron,expected', [
    ('2026-12-14T07:15:00+00:00', '0 7 * * 1', True),
    ('2026-12-14T06:00:00+00:00', '0 6 * * 1', False),
    ('2026-07-06T06:20:00+00:00', '0 6 * * 1', True),
    ('2026-07-06T07:00:00+00:00', '0 7 * * 1', False),
    ('2026-12-13T07:00:00+00:00', '0 7 * * 1', False),
])
def test_exactly_one_local_monday_slot_even_if_runner_is_delayed(utc, cron, expected):
    assert weekly.scheduled_slot(cron, datetime.fromisoformat(utc)) is expected


def saved(tmp_path, day='2026-12-11'):
    (tmp_path / 'project_r2_daily_parameter.json').write_text(
        json.dumps(dict(step='parameter', status='completed')))
    (tmp_path / 'a_par_model_5d_picks.json').write_text(json.dumps([
        dict(ticker='TEST', datum=day, score=.12, koers=12)]))
    (tmp_path / 'parameter_feature_build.json').write_text(json.dumps(
        dict(readiness=dict(source_coverage=dict(status='partial')))))
    return dict(repository='Ronnyvdb2000/refactor', run_id='123', sha='abc')


def test_weekly_preserves_date_horizon_source_and_partial_coverage(tmp_path):
    payload = weekly.build_weekly(tmp_path, saved(tmp_path), today=date(2026, 12, 14))
    assert payload['report_week'] == '2026-W51'
    assert payload['source']['run_id'] == '123'
    assert payload['cards'][0]['selection_date'] == '2026-12-11'
    assert payload['cards'][0]['horizons'][0]['score'] == .12
    assert 'Brondekking gedeeltelijk' in payload['telegram_text']
    assert 'weekoverzicht' in payload['telegram_text']


@pytest.mark.parametrize('day', ['2026-12-01', '2026-12-15'])
def test_stale_or_future_picks_block_weekly_report(tmp_path, day):
    with pytest.raises(ValueError, match='future dated or older'):
        weekly.build_weekly(tmp_path, saved(tmp_path, day), today=date(2026, 12, 14))


def test_archive_failure_or_existing_week_claim_never_sends(tmp_path):
    payload = weekly.build_weekly(tmp_path, saved(tmp_path), today=date(2026, 12, 14))
    for stage in ('archive', 'claim'):
        archive = Mock(bucket='test')
        archive.write.return_value = {'object': 'reference'}
        if stage == 'archive':
            archive.write.side_effect = RuntimeError('storage failure')
        else:
            archive.client.put_object.side_effect = RuntimeError('existing week claim')
        with patch.object(weekly, 'send_telegram_report') as send:
            with pytest.raises(RuntimeError):
                weekly.deliver(payload, archive, tmp_path)
        send.assert_not_called()


def test_archive_claim_send_and_confirmation_order(tmp_path):
    payload = weekly.build_weekly(tmp_path, saved(tmp_path), today=date(2026, 12, 14))
    calls = []
    archive = Mock(bucket='test')
    archive.write.side_effect = lambda value: calls.append('archive') or {'object': 'reference'}
    archive.client.put_object.side_effect = lambda **kw: calls.append(kw['Key'].split('/')[-1])
    with patch.object(weekly, 'send_telegram_report', side_effect=lambda text: calls.append('telegram') or True):
        weekly.deliver(payload, archive, tmp_path)
    assert calls == ['archive', 'claim.json', 'telegram', 'delivery.json']
    assert json.loads((tmp_path / 'parameter_weekly_delivery.json').read_text())['status'] == 'telegram_confirmed'


def test_uncertain_delivery_keeps_claim_and_does_not_confirm(tmp_path):
    payload = weekly.build_weekly(tmp_path, saved(tmp_path), today=date(2026, 12, 14))
    archive = Mock(bucket='test')
    archive.write.return_value = {'object': 'reference'}
    with patch.object(weekly, 'send_telegram_report', return_value=False):
        with pytest.raises(RuntimeError, match='uncertain'):
            weekly.deliver(payload, archive, tmp_path)
    assert archive.client.put_object.call_count == 1
    assert not (tmp_path / 'parameter_weekly_delivery.json').exists()


def test_weekly_route_reads_artifacts_without_scoring_or_database_restore():
    from pathlib import Path
    workflow = yaml.load(Path('.github/workflows/parameter_weekly_cards.yml').read_text(), Loader=yaml.BaseLoader)
    assert len(workflow['on']['schedule']) == 2
    assert workflow['permissions'] == {'contents': 'read', 'actions': 'read'}
    text = str(workflow['jobs'])
    assert 'actions/download-artifact' in text
    assert 'project-r2-writer' not in text
    assert 'SUPABASE_DB_URL' not in text and 'project-postgres' not in text
    assert 'project_r2_run' not in text
