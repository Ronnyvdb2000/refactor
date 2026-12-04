from unittest.mock import MagicMock
import pytest
from maintenance import project_r2_meta_recovery as recovery


@pytest.mark.parametrize('bad',['other_run','existing_scores','wrong_status'])
def test_meta_recovery_retains_unreviewed_or_written_attempt(monkeypatch,bad):
    monkeypatch.setattr(recovery,'assert_ready',lambda *a:None)
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    old=dict(status='needs_review',run_id=recovery.FAILED_RUN)
    if bad=='other_run':old['run_id']='another'
    if bad=='wrong_status':old['status']='running'
    cur.fetchone.side_effect=[({'scoring':{'a_meta':old}},),(1 if bad=='existing_scores' else 0,)]
    with pytest.raises(RuntimeError):recovery.reset_meta(conn,{'selection_cutoff':recovery.CUTOFF})
    assert not any(c.args[0].startswith('UPDATE') for c in cur.execute.call_args_list)
    conn.commit.assert_not_called()


def test_empty_reviewed_meta_attempt_is_audited_before_retry(monkeypatch):
    monkeypatch.setattr(recovery,'assert_ready',lambda *a:None)
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    old=dict(status='needs_review',run_id=recovery.FAILED_RUN)
    cur.fetchone.side_effect=[({'scoring':{'a_meta':old}},),(0,)]
    cur.rowcount=1
    assert recovery.reset_meta(conn,{'selection_cutoff':recovery.CUTOFF})=='reset_after_verified_no_output'
    assert 'meta_recovery' in cur.execute.call_args.args[0]
    conn.commit.assert_called_once()
