from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
import json
import pytest
from common.corporate_events import exclusions, eligible_sql, policy_hash
from common.paper_entry_gate import guard_new_decisions
from common.sel_par_inputs import sel_par_query


def test_announcement_boundary_does_not_remove_earlier_observations():
    assert exclusions('DV','2026-08-06')==[]
    assert exclusions('DV','2026-08-07')[0]['id']=='DV_NIELSEN_2026'
    assert exclusions('DV','2026-11-30')
    assert exclusions('OTHER','2026-12-01')==[]
    event=exclusions('DV','2026-08-07')[0]
    assert event['source_url'].startswith('https://www.sec.gov/')
    assert event['published_on']<'2026-08-07'


def test_all_model_projections_use_identical_dated_exclusion_without_writes():
    query=sel_par_query('SELECT * FROM selecties s JOIN generieke_technicals t USING(ticker,datum) '
                        'JOIN generieke_fundamentals f USING(ticker,datum) '
                        'JOIN forward_returns r USING(ticker,datum)')
    assert query.count(eligible_sql())==4
    assert "p.datum::date>=DATE '2026-08-07'" in query
    assert sel_par_query(query)==query
    assert 'DELETE' not in query and 'UPDATE' not in query


def test_registry_changes_are_fingerprinted_and_invalid_dates_fail_closed(tmp_path,monkeypatch):
    from common import corporate_events as policy
    data=json.loads(policy.REGISTRY.read_text())
    first=policy_hash()
    path=tmp_path/'events.json'
    data['events'][0]['reason']='reviewed_acquisition'
    path.write_text(json.dumps(data));monkeypatch.setattr(policy,'REGISTRY',path)
    assert policy_hash()!=first
    data['events'][0]['known_from']='2026-08-05'
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError): eligible_sql()


@pytest.mark.parametrize('day,expected', [('2026-08-06',1),('2026-08-07',0)])
def test_new_paper_decision_uses_decision_day_even_with_older_archived_scores(day,expected):
    original=MagicMock(return_value='new-basket')
    engine=SimpleNamespace(freeze_batch=original,load_candidates=MagicMock(
        return_value=({'model':[{'ticker':'DV'},{'ticker':'SAFE'}]},{})))
    now=datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    with guard_new_decisions(engine):
        result=engine.freeze_batch('conn','trial',now)
    assert original.call_count==expected
    assert result==('new-basket' if expected else None)
    assert engine.freeze_batch is original


def test_follow_only_frozen_trial_is_not_rewritten_or_rechecked():
    original=MagicMock(return_value=None)
    engine=SimpleNamespace(freeze_batch=original,load_candidates=MagicMock())
    with guard_new_decisions(engine,enabled=False):
        assert engine.freeze_batch is original
    engine.load_candidates.assert_not_called()
    original.assert_not_called()


def test_archived_evaluation_cohort_is_marked_not_silently_reranked():
    from analyses.evaluate_models import assess, compare
    rows=[dict(ticker=t,datum='2026-08-07',score=score,status='mature',gross_pct=ret)
          for t,score,ret in [('DV',2,30),('SAFE',1,-2)]]
    result=assess(rows,top_n=1)
    assert result['status']=='corporate_event_excluded'
    assert result['n_scores']==2
    assert result['top_net_pct'] is None
    assert compare(rows,rows,top_n=1)['status']=='corporate_event_excluded'
    earlier=[dict(row,datum='2026-08-06') for row in rows]
    assert assess(earlier,top_n=1)['status']=='complete'


def test_excluded_archived_forecast_never_fetches_or_overwrites_outcomes(monkeypatch):
    from datetime import date
    from analyses import evaluate_models as evaluation
    row=dict(id='archived',ticker='DV',datum=date(2026,11,27),mode='prospective',
             score=1.,top_n=1,config={},model='a_par',version='v1',horizon=10,target='return')
    monkeypatch.setattr(evaluation,'load',lambda conn:[row])
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value=[]
    fetch=MagicMock(side_effect=AssertionError('Excluded forecast must not request prices'))
    result=evaluation.run(conn,as_of=date(2026,12,11),fetch=fetch)
    assert result['corporate_event_excluded']==1
    assert result['cohorts']==2 and result['complete']==0
    fetch.assert_not_called()
    sql=[call.args[0] for call in cur.execute.call_args_list]
    assert not any('INSERT INTO public.ml_outcomes' in statement for statement in sql)
    assert not any(statement.startswith(('UPDATE','DELETE')) for statement in sql)
    assert sum('INSERT INTO public.ml_eval' in statement for statement in sql)==2
