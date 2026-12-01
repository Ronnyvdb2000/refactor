import pytest
from types import SimpleNamespace
from maintenance import project_r2_refresh_probe as probe


def test_refresh_probe_cannot_seed_production_or_unprepared_storage(monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID','123')
    for runtime in (None,SimpleNamespace(journal=SimpleNamespace(key='project/v1/head.json'))):
        monkeypatch.setattr(probe,'current_runtime',lambda:runtime)
        with pytest.raises(RuntimeError,match='isolated prepared'):probe.worker('write')
