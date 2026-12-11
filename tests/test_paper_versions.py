from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
from analyses.paper_versions import engine, register, ACTIVE_TRIAL
from analyses.paper_dispatch import follow_frozen_protocol
from common.paper_entry_gate import guard_new_decisions


def test_versions_have_isolated_globals_and_unchanged_measurement_rules():
    from analyses import paper_trial as original
    old,new=engine(2),engine(3)
    assert old.TRIAL==original.TRIAL=='paper_10d_usd_v2'
    assert new.TRIAL==ACTIVE_TRIAL and new.PROTOCOL['version']==3
    assert new.run.__globals__ is new.__dict__
    assert new.PROTOCOL['engine_hash']==original.PROTOCOL['engine_hash']
    metadata={'version','corporate_event_policy','corporate_event_policy_hash','entry_eligibility_hash'}
    assert {k:v for k,v in new.PROTOCOL.items() if k not in metadata}=={
        k:v for k,v in original.PROTOCOL.items() if k not in metadata}
    old.freeze_batch=lambda *a:None
    assert new.freeze_batch is not old.freeze_batch
    assert original.PROTOCOL['version']==2


@pytest.mark.parametrize('created',[True,False])
def test_registration_is_idempotent_and_never_replaces_a_frozen_protocol(created):
    current=engine()
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect=[(ACTIVE_TRIAL,) if created else None,(current.PROTOCOL,)]
    result=register(conn)
    assert result['registered_now'] is created
    assert result['protocol_hash']==current.digest(current.PROTOCOL)
    sql=[call.args[0] for call in cur.execute.call_args_list]
    assert 'ON CONFLICT(id) DO NOTHING' in sql[0]
    assert not any(statement.startswith(('UPDATE','DELETE','CREATE','ALTER')) for statement in sql)
    conn.commit.assert_called_once()


def test_changed_provenance_only_allows_followup_and_never_new_decisions():
    current=engine();stored={**current.PROTOCOL,'corporate_event_policy_hash':'a'*64}
    assert follow_frozen_protocol(current,stored) is True
    assert current.PROTOCOL==stored and current.freeze_batch() is None
    changed=engine();economic={**changed.PROTOCOL,'commission_bps':99}
    with pytest.raises(ValueError,match='uitvoering gewijzigd'):follow_frozen_protocol(changed,economic)


@pytest.mark.parametrize('pool,expected',[(None,'waiting_for_current_scores'),(2,'insufficient_common_candidates')])
def test_missing_or_small_cohort_stops_before_provider_or_freeze(pool,expected):
    candidates={} if pool is None else {'a_par':[dict(ticker=f'T{i}') for i in range(pool)]}
    original=MagicMock(side_effect=AssertionError('No provider-backed freeze permitted'))
    subject=SimpleNamespace(freeze_batch=original,load_candidates=MagicMock(return_value=(candidates,{})))
    with guard_new_decisions(subject) as report:
        assert subject.freeze_batch('conn',dict(protocol=dict(top_n=10)),datetime(2026,12,11,tzinfo=timezone.utc)) is None
    assert report['status']==expected and report['common_candidates']==(pool or 0)
    assert report['required_candidates']==10
    original.assert_not_called()


def test_started_notice_uses_the_actual_trial_identity():
    from analyses.paper_telegram import milestones
    protocol=dict(initial_cash=100000,models=[dict(model='a_par',version='v1')],horizon=10)
    batch=dict(id='new',status='pending',snapshot=dict(sessions=['2026-12-14','2026-12-28'],universe=['A']))
    event=milestones(protocol,[batch],[],trial_id=ACTIVE_TRIAL)[0]
    assert ACTIVE_TRIAL in event[2] and 'paper_10d_usd_v2' not in event[2]
