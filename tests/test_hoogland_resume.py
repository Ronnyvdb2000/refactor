"""Resume a real daily engine without provider re-reads or partial publication."""
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from common.source_manifest import digest
from maintenance import project_r2_hoogland_source as adapter
from maintenance import project_r2_source_live as source
from maintenance import source_scan_checkpoint as checkpoint
from strats import bot_01hoogl as bot

NOW = datetime(2026, 12, 18, 10, tzinfo=timezone.utc)


class Clock(datetime):
    current = NOW

    @classmethod
    def now(cls, tz=None):
        return cls.current if tz else cls.current.replace(tzinfo=None)


def signal(ticker, price=20.):
    return bot.HooglSignaal(ticker=ticker, price=price, score=6, roe_pct=20.,
        terugverdienperiode=5., forward_pe=10., verwachte_winstgroei_pct=20.,
        div_yield=float('nan'), market_cap=1e9, analisten_count=3,
        roe_label='ok', terugverdien_label='ok', fwd_pe_label='ok', groei_label='ok',
        marktkap_label='ok', analisten_label='ok', price_currency='USD',
        market_cap_usd=1e9, quote_date='2026-12-18')


@pytest.fixture
def scan(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    Clock.current = NOW
    for module in (adapter, checkpoint, source):
        monkeypatch.setattr(module, 'datetime', Clock)
    for key, value in dict(GITHUB_SHA='code', GITHUB_RUN_ID='42', GITHUB_RUN_ATTEMPT='1').items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv('SOURCE_RESUME_RUN_ID', raising=False)
    monkeypatch.delenv('SOURCE_PIPELINE_SLOT', raising=False)
    monkeypatch.setattr(source, 'require_backend', lambda: None)
    monkeypatch.setattr(bot, 'bouw_bestandslijst', lambda suffix: ['list'])
    monkeypatch.setattr(bot, 'load_tickers_from_file', lambda name: ['A', 'B'])
    monkeypatch.setattr(bot, 'label_voor', lambda name: 'TEST')
    monkeypatch.setattr(bot, 'today_str', lambda: str(Clock.current.date()))
    monkeypatch.setattr(bot.time, 'sleep', lambda seconds: None)
    for name in ('log_selectie', 'send_telegram_report', 'send_email'):
        monkeypatch.setattr(bot, name, Mock(side_effect=AssertionError('No database or external delivery')))
    from common import project_db
    monkeypatch.setattr(project_db, 'connect', Mock(side_effect=AssertionError('No database')))
    analyse = Mock(side_effect=[(signal('A'), False), (None, True)])
    monkeypatch.setattr(bot, 'analyse_met_herpoging', analyse)
    return analyse


def pause(scan):
    with pytest.raises(checkpoint.PreparationPaused, match='no publication'):
        source.prepare('hoogl')
    assert checkpoint.CHECKPOINT.exists()
    assert not source.PATH.exists() and not source.RECEIPT.exists()
    return json.loads(checkpoint.CHECKPOINT.read_text())


def resume(monkeypatch, saved, now=NOW+timedelta(hours=1)):
    checkpoint.RESUME.parent.mkdir(exist_ok=True)
    checkpoint.RESUME.write_text(json.dumps(saved))
    checkpoint.CONTEXT.write_text(json.dumps(dict(identity=saved['payload']['identity'])))
    monkeypatch.setenv('SOURCE_RESUME_RUN_ID', '42')
    monkeypatch.setenv('GITHUB_RUN_ID', '43')
    Clock.current = now


def test_pause_never_publishes_and_resume_reuses_exact_observation(scan, monkeypatch):
    saved = pause(scan)
    old = saved['payload']['records']['A']
    assert saved['payload']['resume_after'] == (NOW+timedelta(hours=1)).isoformat()
    resume(monkeypatch, saved)
    scan.reset_mock()
    scan.side_effect = [(signal('B', 30.), False)]
    source.prepare('hoogl')
    assert [call.args[0] for call in scan.call_args_list] == ['B']
    payload = json.loads(source.PATH.read_text())['payload']
    assert payload['scan_complete'] is True
    by_ticker = {row['ticker']: row for row in payload['rows']}
    assert by_ticker['A']['koers'] == 20. and by_ticker['B']['koers'] == 30.
    assert by_ticker['A']['parameters']['source_observed_at'] == old['observed_at']
    assert by_ticker['A']['parameters']['source_available_at'] == Clock.current.isoformat()
    assert by_ticker['A']['parameters']['source_origin_run_id'] == '42'
    assert payload['scan_report']['resumed_observations'] == 1
    assert payload['scan_report']['new_observations'] == 1
    assert not checkpoint.CHECKPOINT.exists()
    bot.log_selectie.assert_not_called()
    bot.send_telegram_report.assert_not_called()
    bot.send_email.assert_not_called()


def test_unusable_observation_is_not_fetched_again(scan, monkeypatch):
    scan.side_effect = [(None, False), (None, True)]
    saved = pause(scan)
    assert saved['payload']['records']['A']['signal'] is None
    resume(monkeypatch, saved)
    scan.reset_mock(); scan.side_effect = [(signal('B'), False)]
    source.prepare('hoogl')
    assert [call.args[0] for call in scan.call_args_list] == ['B']
    assert [row['ticker'] for row in json.loads(source.PATH.read_text())['payload']['rows']] == ['B']


@pytest.mark.parametrize('change', ['early', 'next_day', 'sha', 'config', 'universe', 'policy',
                                    'digest', 'identity', 'future_observation', 'wrong_ticker'])
def test_invalid_resume_fails_before_provider_or_publication(scan, monkeypatch, change):
    saved = pause(scan)
    when = NOW+timedelta(hours=1)
    if change == 'early': when -= timedelta(seconds=1)
    if change == 'next_day': when += timedelta(days=1)
    if change == 'config': saved['payload']['inputs']['config']['top_n'] = 999
    if change == 'universe': saved['payload']['inputs']['universe'][0]['tickers'] = ['OTHER']
    if change == 'policy': saved['payload']['inputs']['corporate_policy'] = 'changed'
    if change == 'identity': saved['payload']['identity']['GITHUB_RUN_ID'] = '99'
    if change == 'future_observation':
        saved['payload']['records']['A']['observed_at'] = (NOW+timedelta(minutes=1)).isoformat()
    if change == 'wrong_ticker': saved['payload']['records']['A']['signal']['ticker'] = 'WRONG'
    saved['sha256'] = 'wrong' if change == 'digest' else digest(saved['payload'])
    resume(monkeypatch, saved, now=when)
    if change == 'sha': monkeypatch.setenv('GITHUB_SHA', 'different-code')
    scan.reset_mock()
    with pytest.raises(ValueError): source.prepare('hoogl')
    scan.assert_not_called()
    assert not source.PATH.exists() and not source.RECEIPT.exists()


def test_non_rate_provider_error_cannot_publish_partial_selections(scan):
    scan.side_effect = [(signal('A'), False), RuntimeError('synthetic unavailable')]
    with pytest.raises(ValueError, match='no publication'): source.prepare('hoogl')
    assert not source.PATH.exists() and not source.RECEIPT.exists()
    assert not checkpoint.CHECKPOINT.exists()


def test_repeated_limit_preserves_records_and_origin(scan, monkeypatch):
    saved = pause(scan)
    resume(monkeypatch, saved)
    scan.reset_mock(); scan.side_effect = [(None, True)]
    again = pause(scan)
    assert again['payload']['records'] == saved['payload']['records']
    assert again['payload']['origin_identity'] == saved['payload']['origin_identity']
    assert again['payload']['identity']['GITHUB_RUN_ID'] == '43'
    assert [call.args[0] for call in scan.call_args_list] == ['B']


def run_metadata():
    return dict(id=42, head_branch='main', head_sha='code', path='.github/workflows/run_01hoogl.yml',
                event='workflow_dispatch', status='completed', conclusion='failure', run_attempt=1,
                created_at=NOW.isoformat())


def job_metadata():
    return dict(total_count=4, jobs=[dict(name=name, status='completed', conclusion=conclusion)
        for name, conclusion in [('prepare-source-r2','failure'), ('bot-01hoogl-r2','skipped'),
                                 ('report-source-r2','skipped'), ('bot-01hoogl','skipped')]])


def opener_for(run, jobs):
    responses = iter([run, jobs])
    return Mock(side_effect=lambda *args, **kwargs: io.BytesIO(json.dumps(next(responses)).encode()))


def test_resume_provenance_requires_unpublished_main_run(scan, monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID', '43')
    opener = opener_for(run_metadata(), job_metadata())
    context = checkpoint.verified_run('owner/repo', 'offline-token', '42', now=NOW, opener=opener)
    assert context['artifact_name'] == 'source-hoogl-resume-42-1'
    assert context['identity']['GITHUB_RUN_ID'] == '42'
    assert opener.call_count == 2


@pytest.mark.parametrize('change', ['sha', 'branch', 'path', 'event', 'conclusion', 'status',
                                    'rerun', 'future_run', 'jobs_truncated', 'published', 'report_attempted',
                                    'publication_uncertain', 'job_missing'])
def test_unsafe_provenance_rejected(scan, monkeypatch, change):
    monkeypatch.setenv('GITHUB_RUN_ID', '43')
    run, jobs = run_metadata(), job_metadata()
    if change == 'sha': run['head_sha'] = 'other'
    if change == 'branch': run['head_branch'] = 'feature'
    if change == 'path': run['path'] = '.github/workflows/other.yml'
    if change == 'event': run['event'] = 'pull_request'
    if change == 'conclusion': run['conclusion'] = 'success'
    if change == 'status': run['status'] = 'in_progress'
    if change == 'rerun': run['run_attempt'] = 2
    if change == 'future_run': run['created_at'] = (NOW+timedelta(days=1)).isoformat()
    if change == 'jobs_truncated': jobs['total_count'] = 101
    if change == 'published': jobs['jobs'][1]['conclusion'] = 'success'
    if change == 'report_attempted': jobs['jobs'][2]['conclusion'] = 'failure'
    if change == 'publication_uncertain': jobs['jobs'][1]['status'] = 'in_progress'
    if change == 'job_missing': jobs['jobs'] = jobs['jobs'][:-1]; jobs['total_count'] = 3
    with pytest.raises(ValueError):
        checkpoint.verified_run('owner/repo', 'offline-token', '42', now=NOW,
                                opener=opener_for(run, jobs))


@pytest.mark.parametrize('run_id', ['0', '-1', '../42', '42\n', '42;echo bad'])
def test_invalid_run_id_makes_no_request(scan, run_id):
    opener = Mock()
    with pytest.raises(ValueError):
        checkpoint.verified_run('owner/repo', 'offline-token', run_id, now=NOW, opener=opener)
    opener.assert_not_called()


def test_workflow_downloads_only_verified_checkpoint_and_saves_pauses_always():
    workflow = yaml.load(Path(__file__).resolve().parents[1].joinpath(
        '.github/workflows/run_01hoogl.yml').read_text(), Loader=yaml.BaseLoader)
    job = workflow['jobs']['prepare-source-r2']
    assert job['permissions']['actions'] == 'read'
    steps = job['steps']
    verify = next(i for i, step in enumerate(steps) if step.get('id') == 'resume')
    download = steps[verify+1]
    assert download['with']['name'] == '${{ steps.resume.outputs.artifact_name }}'
    assert download['with']['run-id'] == '${{ inputs.resume_run_id }}'
    save = next(step for step in steps if 'source-hoogl-resume-' in str(step.get('with',{})))
    assert 'always()' in save['if']
    assert workflow['jobs']['bot-01hoogl-r2']['needs'] == ['backend', 'prepare-source-r2']
    guard = next(step for step in workflow['jobs']['backend']['steps']
                 if step.get('name') == 'Reject checkpoint resume outside the R2 route')
    assert "steps.select.outputs.backend != 'r2'" in guard['if']


def test_old_preparation_is_removed_when_new_collection_pauses(scan):
    source.PATH.parent.mkdir(exist_ok=True)
    source.PATH.write_text('{"old":"result"}')
    pause(scan)
    assert not source.PATH.exists()


def test_current_rerun_cannot_fetch_resume_artifacts(scan, monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT', '2')
    opener = Mock()
    with pytest.raises(ValueError, match='not a rerun'):
        checkpoint.verified_run('owner/repo', 'offline-token', '41', now=NOW, opener=opener)
    opener.assert_not_called()


def test_current_rerun_cannot_start_fresh_provider_requests(scan, monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT', '2')
    with pytest.raises(ValueError, match='not a rerun'):
        source.prepare('hoogl')
    scan.assert_not_called()
    assert not source.PATH.exists()


def test_earlier_queued_run_cannot_reclassify_an_old_source_day(scan, monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID', '43')
    run = run_metadata()
    run['created_at'] = (NOW-timedelta(days=1)).isoformat()
    with pytest.raises(ValueError, match='same-day'):
        checkpoint.verified_run('owner/repo', 'offline-token', '42', now=NOW,
                                opener=opener_for(run, job_metadata()))


@pytest.mark.parametrize('existing', ['other_decision', 'legacy'])
def test_day_snapshot_guard_blocks_replacement_and_additions(scan, existing):
    scan.side_effect = [(signal('A'), False), (signal('B'), False)]
    source.prepare('hoogl')
    payload = json.loads(source.PATH.read_text())['payload']
    available = payload['scan_report']['available_at']
    records = [('A', payload['day'], 'TEST', '42', available),
               ('B', payload['day'], 'TEST', '42', available)]
    if existing == 'other_decision': records[0] = ('A', payload['day'], 'TEST', '41', 'earlier')
    if existing == 'disjoint': records[0] = ('OTHER', payload['day'], 'TEST', '42', available)
    if existing == 'partial': records = records[:1]
    if existing == 'legacy': records[0] = ('A', payload['day'], 'TEST', None, None)
    cursor = Mock(); cursor.fetchall.return_value = records
    rows = [] if existing == 'empty_new_decision' else payload['rows']
    with pytest.raises(ValueError, match='day snapshot'):
        adapter.guard_publication(cursor, payload, rows)


def test_day_snapshot_guard_allows_exact_replay_and_initial_publication(scan):
    scan.side_effect = [(signal('A'), False), (signal('B'), False)]
    source.prepare('hoogl')
    payload = json.loads(source.PATH.read_text())['payload']
    available = payload['scan_report']['available_at']
    cursor = Mock()
    cursor.fetchall.return_value = []
    adapter.guard_publication(cursor, payload, payload['rows'])
    cursor.fetchall.return_value = [(row['ticker'], row['datum'], row['beurs'], '42', available)
                                    for row in payload['rows']]
    adapter.guard_publication(cursor, payload, payload['rows'])


def test_old_pipeline_slot_blocks_new_collection_before_requests(scan, monkeypatch):
    monkeypatch.setenv('SOURCE_PIPELINE_SLOT', '2026-12-17T19:55:00+00:00')
    with pytest.raises(ValueError, match='another UTC day'):
        source.prepare('hoogl')
    scan.assert_not_called()
    assert not source.PATH.exists()


def test_current_pipeline_slot_keeps_normal_preparation(scan, monkeypatch):
    monkeypatch.setenv('SOURCE_PIPELINE_SLOT', '2026-12-18T19:55:00+00:00')
    scan.side_effect = [(signal('A'), False), (signal('B'), False)]
    source.prepare('hoogl')
    assert json.loads(source.PATH.read_text())['payload']['scan_complete'] is True


@pytest.mark.parametrize('new_rows', ['same', 'different', 'empty'])
def test_existing_coherent_whole_day_is_retained_without_merging(scan, new_rows):
    scan.side_effect = [(signal('A'), False), (signal('B'), False)]
    source.prepare('hoogl')
    payload = json.loads(source.PATH.read_text())['payload']
    available = payload['scan_report']['available_at']
    cursor = Mock()
    cursor.fetchall.return_value = [('OLD', payload['day'], 'TEST', '41', available)]
    rows = payload['rows'] if new_rows == 'same' else ([] if new_rows == 'empty' else [dict(ticker='NEW')])
    result = adapter.guard_publication(cursor, payload, rows)
    assert result == dict(status='retained_existing_day', rows_retained=1,
                         source_origin_run_id='41', source_available_at=available)
    assert cursor.execute.call_count == 1


def test_optional_company_cache_failure_cannot_discard_yahoo_pause_checkpoint(scan,monkeypatch):
    from types import SimpleNamespace
    from common import backtest_storage,shared_company_info
    cache=Mock()
    cache.flush.side_effect=RuntimeError('Storage unavailable')
    cache.metrics={};cache.storage.metrics={}
    monkeypatch.setattr(backtest_storage,'store',lambda:SimpleNamespace(client=object(),bucket='test'))
    monkeypatch.setattr(shared_company_info,'CompanyInfo',lambda *args:cache)
    monkeypatch.setenv('SHARED_COMPANY_INFO','1')
    saved=pause(scan)
    assert saved['payload']['records']['A']['signal'] is not None
    cache.flush.assert_called_once()
