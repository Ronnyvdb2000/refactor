from datetime import date
import json
import numpy as np
import pandas as pd
import pytest
from common.provider_impact import impact,projection,changed_paths
from common.shared_quotes import canonical


def frame():
    dates=pd.bdate_range(end='2026-12-24',periods=402)
    close=100+np.arange(len(dates))*.01
    return pd.DataFrame(dict(Date=dates,Ticker='AAPL',Open=close-.1,High=close+1,
        Low=close-1,Close=close,Volume=1000000.))


def test_price_and_volume_effects_are_isolated_without_mutating_sources():
    right=frame();left=right.copy();left['Close']+=.01;left['Volume']+=1
    original=left.copy()
    def calc(data,consumer):
        if consumer=='bot_00vcp':return canonical({'AAPL':None})
        return canonical({'AAPL':{'entries':[dict(ticker='AAPL',signal_date=str(data.Date.max().date()),
            price=float(data.Close.iloc[-1]),volume=float(data.Volume.iloc[-1]))],'exits':[]}})
    result=impact(left,right,'AAPL',date(2026,12,24),calculator=calc)
    assert result['tested_sessions']==3
    stats=result['consumers']['bot_00mr-eod']
    assert all(len(s['output_changed_sessions'])==3 for s in stats.values())
    assert all(not s['selection_changed_sessions'] for s in stats.values())
    assert set(stats['price_only']['changed_fields'])=={'AAPL.entries[0].price'}
    assert set(stats['volume_only']['changed_fields'])=={'AAPL.entries[0].volume'}
    pd.testing.assert_frame_equal(left,original)


def test_true_selection_change_is_not_hidden_by_numeric_comparison():
    right=frame();left=right.copy();left['Volume']+=1
    def calc(data,consumer):
        if consumer=='bot_00vcp':return canonical({'AAPL':None})
        entry=[dict(ticker='AAPL',signal_date=str(data.Date.max().date()))] if data.Volume.iloc[-1]>1000000 else []
        return canonical({'AAPL':{'entries':entry,'exits':[]}})
    stats=impact(left,right,'AAPL',date(2026,12,24),calculator=calc)['consumers']['bot_00mr-eod']
    assert len(stats['provider']['selection_changed_sessions'])==3
    assert stats['price_only']['selection_changed_sessions']==[]
    assert len(stats['volume_only']['selection_changed_sessions'])==3


def test_unmatched_latest_day_is_reported_not_used_to_compare_different_dates():
    right=frame();left=right.iloc[:-1].copy()
    def calc(data,consumer):
        return canonical({'AAPL':None}) if consumer=='bot_00vcp' else canonical({'AAPL':{'entries':[],'exits':[]}})
    result=impact(left,right,'AAPL',date(2026,12,24),calculator=calc)
    assert result['tested_sessions']==2 and result['unmatched_right']==['2026-12-24']
    assert result['last_tested']=='2026-12-23'


def test_vcp_selection_and_rule_changes_are_distinguished():
    def value(score):return {'AAPL':dict(score=score,total_score=score*10,stage2=True,vcp={k:True
        for k in ('n_contracties','pct_krimpt','tijd_krimpt','vol_krimpt','breakout','near_pivot')})}
    assert projection(value(5),'bot_00vcp')==projection(value(6),'bot_00vcp')
    assert projection(value(5),'bot_00vcp',rules=True)!=projection(value(6),'bot_00vcp',rules=True)
    assert projection({'AAPL':None},'bot_00vcp')!=projection(value(5),'bot_00vcp')


def test_recursive_paths_report_structure_and_numeric_differences():
    assert set(changed_paths({'x':[1,2],'y':None},{'x':[3],'z':0}))=={'x.length','x[0]','y','z'}


def test_unreviewed_evidence_is_rejected_before_calculation():
    from maintenance.provider_impact import replay
    with pytest.raises(ValueError,match='Unexpected provider evidence'):replay(b'{}')
    with pytest.raises(ValueError,match='Insufficient overlapping'):
        impact(frame().iloc[:399],frame(),'AAPL',date(2026,12,24))


def test_actual_calculators_agree_when_input_is_identical():
    values=frame().iloc[:400].copy()
    result=impact(values,values.copy(),'AAPL',date(2026,12,24))
    assert all(not v['output_changed_sessions'] for c in result['consumers'].values() for v in c.values())


def test_replay_reads_one_pinned_object_and_never_writes_or_fetches_providers(monkeypatch,tmp_path):
    import sys
    from types import SimpleNamespace
    from common import backtest_storage
    from common.shared_quotes import digest
    from maintenance import provider_impact as replay
    from test_shared_quotes import Objects
    rows=frame().iloc[:400].copy()
    rows['Date']=rows.Date.dt.strftime('%Y-%m-%d')
    records={ticker:{source:rows.assign(Ticker=ticker).to_dict('records')
        for source in ('twelve_data_rows','yahoo_rows')} for ticker in ('AAPL','RL')}
    raw=canonical(dict(version=1,purpose='coverage_shadow_only',production_approved=False,
        start='2024-12-25',cutoff='2026-12-24',records=records))
    monkeypatch.setattr(replay,'SHA',digest(raw))
    calls=[]
    monkeypatch.setattr(replay,'impact',lambda left,right,ticker,cutoff:(calls.append(ticker) or {'tested_sessions':1}))
    objects=Objects();objects.put_object(Bucket='test',Key=replay.KEY,Body=raw)
    monkeypatch.setattr(backtest_storage,'store',lambda:SimpleNamespace(client=objects,bucket='test'))
    monkeypatch.chdir(tmp_path);monkeypatch.setattr(sys,'argv',['impact'])
    replay.main()
    report=json.loads((tmp_path/'provider-impact/report.json').read_text())
    assert calls==['AAPL','RL'] and report['provider_requests']==0
    assert report['storage']['gets']==1 and report['storage']['puts']==0
    assert len(objects.data)==1 and not report['production_enabled']


def test_integrity_valid_evidence_still_requires_reviewed_schema(monkeypatch):
    from maintenance import provider_impact as replay
    from common.shared_quotes import digest
    raw=canonical(dict(version=1,purpose='production',production_approved=True))
    monkeypatch.setattr(replay,'SHA',digest(raw))
    with pytest.raises(ValueError,match='Unreviewed provider evidence schema'):replay.replay(raw)
