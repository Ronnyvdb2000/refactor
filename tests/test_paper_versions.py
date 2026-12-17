from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
from analyses.paper_versions import engine, register, ACTIVE_TRIAL
from analyses.paper_dispatch import follow_frozen_protocol
from common.paper_entry_gate import guard_new_decisions


def test_versions_have_isolated_globals_and_unchanged_measurement_rules():
    from analyses import paper_trial as original
    old,new=engine(2),engine()
    assert old.TRIAL==original.TRIAL=='paper_10d_usd_v2'
    assert new.TRIAL==ACTIVE_TRIAL and new.PROTOCOL['version']==4
    assert new.run.__globals__ is new.__dict__
    assert new.PROTOCOL['engine_hash']==original.PROTOCOL['engine_hash']
    metadata={'version','corporate_event_policy','corporate_event_policy_hash','entry_eligibility_hash','predecessor_trial'}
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


def test_v4_is_distinct_from_v3_and_following_v3_cannot_disable_v4():
    previous,current=engine(3),engine()
    frozen={**previous.PROTOCOL,'implementation_hash':'a'*64}
    active_freeze=current.freeze_batch
    assert previous.TRIAL=='paper_10d_usd_v3' and previous.PROTOCOL['version']==3
    assert current.TRIAL=='paper_10d_usd_v4'
    assert current.PROTOCOL['predecessor_trial']==previous.TRIAL
    assert follow_frozen_protocol(previous,frozen) is True
    assert previous.freeze_batch(None) is None
    assert current.freeze_batch is active_freeze
    assert current.PROTOCOL['implementation_hash']!=frozen['implementation_hash']
    assert follow_frozen_protocol(current,dict(current.PROTOCOL)) is False


def test_register_existing_active_definition_never_replaces_protocol_or_start():
    current=engine();stored={**current.PROTOCOL,'implementation_hash':'b'*64}
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect=[None,(stored,)]
    result=register(conn)
    assert result['registered_now'] is False and result['definition_matches'] is False
    assert result['protocol_hash']==current.digest(stored)
    assert result['requested_protocol_hash']!=result['protocol_hash']
    for call in cur.execute.call_args_list:
        assert not call.args[0].startswith(('UPDATE','DELETE','ALTER'))
    assert cur.execute.call_args_list[0].args[1][0]=='paper_10d_usd_v4'
    assert 'started_at' not in cur.execute.call_args_list[0].args[0]


def test_new_trial_candidate_query_uses_its_own_start_and_requires_current_definition():
    from datetime import timedelta
    current=engine();now=datetime(2026,12,17,20,tzinfo=timezone.utc)
    started=now-timedelta(hours=1)
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value=dict(config=dict(implementation_hash='a'*64,model_config=current.PROTOCOL['model_config']))
    assert current.load_candidates(conn,dict(protocol=current.PROTOCOL,started_at=started),now)==({}, {})
    query,params=cur.execute.call_args.args
    assert 'r.recorded_at>=%s' in query
    assert params[2]==started
    assert params[-1]==now
    assert 'prospective' in query
    assert not any('paper_batches' in c.args[0] for c in cur.execute.call_args_list)


def test_dispatch_active_v4_can_decide_even_when_v3_is_follow_only(monkeypatch):
    from analyses import paper_dispatch, paper_versions
    current=engine()
    conn=MagicMock();conn.__enter__.return_value=conn
    conn.cursor.return_value.__enter__.return_value.fetchone.return_value=(dict(current.PROTOCOL),)
    monkeypatch.setenv('SUPABASE_DB_URL','logical-project')
    monkeypatch.setattr(paper_dispatch,'project_connect',lambda *a,**kw:conn)
    monkeypatch.setattr(paper_versions,'register',lambda conn:None)
    monkeypatch.setattr(paper_versions,'engine',lambda:current)
    monkeypatch.setattr(paper_dispatch,'waiting_for_entry',lambda *a:False)
    original=MagicMock(return_value='new-v4-basket');current.freeze_batch=original
    current.load_candidates=lambda *a:({'a_par':[dict(ticker=f'T{i}') for i in range(10)]},{})
    def calculate(subject):
        assert subject.TRIAL=='paper_10d_usd_v4'
        assert subject.freeze_batch(conn,dict(protocol=subject.PROTOCOL),datetime.now(timezone.utc))=='new-v4-basket'
    monkeypatch.setattr(paper_dispatch,'calculate',calculate)
    result=paper_dispatch.main()
    assert result['trial']=='paper_10d_usd_v4' and result['follow_only'] is False
    assert result['status']=='candidate_gate_passed'
    original.assert_called_once()
