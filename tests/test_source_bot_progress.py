import math
import os
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from maintenance.source_bot import collect, decode, encode


def test_float_roundtrip():
    original = {'x': [float('nan'), float('inf'), -float('inf'), 1.2345678901234567]}
    restored = decode(encode(original))['x']
    assert math.isnan(restored[0])
    assert restored[1:] == original['x'][1:]


@pytest.fixture
def database(monkeypatch):
    # Engine tests use the original source set; pause behavior is tested below.
    monkeypatch.setattr('maintenance.source_bot_dispatch.load_source_suspensions', lambda: [])
    url = os.getenv('SOURCE_BOT_TEST_DB_URL')
    if not url:
        pytest.skip('native PostgreSQL test URL required')
    import psycopg2
    from pathlib import Path
    conn = psycopg2.connect(url)
    with conn.cursor() as cur:
        cur.execute('DROP TABLE IF EXISTS public.source_bot_attempts, public.source_bot_manifests, public.source_bot_events, public.source_bot_items, public.source_bot_cycles')
        cur.execute('DROP FUNCTION IF EXISTS public.guard_source_bot_snapshot()')
        cur.execute('DROP FUNCTION IF EXISTS public.record_source_bot_event()')
        cur.execute(Path('migrations/source_bot_progress.sql').read_text())
        cur.execute(Path('migrations/source_bot_manifests.sql').read_text())
    conn.commit()
    yield conn
    conn.close()


@dataclass
class Signal:
    ticker: str
    value: float


def test_resume_without_refetch_or_early_publication(database, monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID', '42')
    monkeypatch.setenv('GITHUB_SHA', 'abc')
    calls, publications = [], []
    module = SimpleNamespace(MODUS_CFG={'full': {'bestand_suffix': 'a'}},
        bouw_bestandslijst=lambda suffix: ['test'],
        load_tickers_from_file=lambda filename: ['A', 'B', 'C'],
        HooglSignaal=Signal)
    def analyse(ticker, cfg, fx_cache):
        calls.append(ticker)
        return Signal(ticker, float('nan')), False
    module.analyse_met_herpoging = analyse
    module.run_engine = lambda mode: publications.append(mode)
    assert collect(database, 'hoogl', 'cycle', module, batch_size=2, delay=0) is None
    assert calls == ['A', 'B'] and not publications
    with database.cursor() as cur:
        cur.execute("UPDATE public.source_bot_cycles SET next_allowed_at=now()")
    database.commit()
    assert collect(database, 'hoogl', 'cycle', module, delay=0)
    assert calls == ['A', 'B', 'C'] and publications == ['full']
    assert collect(database, 'hoogl', 'cycle', module, delay=0) is None
    assert publications == ['full']


def test_throttled_item_retried(database, monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID', '42')
    monkeypatch.setenv('GITHUB_SHA', 'abc')
    module = SimpleNamespace(MODUS_CFG={'full': {'bestand_suffix': 'a'}},
        bouw_bestandslijst=lambda suffix: ['test'], load_tickers_from_file=lambda f: ['A'],
        analyse_met_herpoging=lambda *a, **kw: (None, True), run_engine=lambda mode: pytest.fail('early publish'))
    collect(database, 'hoogl', 'cycle', module, delay=0)
    with database.cursor() as cur:
        cur.execute('SELECT status,processed,total FROM public.source_bot_cycles')
        assert cur.fetchone() == ('paused', 0, 1)


def test_publication_failure_requires_review(database, monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID', '42')
    monkeypatch.setenv('GITHUB_SHA', 'abc')
    def fail(mode):
        raise RuntimeError('uncertain notification')
    module = SimpleNamespace(MODUS_CFG={'full': {'bestand_suffix': 'a'}},
        bouw_bestandslijst=lambda suffix: ['test'], load_tickers_from_file=lambda f: ['A'],
        analyse_met_herpoging=lambda *a, **kw: (None, False), HooglSignaal=Signal, run_engine=fail)
    with pytest.raises(RuntimeError, match='uncertain'):
        collect(database, 'hoogl', 'cycle', module, delay=0)
    with database.cursor() as cur:
        cur.execute('SELECT status FROM public.source_bot_cycles')
        assert cur.fetchone()[0] == 'needs_review'
    with pytest.raises(RuntimeError, match='beschikbaar'):
        collect(database, 'hoogl', 'cycle', module, delay=0)


def test_paused_batch_cannot_release_source(database, monkeypatch):
    from maintenance.refresh_sel_par import durable_source_runs
    from common.project_db import runtime_session
    import psycopg2
    monkeypatch.setenv('PROJECT_DB_BACKEND', 'r2')
    monkeypatch.setenv('GITHUB_RUN_ID', '42')
    monkeypatch.setenv('GITHUB_SHA', 'abc')
    module = SimpleNamespace(MODUS_CFG={'full': {'bestand_suffix': 'a'}},
        bouw_bestandslijst=lambda suffix: ['test'], load_tickers_from_file=lambda f: ['A'],
        analyse_met_herpoging=lambda *a, **kw: (None, True))
    collect(database, 'hoogl', 'cycle', module, delay=0)
    # Bind this manifest test to its isolated database, never to the production
    # configuration's legacy source URL after the R2 cutover.
    with runtime_session(SimpleNamespace(connect=lambda **kw:psycopg2.connect(os.environ['SOURCE_BOT_TEST_DB_URL'], **kw))):
        rows = durable_source_runs([dict(id=42, status='completed', conclusion='success')], __import__('datetime').date.today())
    assert rows[0]['status'] == 'in_progress'
    with database.cursor() as cur:
        cur.execute("SELECT count(*) FROM public.source_bot_events WHERE new_status='paused'")
        assert cur.fetchone()[0] >= 2


def test_controller_reserves_dispatch_window(database, monkeypatch):
    from maintenance.source_bot_dispatch import dispatch
    monkeypatch.setenv('GITHUB_RUN_ID', '42')
    monkeypatch.setenv('GITHUB_SHA', 'abc')
    module = SimpleNamespace(MODUS_CFG={'full': {'bestand_suffix': 'a'}},
        bouw_bestandslijst=lambda suffix: ['test'], load_tickers_from_file=lambda f: ['A'],
        analyse_met_herpoging=lambda *a, **kw: (None, True))
    collect(database, 'hoogl', 'cycle', module, delay=0)
    with database.cursor() as cur:
        cur.execute('UPDATE public.source_bot_cycles SET next_allowed_at=now()')
    database.commit()
    from unittest.mock import MagicMock
    opener = MagicMock()
    opener.return_value.__enter__.return_value.status = 204
    assert dispatch(database, 'owner/repo', 'unused', 'abc', opener)
    assert not dispatch(database, 'owner/repo', 'unused', 'abc', opener)
    assert opener.call_count == 1

    # Reservation must suppress duplicate dispatch, without blocking the worker.
    with database.cursor() as cur:
        cur.execute('SELECT next_allowed_at<=now() FROM public.source_bot_cycles')
        assert cur.fetchone()[0] is True
    module.analyse_met_herpoging = lambda *a, **kw: (None, False)
    module.HooglSignaal = Signal
    module.run_engine = MagicMock()
    monkeypatch.setenv('GITHUB_RUN_ID', '43')
    assert collect(database, 'hoogl', 'cycle', module, delay=0)
    module.run_engine.assert_called_once_with('full')
    with database.cursor() as cur:
        cur.execute('SELECT status,processed,last_run_id FROM public.source_bot_cycles')
        assert cur.fetchone() == ('completed', 1, '43')


def seed_cycle(conn, cycle, bot, detail='Batch afgerond', delay=0):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO public.source_bot_cycles(cycle_id,bot,status,origin_run_id,source_sha,universe,config_hash,total,last_run_id,detail,next_allowed_at) VALUES (%s,%s,'paused','42','abc','{}','hash',100,'42',%s,now()+(%s * interval '1 second'))", (cycle, bot, detail, delay))
    conn.commit()


def test_controller_dispatches_both_due_bots_once(database, capsys):
    from maintenance.source_bot_dispatch import controller
    from unittest.mock import MagicMock
    seed_cycle(database, 'a', 'hoogl')
    seed_cycle(database, 'b', 'beurssign')
    opener = MagicMock()
    opener.return_value.__enter__.return_value.status = 204
    assert controller(database, 'owner/repo', 'unused', 'abc', opener=opener) == 2
    assert controller(database, 'owner/repo', 'unused', 'abc', opener=opener) == 0
    assert opener.call_count == 2
    assert '| hoogl |' in capsys.readouterr().out


def test_yahoo_cooldown_blocks_both_dispatch_and_worker(database, monkeypatch):
    from maintenance.source_bot_dispatch import controller
    from unittest.mock import MagicMock
    seed_cycle(database, 'blocked', 'beurssign', 'Yahoo-limiet bij TEST', 3600)
    opener = MagicMock()
    assert controller(database, 'owner/repo', 'unused', 'abc', opener=opener) == 0
    opener.assert_not_called()
    monkeypatch.setenv('GITHUB_RUN_ID', '43')
    monkeypatch.setenv('GITHUB_SHA', 'abc')
    module = SimpleNamespace(MODUS_CFG={'full': {'bestand_suffix': 'a'}},
        bouw_bestandslijst=lambda suffix: ['test'], load_tickers_from_file=lambda f: ['A'],
        analyse_met_herpoging=MagicMock(side_effect=AssertionError('Yahoo must rest')))
    assert collect(database, 'hoogl', 'waiting', module, delay=0) is None
    module.analyse_met_herpoging.assert_not_called()


def test_controller_waits_for_short_batch_pause(database):
    from maintenance.source_bot_dispatch import controller
    from unittest.mock import MagicMock
    seed_cycle(database, 'a', 'hoogl', delay=60)
    elapsed = [0]
    def sleep(seconds):
        elapsed[0] += seconds
        with database.cursor() as cur:
            cur.execute('UPDATE public.source_bot_cycles SET next_allowed_at=now()')
        database.commit()
    opener = MagicMock()
    opener.return_value.__enter__.return_value.status = 204
    assert controller(database, 'owner/repo', 'unused', 'abc', opener=opener,
                      clock=lambda: elapsed[0], sleep=sleep) == 1
    assert elapsed[0] == 30


def test_explicit_wake_uses_dispatch_without_database():
    import json
    from unittest.mock import MagicMock
    from maintenance.source_bot_dispatch import wake
    opener = MagicMock()
    opener.return_value.__enter__.return_value.status = 204
    wake('owner/repo', 'unused', opener)
    request = opener.call_args.args[0]
    assert request.full_url.endswith('/source_bot_controller.yml/dispatches')
    assert request.method == 'POST'
    assert json.loads(request.data) == {'ref': 'main'}


def test_full_workflows_explicitly_wake_controller():
    from pathlib import Path
    import yaml
    for filename in ('run_01hoogl_full.yml', 'run_01beurssignfull.yml'):
        doc = yaml.load((Path('.github/workflows') / filename).read_text(), Loader=yaml.BaseLoader)
        workers=[job for name,job in doc['jobs'].items() if name.startswith('bot-')]
        assert len(workers)==2
        if filename=='run_01beurssignfull.yml':
            failure=doc['jobs']['source-prepare-failed']
            assert failure['needs']==['backend','prepare-quotes']
            assert "always()" in failure['if'] and "!cancelled()" in failure['if']
            assert "needs.backend.result == 'failure'" in failure['if']
            assert "needs.prepare-quotes.result == 'failure'" in failure['if']
            assert "refs/heads/main" in failure['if']
            assert failure['permissions']=={'contents':'read','actions':'write'}
            assert not any('secrets.' in str(step) for step in failure['steps'])
            assert sum(step.get('run')=='python -m maintenance.source_bot_dispatch --wake' for step in failure['steps'])==1
            assert 'source-prepare-failed' in doc['jobs']['pipeline-followup']['needs']
        for job in workers:
            assert job['permissions']['actions'] == 'write'
            wake=[step for step in job['steps']
                  if step.get('run')=='python -m maintenance.source_bot_dispatch --wake']
            assert len(wake)==1
            assert "always()" in wake[0]['if'] and "refs/heads/main" in wake[0]['if']


def test_publication_uses_frozen_decision_day_and_preserves_signal_date(database, monkeypatch):
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    monkeypatch.setenv('GITHUB_RUN_ID', '42')
    monkeypatch.setenv('GITHUB_SHA', 'abc')
    logger = MagicMock(return_value=True)
    module = SimpleNamespace(MODUS_CFG={'full': {'bestand_suffix': 'a'}},
        bouw_bestandslijst=lambda suffix: ['test'], load_tickers_from_file=lambda f: ['A'],
        analyse_met_herpoging=lambda *a, **kw: (Signal('A', 1.0), False),
        HooglSignaal=Signal, log_selectie=logger)
    def publish(mode):
        module.log_selectie(ticker='A', beurs='X', datum='2026-11-27', parameters={'signal_date': '2026-11-27'})
    module.run_engine = publish
    collect(database, 'hoogl', 'cycle', module, delay=0)
    values = logger.call_args.kwargs
    assert values['datum'] == datetime.now(timezone.utc).date().isoformat()
    assert values['parameters']['source_signal_date'] == '2026-11-27'
    assert values['parameters']['signal_date'] == '2026-11-27'
    assert values['parameters']['source_cycle_id'] == 'cycle'
    with database.cursor() as cur:
        cur.execute('SELECT manifest,manifest_hash FROM public.source_bot_manifests')
        manifest, hashed = cur.fetchone()
        assert manifest['decision_date'] == values['datum']
        assert hashed == values['parameters']['source_manifest_hash']
        cur.execute('SELECT run_id FROM public.source_bot_attempts')
        assert cur.fetchone()[0] == '42'
    for table in ('source_bot_items', 'source_bot_manifests', 'source_bot_attempts'):
        with pytest.raises(Exception, match='append-only'):
            with database.cursor() as cur:
                cur.execute('DELETE FROM public.' + table)
        database.rollback()


def test_existing_same_day_strategy_rows_block_publication(database, monkeypatch):
    from datetime import datetime, timezone
    from unittest.mock import MagicMock
    monkeypatch.setenv('GITHUB_RUN_ID', '42')
    monkeypatch.setenv('GITHUB_SHA', 'abc')
    with database.cursor() as cur:
        cur.execute('CREATE TABLE IF NOT EXISTS public.selecties(strategie text,datum text)')
        cur.execute('INSERT INTO public.selecties VALUES (%s,%s)',
                    ('test_strategy', datetime.now(timezone.utc).date().isoformat()))
    database.commit()
    module = SimpleNamespace(MODUS_CFG={'full': {'bestand_suffix': 'a', 'strategie': 'test_strategy'}},
        bouw_bestandslijst=lambda suffix: ['test'], load_tickers_from_file=lambda f: ['A'],
        analyse_met_herpoging=lambda *a, **kw: (None, False), run_engine=MagicMock())
    with pytest.raises(RuntimeError, match='Bestaande selecties'):
        collect(database, 'hoogl', 'cycle', module, delay=0)
    module.run_engine.assert_not_called()


def test_hoogland_controller_pins_original_commit_after_main_moves(database):
    from unittest.mock import MagicMock
    import json
    from maintenance.source_bot_dispatch import dispatch
    seed_cycle(database, 'frozen', 'hoogl')
    seed_cycle(database, 'other', 'beurssign')
    opener = MagicMock()
    opener.return_value.__enter__.return_value.status = 204
    assert dispatch(database, 'owner/repo', 'unused', 'new-main', opener)
    request = opener.call_args.args[0]
    assert json.loads(request.data) == {
        'ref': 'main', 'inputs': {'cycle_id': 'frozen', 'source_sha': 'abc'}}
    assert not dispatch(database, 'owner/repo', 'unused', 'new-main', opener)


def test_suspended_cycle_is_preserved_and_other_bot_can_resume(database, monkeypatch):
    from unittest.mock import MagicMock
    import json
    from maintenance.source_bot_dispatch import dispatch
    monkeypatch.setattr('maintenance.source_bot_dispatch.load_source_suspensions',
                        lambda: [dict(workflow='run_01hoogl_full.yml')])
    seed_cycle(database, 'keep-progress', 'hoogl')
    seed_cycle(database, 'resume-other', 'beurssign')
    opener = MagicMock()
    opener.return_value.__enter__.return_value.status = 204
    assert dispatch(database, 'owner/repo', 'unused', 'abc', opener)
    assert json.loads(opener.call_args.args[0].data)['inputs']['cycle_id'] == 'resume-other'
    assert not dispatch(database, 'owner/repo', 'unused', 'abc', opener)
    with database.cursor() as cur:
        cur.execute("SELECT status,processed,total,detail FROM public.source_bot_cycles WHERE cycle_id='keep-progress'")
        assert cur.fetchone() == ('paused', 0, 100, 'Batch afgerond')
