"""Weekly catch-up must not repeat work or bypass input/publication guards."""
from datetime import datetime, timezone
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from maintenance import weekly_model_preflight as gate
from maintenance import model_workflow_notice as notice
from maintenance import resolve_feature_manifest as resolver

NOW = datetime(2026, 12, 13, 5, tzinfo=timezone.utc)
EXPECTED = dict(source_run_id='9', source_run_attempt='2', source_sha='a'*40)


def response(data):
    result = Mock()
    result.json.return_value = data
    return result


def run(identity=3, day='2026-12-13T04:00:00Z'):
    return dict(id=identity, head_branch='main', head_repository=dict(full_name='o/r'),
                conclusion='success', status='completed', created_at=day)


@pytest.mark.parametrize('stamp,expected', [
    ('2026-12-13T02:14:00+00:00', '2026-12-13T02:15:00+00:00'),
    ('2026-12-13T02:15:00+00:00', '2026-12-13T02:15:00+00:00'),
    ('2026-12-19T23:59:00+00:00', '2026-12-13T02:15:00+00:00'),
])
def test_due_boundary_is_weekly_and_utc(stamp, expected):
    assert gate.weekly_slot(datetime.fromisoformat(stamp), 2).isoformat() == expected


@pytest.mark.parametrize('result,done', [('success', True), ('skipped', False), ('failure', False)])
def test_only_completed_training_satisfies_the_week(result, done):
    session = Mock()
    session.get.side_effect = [response(dict(workflow_runs=[run()])),
                              response(dict(total_count=1, jobs=[dict(name='train', conclusion=result)]))]
    assert gate.completed_week(session, 'o/r', 'a b.yml', ['train'],
                               gate.weekly_slot(NOW, 2), 8) is done
    assert 'a%20b.yml' in session.get.call_args_list[0].args[0]


def test_prior_week_and_current_run_cannot_satisfy_week():
    session = Mock()
    session.get.return_value = response(dict(workflow_runs=[run(8), run(7, '2026-12-06T04:00:00Z')]))
    assert not gate.completed_week(session, 'o/r', 'x.yml', ['train'], gate.weekly_slot(NOW, 2), 8)
    assert session.get.call_count == 1


def test_history_api_failure_does_not_admit_training():
    session = Mock()
    session.get.side_effect = RuntimeError('unavailable')
    with pytest.raises(RuntimeError):
        gate.completed_week(session, 'o/r', 'x.yml', ['train'], gate.weekly_slot(NOW, 2), 8)


def env():
    return dict(WEEKLY_HOUR='2', WEEKLY_WORKFLOW='x.yml', WEEKLY_JOB_NAMES='train',
                GITHUB_REPOSITORY='o/r', GITHUB_RUN_ID='8', GITHUB_EVENT_NAME='workflow_run',
                FEATURE_EXPECTED_RUN_ID='9')


def test_already_done_skips_feature_fetch_and_training(monkeypatch):
    monkeypatch.setattr(gate, 'completed_week', lambda *a: True)
    resolve = Mock(side_effect=AssertionError('must not fetch feature input'))
    monkeypatch.setattr(resolver, 'resolve', resolve)
    assert gate.prepare(Mock(), env(), NOW) == dict(due='false')
    resolve.assert_not_called()


def test_failed_input_stays_blocked_then_next_completion_can_proceed(monkeypatch):
    monkeypatch.setattr(gate, 'completed_week', lambda *a: False)
    resolve = Mock(side_effect=ValueError('Featurebouw niet geslaagd'))
    monkeypatch.setattr(resolver, 'resolve', resolve)
    with pytest.raises(ValueError, match='niet geslaagd'):
        gate.prepare(Mock(), env(), NOW)
    payload = dict(schema_version=1, status='ready', selection_cutoff='2026-12-12',
                   generated_at=NOW.isoformat(), rows_written=1,
                   rows_by_date={'2026-12-12': 1}, **EXPECTED)
    resolve.side_effect = None
    resolve.return_value = (json.dumps(payload).encode(), EXPECTED)
    assert gate.prepare(Mock(), env(), NOW) == dict(due='true', **EXPECTED)
    assert resolve.call_args.args[2] == '9'
    payload['rows_written'] = 5
    resolve.return_value = (json.dumps(payload).encode(), EXPECTED)
    with pytest.raises(ValueError, match='ongeldig'):
        gate.prepare(Mock(), env(), NOW)


def test_manual_execution_bypasses_weekly_gate_but_keeps_feature_checks(monkeypatch):
    monkeypatch.setattr(gate, 'completed_week', Mock(side_effect=AssertionError('not automatic')))
    monkeypatch.setattr(resolver, 'resolve', Mock(side_effect=ValueError('bad input')))
    with pytest.raises(ValueError, match='bad input'):
        gate.prepare(Mock(), dict(env(), GITHUB_EVENT_NAME='workflow_dispatch'), NOW)


@pytest.mark.parametrize('result,admitted', [('skipped', False), ('success', True)])
def test_evaluation_ignores_noop_weekly_completion(tmp_path, result, admitted):
    event = run()
    event['name'] = 'CatBoost V1 - wekelijkse kandidaat-evaluatie'
    path = tmp_path/'event.json'
    path.write_text(json.dumps(dict(workflow_run=event)))
    session = Mock()
    session.get.return_value = response(dict(total_count=1, jobs=[dict(name='evaluate-r2', conclusion=result)]))
    assert gate.consumer_ready(session, dict(env(), GITHUB_EVENT_PATH=str(path))) is admitted


def test_telegram_failure_never_prints_secret_and_remains_visible(monkeypatch, capsys, tmp_path):
    for key, value in dict(GITHUB_WORKFLOW='Weekly', GITHUB_REPOSITORY='o/r', GITHUB_RUN_ID='8',
                           TELEGRAM_TOKEN='secret-value', TELEGRAM_CHAT_ID='secret-chat',
                           PREFLIGHT_RESULT='failure', GITHUB_STEP_SUMMARY=str(tmp_path/'summary')).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(notice, 'urlopen', Mock(side_effect=RuntimeError('secret-value')))
    with pytest.raises(SystemExit):
        notice.main()
    output = capsys.readouterr().out + (tmp_path/'summary').read_text()
    assert 'secret-value' not in output and 'secret-chat' not in output
    assert 'niet bevestigd' in output and 'Geblokkeerd' in output


def test_confirmed_telegram_receipt_is_reported(monkeypatch, capsys):
    for key, value in dict(GITHUB_WORKFLOW='Weekly', GITHUB_REPOSITORY='o/r', GITHUB_RUN_ID='8',
                           TELEGRAM_TOKEN='token', TELEGRAM_CHAT_ID='chat').items():
        monkeypatch.setenv(key, value)
    from io import BytesIO
    reply = BytesIO(b'{"ok": true}')
    reply.status = 200
    monkeypatch.setattr(notice, 'urlopen', Mock(return_value=reply))
    notice.main()
    assert 'Telegram-foutmelding bevestigd.' in capsys.readouterr().out


@pytest.mark.parametrize('filename', ['run_02XLightGBM V2 Trading.yml', 'catboostV1_gecontroleerd.yml',
                                     'run_02xgboostV3.yml', 'run_02xgboostV4.yml',
                                     'a_meta_model.yml', 'a_meta_labeling_classifier.yml'])
def test_weekly_workflows_pin_source_before_backend_or_writer_queue(filename):
    workflow = yaml.load((Path('.github/workflows')/filename).read_text(), Loader=yaml.BaseLoader)
    assert workflow['on']['workflow_run']['workflows'] == ['sel_par - dagelijkse onderzoekstabel']
    assert workflow['concurrency']['cancel-in-progress'] == 'false'
    jobs = workflow['jobs']
    early = jobs['feature-preflight']
    assert 'concurrency' not in early and 'R2_ACCESS' not in json.dumps(early)
    assert 'SUPABASE_DB_URL' not in json.dumps(early)
    assert 'head_repository.full_name == github.repository' in early['if']
    assert "workflow_run.conclusion == 'success'" in early['if']
    assert jobs['backend']['needs'] == 'feature-preflight'
    for name, job in jobs.items():
        if name in ('backend', 'feature-preflight', 'notify-failure'): continue
        assert job['needs'] == 'backend'
        assert job['env']['FEATURE_EXPECTED_RUN_ID'] == '${{ needs.backend.outputs.source_run_id }}'
        assert job['env']['FEATURE_EXPECTED_RUN_ATTEMPT'] == '${{ needs.backend.outputs.source_run_attempt }}'
        assert job['env']['FEATURE_EXPECTED_SHA'] == '${{ needs.backend.outputs.source_sha }}'
        if name.endswith('-r2'):
            assert job['concurrency']['group'] == 'project-r2-writer'
            assert 'maintenance.project_r2_daily_step' in json.dumps(job)
    alert = jobs['notify-failure']
    assert "contains(needs.*.result, 'failure')" in alert['if']
    assert 'concurrency' not in alert
    assert 'R2_ACCESS' not in json.dumps(alert)


@pytest.mark.parametrize('filename', ['run_02xgboostV3.yml', 'run_02xgboostV4.yml',
                                     'a_meta_model.yml', 'a_meta_labeling_classifier.yml'])
def test_other_training_workflows_check_before_restore_and_report_failure(filename):
    jobs = yaml.load((Path('.github/workflows')/filename).read_text(), Loader=yaml.BaseLoader)['jobs']
    steps = next(j['steps'] for name, j in jobs.items() if name.endswith('-r2'))
    check = next(i for i,s in enumerate(steps) if 'maintenance.feature_preflight' in s.get('run',''))
    restore = next(i for i,s in enumerate(steps) if s.get('uses') == './.github/actions/project-r2-module')
    assert check < restore
    assert 'concurrency' not in jobs['notify-failure']


def test_sunday_feature_completion_before_due_time_does_not_run(monkeypatch):
    monkeypatch.setattr(gate, 'completed_week', Mock(side_effect=AssertionError('not due')))
    assert gate.prepare(Mock(), env(), NOW.replace(hour=1)) == dict(due='false')


def test_manual_partial_horizon_run_does_not_consume_automatic_week():
    session = Mock()
    session.get.return_value = response(dict(workflow_runs=[dict(run(), event='workflow_dispatch')]))
    assert not gate.completed_week(session, 'o/r', 'x.yml', ['train'], gate.weekly_slot(NOW, 2), 8)
    assert session.get.call_count == 1


@pytest.mark.parametrize('cadence,stamp,hour,minute,expected', [
    ('daily', '2026-12-14T00:36:00+00:00', 23, 0, '2026-12-13T23:00:00+00:00'),
    ('daily', '2026-12-14T22:59:00+00:00', 23, 0, '2026-12-13T23:00:00+00:00'),
    ('daily', '2026-12-14T23:00:00+00:00', 23, 0, '2026-12-14T23:00:00+00:00'),
    ('weekdays', '2026-12-12T00:36:00+00:00', 22, 30, '2026-12-11T22:30:00+00:00'),
    ('weekdays', '2026-12-14T22:29:00+00:00', 22, 30, '2026-12-11T22:30:00+00:00'),
    ('weekdays', '2026-12-14T22:30:00+00:00', 22, 30, '2026-12-14T22:30:00+00:00'),
    ('weekly', '2026-12-13T03:59:00+00:00', 4, 0, '2026-12-13T04:00:00+00:00'),
    ('weekly', '2026-12-13T05:00:00+00:00', 5, 0, '2026-12-13T05:00:00+00:00'),
])
def test_original_daily_weekday_and_weekly_boundaries(cadence, stamp, hour, minute, expected):
    assert gate.model_slot(datetime.fromisoformat(stamp), cadence, hour, minute).isoformat() == expected


def input_payload(day):
    return dict(schema_version=1, status='ready', selection_cutoff=day,
                generated_at=NOW.isoformat(), rows_written=1,
                rows_by_date={day: 1}, **EXPECTED)


@pytest.mark.parametrize('cadence,hour,minute,day,expected', [
    ('daily', '23', '0', '2026-12-12', True),
    ('daily', '23', '0', '2026-12-11', 'old'),
    ('weekdays', '22', '30', '2026-12-11', True),
    ('weekdays', '22', '30', '2026-12-12', False),
])
def test_daily_catchup_uses_the_planned_feature_day(monkeypatch, cadence, hour, minute, day, expected):
    monkeypatch.setattr(gate, 'completed_week', lambda *a: False)
    resolve = Mock(return_value=(json.dumps(input_payload(day)).encode(), EXPECTED))
    monkeypatch.setattr(resolver, 'resolve', resolve)
    values = dict(env(), MODEL_CADENCE=cadence, MODEL_HOUR=hour, MODEL_MINUTE=minute)
    if expected == 'old':
        with pytest.raises(ValueError, match='ouder dan de geplande modeldag'):
            gate.prepare(Mock(), values, NOW)
    else:
        outputs = gate.prepare(Mock(), values, NOW)
        assert outputs['due'] == str(expected).lower()
        if expected:
            assert all(outputs[k] == v for k,v in EXPECTED.items())


@pytest.mark.parametrize('cadence', ['daily', 'weekdays', 'weekly'])
def test_successful_period_skips_repeated_feature_events(monkeypatch, cadence):
    monkeypatch.setattr(gate, 'completed_week', lambda *a: True)
    fetch = Mock(side_effect=AssertionError('period already complete'))
    monkeypatch.setattr(resolver, 'resolve', fetch)
    assert gate.prepare(Mock(), dict(env(), MODEL_CADENCE=cadence), NOW) == dict(due='false')
    fetch.assert_not_called()


def test_code_push_keeps_explicit_training_but_does_not_skip_feature_validation(monkeypatch):
    monkeypatch.setattr(gate, 'completed_week', Mock(side_effect=AssertionError('explicit code update')))
    monkeypatch.setattr(resolver, 'resolve', Mock(side_effect=ValueError('bad input')))
    with pytest.raises(ValueError, match='bad input'):
        gate.prepare(Mock(), dict(env(), GITHUB_EVENT_NAME='push'), NOW)


@pytest.mark.parametrize('name', ['A Meta-labeling Classifier', 'XLightGBM V2 Trading Model',
                                 'CatBoost V1 - wekelijkse kandidaat-evaluatie'])
def test_all_gated_evaluation_sources_ignore_noop_completions(tmp_path, name):
    event = dict(run(), name=name)
    path = tmp_path/'event.json'
    path.write_text(json.dumps(dict(workflow_run=event)))
    session = Mock()
    session.get.return_value = response(dict(total_count=1, jobs=[dict(name='feature-preflight', conclusion='success')]))
    assert not gate.consumer_ready(session, dict(env(), GITHUB_EVENT_PATH=str(path)))


@pytest.mark.parametrize('filename,cadence,hour,minute,cron', [
    ('run_02xgboostV3.yml', 'daily', '23', '0', '0 23 * * *'),
    ('run_02xgboostV4.yml', 'weekly', '4', '0', '0 4 * * 0'),
    ('a_meta_model.yml', 'weekdays', '22', '30', '30 22 * * 1-5'),
    ('a_meta_labeling_classifier.yml', 'weekly', '5', '0', '0 5 * * 0'),
])
def test_automated_models_keep_frequency_and_failure_notifications(filename, cadence, hour, minute, cron):
    workflow = yaml.load((Path('.github/workflows')/filename).read_text(), Loader=yaml.BaseLoader)
    assert workflow['on']['schedule'] == [dict(cron=cron)]
    assert 'workflow_dispatch' in workflow['on']
    assert '${{ github.ref }}' not in workflow['concurrency']['group']
    jobs = workflow['jobs']
    check = next(s for s in jobs['feature-preflight']['steps'] if s.get('id') == 'prepare')
    assert check['env']['MODEL_CADENCE'] == cadence
    assert check['env']['MODEL_HOUR'] == hour and check['env']['MODEL_MINUTE'] == minute
    assert check['env']['FEATURE_EXPECTED_RUN_ID'] == '${{ github.event.workflow_run.id }}'
    assert 'feature-preflight' in jobs['notify-failure']['needs']
    assert jobs['notify-failure']['steps'][-1]['env']['PREFLIGHT_RESULT'] == '${{ needs.feature-preflight.result }}'
    for key in ('source_run_id', 'source_run_attempt', 'source_sha'):
        assert key in jobs['backend']['outputs']


def test_classifier_manual_options_remain_available_and_silent_really_stays_silent():
    workflow = yaml.load(Path('.github/workflows/a_meta_labeling_classifier.yml').read_text(), Loader=yaml.BaseLoader)
    inputs = workflow['on']['workflow_dispatch']['inputs']
    assert set(inputs) == {'horizon','threshold','model','strategieen','train_tot','geen_db_write','geen_notify'}
    assert "geen_notify != 'true'" in workflow['jobs']['notify-failure']['if']


def test_new_day_is_not_trained_once_as_catchup_and_again_in_its_own_slot(monkeypatch):
    now = datetime(2026, 12, 14, 22, 45, tzinfo=timezone.utc)
    payload = input_payload('2026-12-14')
    payload['generated_at'] = now.isoformat()
    monkeypatch.setattr(gate, 'completed_week', lambda *a: False)
    monkeypatch.setattr(resolver, 'resolve', Mock(return_value=(json.dumps(payload).encode(), EXPECTED)))
    values = dict(env(), MODEL_CADENCE='daily', MODEL_HOUR='23', MODEL_MINUTE='0')
    assert gate.prepare(Mock(), values, now) == dict(due='false')
    assert gate.prepare(Mock(), values, now.replace(hour=23)) == dict(due='false')
    assert gate.prepare(Mock(), values, now.replace(day=15, hour=0)) == dict(due='true', **EXPECTED)


@pytest.mark.parametrize('cadence,hour', [('daily', '23'), ('weekdays', '22')])
def test_evening_schedule_waits_until_utc_day_can_be_published(monkeypatch, capsys, cadence, hour):
    monkeypatch.setattr(gate, 'completed_week', lambda *a: False)
    fetch = Mock(side_effect=AssertionError('today cannot have a production manifest yet'))
    monkeypatch.setattr(resolver, 'resolve', fetch)
    values = dict(env(), MODEL_CADENCE=cadence, MODEL_HOUR=hour, MODEL_MINUTE='0',
                  GITHUB_EVENT_NAME='schedule')
    now = datetime(2026, 12, 21, 23, tzinfo=timezone.utc)
    assert gate.prepare(Mock(), values, now) == dict(due='false')
    assert 'wachten op afgesloten UTC-modeldag 2026-12-21' in capsys.readouterr().out
    fetch.assert_not_called()


def test_incident_old_manifest_blocks_then_matching_feature_resumes(monkeypatch):
    monkeypatch.setattr(gate, 'completed_week', lambda *a: False)
    now = datetime(2026, 12, 22, 3, 38, tzinfo=timezone.utc)
    payload = input_payload('2026-12-20')
    payload['generated_at'] = '2026-12-21T18:12:39+00:00'
    resolve = Mock(return_value=(json.dumps(payload).encode(), EXPECTED))
    monkeypatch.setattr(resolver, 'resolve', resolve)
    values = dict(env(), MODEL_CADENCE='daily', MODEL_HOUR='23', MODEL_MINUTE='0',
                  GITHUB_EVENT_NAME='schedule')
    with pytest.raises(ValueError) as error:
        gate.prepare(Mock(), values, now)
    for detail in ('verwacht=2026-12-21', 'cutoff=2026-12-20',
                   'gegenereerd=2026-12-21T18:12:39+00:00', 'bronrun=9', 'poging=2'):
        assert detail in str(error.value)
    fresh = input_payload('2026-12-21')
    fresh['generated_at'] = now.isoformat()
    resolve.return_value = (json.dumps(fresh).encode(), EXPECTED)
    outputs = gate.prepare(Mock(), dict(values, GITHUB_EVENT_NAME='workflow_run'), now)
    assert outputs == dict(due='true', **EXPECTED)


@pytest.mark.parametrize('conclusion',['failure','timed_out','cancelled','skipped'])
def test_push_waits_for_trusted_failed_feature_without_consuming_model_period(capsys,conclusion):
    session=Mock()
    feature=dict(id=51102085866,workflow_id=123,status='completed',conclusion=conclusion,
                 head_branch='main',head_repository=dict(full_name='o/r'))
    session.get.side_effect=[response(dict(id=123)),response(dict(workflow_runs=[feature]))]
    outputs=gate.prepare(session,dict(env(),GITHUB_EVENT_NAME='push',FEATURE_EXPECTED_RUN_ID=''),NOW)
    assert outputs==dict(due='false')
    assert session.get.call_count==2  # no artifact fallback, database or admission
    text=capsys.readouterr().out
    assert '51102085866' in text and 'geen training uitgevoerd' in text


@pytest.mark.parametrize('changes',[
    dict(head_branch='other'),dict(head_repository=dict(full_name='foreign/repo')),
    dict(workflow_id=999),dict(status='in_progress'),dict(conclusion=None)])
def test_push_never_treats_invalid_provenance_or_unknown_result_as_waiting(changes):
    session=Mock()
    feature=dict(id=9,workflow_id=123,status='completed',conclusion='failure',
                 head_branch='main',head_repository=dict(full_name='o/r'))
    feature.update(changes)
    session.get.side_effect=[response(dict(id=123)),response(dict(workflow_runs=[feature]))]
    with pytest.raises(ValueError) as error:
        gate.prepare(session,dict(env(),GITHUB_EVENT_NAME='push',FEATURE_EXPECTED_RUN_ID=''),NOW)
    assert not isinstance(error.value,resolver.FeatureBuildUnavailable)


def test_manual_input_check_still_reports_trusted_feature_failure(monkeypatch):
    monkeypatch.setattr(resolver,'resolve',Mock(side_effect=resolver.FeatureBuildUnavailable(9,'failure')))
    with pytest.raises(resolver.FeatureBuildUnavailable):
        gate.prepare(Mock(),dict(env(),GITHUB_EVENT_NAME='workflow_dispatch'),NOW)
