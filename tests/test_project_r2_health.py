from datetime import date
from unittest.mock import MagicMock
import pytest
from maintenance.project_r2_health import inspect
from maintenance.sel_par_direct import REQUIRED


@pytest.mark.parametrize('missing,ready,valid_count,pending,expected', [
    ([],True,10,False,'passed'), ([('NEW','2026-12-08')],True,10,False,'blocked'),
    ([],False,10,False,'blocked'), ([],True,7,False,'blocked'),
    ([],True,9,True,'blocked'), ([],True,8,False,'passed'),
])
def test_actual_database_coverage_and_release_are_both_required(monkeypatch,missing,ready,valid_count,pending,expected):
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value=({'run_manifest':{'selection_cutoff':'2026-12-08'}},)
    rows=[]
    for i in range(10):
        row=dict(ticker=str(i),datum='2026-12-08',selection_seeded=True,
                 bar_datum='2026-12-08',koers_selectiedatum=10,
                 verrijking_status={} if pending else {'geprobeerd_op':'2026-12-09'})
        row.update({'tech_'+name:1 if i<valid_count else None for name in REQUIRED})
        rows.append(row)
    monkeypatch.setattr('maintenance.project_r2_health.missing_selections',lambda *a:missing)
    cur.fetchall.return_value=rows
    def validate(*args):
        if not ready:raise RuntimeError('geen vrijgave')
    monkeypatch.setattr('common.run_manifest.validate_stored',validate)
    result=inspect(conn,date(2026,12,8))
    assert result['status']==expected
    assert result['coverage']['2026-12-08']['valid']==valid_count
    assert all(not call.args[0].startswith(('UPDATE','INSERT','DELETE')) for call in cur.execute.call_args_list)
