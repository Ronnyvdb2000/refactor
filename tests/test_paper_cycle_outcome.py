from unittest.mock import MagicMock
import pytest
from maintenance.project_r2_paper_cycle import measurement_report


@pytest.mark.parametrize('blockers,state',[
    ([], 'waiting'),
    ([dict(id='frozen',trial_id='v1',status='missing_prices',
           result=dict(ticker='ABC',day='2026-12-01'))], 'blocked'),
])
def test_execution_success_does_not_claim_completed_measurement(blockers,state):
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchall.side_effect=[
        [dict(trial_id='v1',report=dict(trial='v1',status='insufficient_history',closed_batches=0))],blockers]
    report=measurement_report(conn)
    assert report['execution_status']=='completed'
    assert report['measurement_status']==state
    assert report['notification_status']=='pending'
    assert report['trials'][0]['closed_batches']==0
    if blockers:
        assert report['status']=='paper_cycle_blocked'
        assert report['blockers'][0]['ticker']=='ABC'
        assert report['blockers'][0]['day']=='2026-12-01'
    assert all(c.args[0].startswith('SELECT') for c in cur.execute.call_args_list)
    conn.commit.assert_not_called()
