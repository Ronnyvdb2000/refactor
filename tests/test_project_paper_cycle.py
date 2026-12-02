import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from common.project_db import current_runtime, runtime_session
from maintenance import project_r2_paper_cycle as cycle


@pytest.mark.parametrize('failed', [None, 'legacy', 'dispatch', 'telegram'])
def test_paper_stages_share_runtime_and_failures_stop_following_stages(monkeypatch, tmp_path, failed):
    from analyses import paper_legacy_follow, paper_dispatch, paper_telegram
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PROJECT_DB_BACKEND', 'r2')
    conn = MagicMock()
    monkeypatch.setattr(cycle, 'connect', lambda **kwargs: conn)
    calls = []
    runtime = SimpleNamespace(dsn='local-only')
    for name, module in [('legacy', paper_legacy_follow), ('dispatch', paper_dispatch), ('telegram', paper_telegram)]:
        def main(name=name):
            assert current_runtime() is runtime
            calls.append(name)
            if name == failed:
                raise RuntimeError('provider or durable commit or delivery failed')
        monkeypatch.setattr(module, 'main', main)
    with runtime_session(runtime):
        if failed:
            with pytest.raises(RuntimeError):
                cycle.main()
        else:
            cycle.main()
    expected = ['legacy', 'dispatch', 'telegram']
    assert calls == (expected[:expected.index(failed)+1] if failed else expected)
    report = json.loads(Path('results/project_r2_paper_cycle.json').read_text())
    assert report['status'] == ('failed' if failed else 'paper_cycle_completed')
    assert report['stages'][-1]['status'] == ('failed' if failed else 'completed')
    assert report['production_acceptance'] is False
    assert report['full_daily_chain_verified'] is False
    assert conn.close.called


def test_unprepared_cycle_cannot_start_application(monkeypatch):
    monkeypatch.setenv('PROJECT_DB_BACKEND', 'r2')
    monkeypatch.setattr(cycle, 'connect', lambda **kwargs: pytest.fail('must not connect'))
    with pytest.raises(RuntimeError, match='prepared runtime'):
        cycle.main()
