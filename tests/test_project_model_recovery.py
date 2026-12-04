from unittest.mock import MagicMock
import pytest
from maintenance import project_r2_model_recovery as recovery


def connection(previous, counts):
    conn=MagicMock()
    cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect=[({'scoring': {'a_par': previous}},), *((v,) for v in counts)]
    cur.rowcount=1
    return conn,cur


@pytest.mark.parametrize('bad', ['other_run', 'completed_output', 'uncertain_status'])
def test_recovery_refuses_unreviewed_or_partial_attempts(monkeypatch, bad):
    monkeypatch.setattr(recovery, 'assert_ready', lambda *a: None)
    previous=dict(status='running',run_id=recovery.CANCELLED_RUN)
    if bad=='other_run': previous['run_id']='another'
    if bad=='uncertain_status': previous['status']='needs_review'
    conn,cur=connection(previous, [1,0,0] if bad=='completed_output' else [0,0,0])
    with pytest.raises(RuntimeError):
        recovery.reset_parameter(conn, {'selection_cutoff': recovery.CUTOFF})
    assert not any(c.args[0].startswith('UPDATE') for c in cur.execute.call_args_list)
    conn.commit.assert_not_called()


def test_reviewed_empty_attempt_is_audited_and_reset_once(monkeypatch):
    monkeypatch.setattr(recovery, 'assert_ready', lambda *a: None)
    conn,cur=connection(dict(status='running',run_id=recovery.CANCELLED_RUN), [0,0,0])
    assert recovery.reset_parameter(conn, {'selection_cutoff': recovery.CUTOFF})=='reset_after_verified_no_output'
    assert 'parameter_recovery' in cur.execute.call_args.args[0]
    conn.commit.assert_called_once()
