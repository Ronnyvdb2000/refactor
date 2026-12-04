import json
from types import SimpleNamespace

import pytest

from common.project_db import runtime_session
from common.project_lease import LeaseLost
from maintenance import project_r2_remaining_checks as checks


@pytest.mark.parametrize('fatal', [False, True])
def test_ordinary_failure_continues_but_lost_lease_aborts(monkeypatch, tmp_path, fatal):
    monkeypatch.chdir(tmp_path)
    seen=[]
    def run(name):
        seen.append(name)
        if len(seen)==1:
            if fatal:
                raise LeaseLost('lost')
            raise SystemExit(1)
    monkeypatch.setattr(checks, 'run', run)
    with runtime_session(SimpleNamespace()):
        if fatal:
            with pytest.raises(LeaseLost):
                checks.main()
        else:
            assert checks.main()==1
    report=json.loads((tmp_path/'results/project_r2_remaining_checks.json').read_text())
    assert len(seen)==(1 if fatal else len(checks.CHECKS))
    assert report['status']==('aborted' if fatal else 'failed')
    if not fatal:
        assert report['checks'][1]['status']=='completed'


def test_unprepared_check_never_runs_model(monkeypatch):
    monkeypatch.setattr(checks, 'run', lambda _: pytest.fail('must not run'))
    with pytest.raises(RuntimeError, match='prepared'):
        checks.main()
