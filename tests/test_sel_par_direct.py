from datetime import date, datetime, timezone
from pathlib import Path
import pandas as pd
import pytest
from maintenance.sel_par_direct import labels, closed_history, technical_values, fundamental_values, TECH


def history(periods=80):
    days = pd.bdate_range('2026-01-05',periods=periods)
    return pd.DataFrame({'Close':range(100,100+periods),'Stock Splits':0.0},index=days)


def row(**kw):
    return dict(ticker='TEST',datum='2026-01-05',koers_selectiedatum=100.,**kw)


def test_actual_session_dates_and_no_future_labels():
    hist=history()
    values, dates=labels(hist,row(),date(2026,1,19))
    assert values['koers_5d']==105
    assert values['rendement_10d_pct']==pytest.approx(10)
    assert dates=={'5':'2026-01-12','10':'2026-01-19'}
    assert 'koers_20d' not in values


def test_weekend_selection_counts_subsequent_sessions():
    r=row();r['datum']='2026-01-10';r['koers_selectiedatum']=104
    values,dates=labels(history(),r,date(2026,2,1))
    assert dates['5']=='2026-01-16'
    assert values['koers_5d']==109


def test_conflicting_or_invalid_entry_never_makes_labels():
    r=row();r['koers_selectiedatum']=None
    assert labels(history(),r,date(2026,4,30))==({}, {})


def test_existing_labels_are_not_recalculated():
    values,dates=labels(history(),row(koers_5d=999.,rendement_5d_pct=5.),date(2026,4,30))
    assert 'koers_5d' not in values and '5' not in dates


def test_mismatching_stored_close_blocks_missing_return_fill():
    values,_=labels(history(),row(koers_5d=999.),date(2026,4,30))
    assert 'rendement_5d_pct' not in values


def test_split_basis_is_preserved_and_later_change_blocks():
    hist=history();hist['Close']=hist.Close/2
    hist.loc[hist.index[3],'Stock Splits']=2
    values,_=labels(hist,row(),date(2026,4,30))
    assert values['rendement_basis_koers']==50
    assert values['rendement_5d_pct']==pytest.approx(5)
    with pytest.raises(ValueError,match='Splitbasis'):
        labels(hist,row(rendement_basis_koers=100),date(2026,4,30))


def test_split_with_imported_unknown_basis_requires_review():
    hist=history();hist.loc[hist.index[3],'Stock Splits']=2
    with pytest.raises(ValueError,match='onbekende splitbasis'):
        labels(hist,row(koers_5d=105.),date(2026,4,30))


def test_duplicate_dates_and_large_history_gap_rejected():
    hist=history()
    with pytest.raises(ValueError):
        closed_history(pd.concat([hist,hist.iloc[:1]]),date(2026,4,30))
    hist=hist.drop(hist.index[2:15])
    assert labels(hist,row(),date(2026,4,30))==({}, {})


def test_technicals_use_only_closed_asof_bar_and_sufficient_warmup():
    days=pd.bdate_range('2025-01-01',periods=300)
    features=pd.DataFrame({name.upper():1. for name in TECH},index=days)
    selected=days[260]
    out=technical_values(features,selected.date())
    assert out['tech_koersdatum']==selected.date()
    assert technical_values(features,days[100].date())=={}
    features.loc[selected,'RSI14']=float('nan')
    assert technical_values(features,selected.date())=={}


def test_direct_seed_has_no_legacy_feature_store_reads():
    sql=Path('maintenance/sql/20261122_sel_par_direct.sql').read_text()
    for table in ('generieke_technicals','generieke_fundamentals','forward_returns'):
        assert 'JOIN public.'+table not in sql
        assert 'FROM public.'+table not in sql
    assert 's.koers::double precision AS koers_selectiedatum' in sql


def test_fundamentals_observation_is_never_backdated():
    observed=datetime(2026,11,22,10,tzinfo=timezone.utc)
    out=fundamental_values({'market_cap':1000,'fcf_growing':True},'2026-11-20',observed)
    assert out['fund_observatiedatum']==date(2026,11,22)
    assert out['fund_bijgewerkt_op']==observed
    assert out['fundamentals_tijdig_bekend'] is False
    assert out['fund_fcf_growing'] is True


def test_labels_produce_native_python_numbers_for_psycopg2():
    from psycopg2.extensions import adapt
    values,_=labels(history(),row(),date(2026,4,30))
    for key,value in values.items():
        if key.startswith(('koers_','rendement_')):
            assert type(value) is float,(key,type(value))
            assert b'np.' not in adapt(value).getquoted()


def test_database_boundary_normalizes_numpy_scalars_without_changing_bool_or_dates():
    import numpy as np
    from maintenance.sel_par_direct import database_value,update_row
    from psycopg2.extensions import adapt
    assert type(database_value(np.float64(1.5))) is float
    assert type(database_value(np.int64(3))) is int
    assert database_value(np.bool_(True)) is True
    assert database_value(np.float64('nan')) is None
    assert database_value(float('inf')) is None
    captured=[]
    class Cursor:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def execute(self,query,args):captured.extend(args)
    class Conn:
        def cursor(self):return Cursor()
    update_row(Conn(),{'ticker':'TEST','datum':'2026-11-20'},
               {'rendement_5d_pct':np.float64(3.5),'technicals_aanwezig':np.bool_(True)})
    assert captured==[3.5,True,'TEST','2026-11-20']
    assert all(not isinstance(v,np.generic) for v in captured)
    assert all(b'np.' not in adapt(v).getquoted() for v in captured)


@pytest.mark.parametrize("label_review", [False, True])
def test_direct_pipeline_reuses_one_history_and_fund_snapshot_per_ticker(monkeypatch,label_review):
    import yfinance
    import maintenance.sel_par_direct as direct
    from scripts import bouw_generieke_technicals as technicals
    from scripts import bouw_generieke_fundamentals as fundamentals
    days=pd.bdate_range('2025-01-01','2026-11-20')
    hist=pd.DataFrame({'Close':100.,'Open':99.,'High':101.,'Low':98.,
                       'Volume':1000.,'Stock Splits':0.},index=days)
    class Cursor:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def execute(self,query,params):
            assert 'FROM public.sel_par' in query
        def fetchall(self):
            return [dict(ticker='TEST',datum=d,koers_selectiedatum=100.)
                    for d in ('2026-10-01','2026-10-02')]
    class Conn:
        def cursor(self,**kw): return Cursor()
        def commit(self): pass
        def rollback(self): raise AssertionError('Unexpected rollback')
    calls=[]
    class Ticker:
        def __init__(self,ticker): self.ticker=ticker
        def history(self,**kw): calls.append(self.ticker); return hist.copy()
    monkeypatch.setattr(yfinance,'Ticker',Ticker)
    monkeypatch.setattr(technicals,'bereken_indicatoren',lambda h,i:pd.DataFrame(
        {key.upper():1. for key in TECH},index=h.index))
    fundcalls=[]
    def fetch(ticker): fundcalls.append(ticker);return {'market_cap':1000},'ok'
    monkeypatch.setattr(fundamentals,'haal_fundamentals_op',fetch)
    writes=[]
    monkeypatch.setattr(direct,'update_row',lambda conn,row,values,dates,status:writes.append(values))
    monkeypatch.setattr(direct.time,'sleep',lambda _:None)
    if label_review:
        def needs_review(*args, **kwargs): raise direct.LabelReview('splitbasis')
        monkeypatch.setattr(direct,'labels',needs_review)
    report=direct.enrich(Conn(),date(2026,11,20))
    assert report['complete_execution'] is True
    assert report['technical_rows']==2 and report['fundamental_rows']==2
    assert report['label_rows']==(0 if label_review else 2)
    assert len(report['review'])==(2 if label_review else 0)
    assert calls==['^GSPC','TEST'] and fundcalls==['TEST']
    assert all(w['fundamentals_tijdig_bekend'] is False for w in writes)


@pytest.mark.parametrize('stored_dates',[{}, {'5':None}, {'5':''}])
def test_existing_consistent_label_gets_observed_end_date_without_rewriting_values(stored_dates):
    hist=history().drop(history().index[3])  # Observed sessions, not a calendar guess.
    values,dates=labels(hist,row(koers_5d=106.,rendement_5d_pct=6.,koersdatums=stored_dates),date(2026,1,13))
    assert dates['5']=='2026-01-13'
    assert 'koers_5d' not in values and 'rendement_5d_pct' not in values
    assert values['rendement_basis_koers']==100.


def test_existing_return_mismatch_never_gets_a_guessed_label_date():
    values,dates=labels(history(),row(koers_5d=105.,rendement_5d_pct=99.),date(2026,1,12))
    assert '5' not in dates and 'koers_5d' not in values


def test_existing_end_date_and_values_are_preserved():
    values,dates=labels(history(),row(koers_5d=105.,rendement_5d_pct=5.,koersdatums={'5':'2026-01-12'}),date(2026,1,12))
    assert values=={} and dates=={}


def test_ticker_limit_preserves_first_commit_and_reports_unattempted_work(monkeypatch):
    from unittest.mock import MagicMock
    import yfinance
    import maintenance.sel_par_direct as direct
    from scripts import bouw_generieke_technicals as technicals
    conn=MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value=[
        dict(ticker=t,datum='2026-01-02',technicals_aanwezig=True,fundamentals_aanwezig=True,
             **{'tech_'+k:1. for k in direct.REQUIRED}) for t in ('FIRST','SECOND')]
    calls=[]
    def provider(ticker):
        calls.append(ticker)
        return MagicMock(history=lambda **kw:history())
    monkeypatch.setattr(yfinance,'Ticker',provider)
    monkeypatch.setattr(technicals,'bereken_indicatoren',lambda *a:pd.DataFrame())
    monkeypatch.setattr(direct,'labels',lambda *a, **kw:({},{}))
    monkeypatch.setattr(direct,'update_row',lambda *a:None)
    monkeypatch.setattr(direct.time,'sleep',lambda _:None)
    report=direct.enrich(conn,date(2026,1,30),max_tickers=1)
    assert calls==['^GSPC','FIRST']
    conn.commit.assert_called_once()
    assert report['tickers_processed']==1 and report['deferred']==1
    assert report['stop_reason']=='ticker_limit' and report['complete_execution'] is False


def test_filled_snapshot_with_wrong_date_is_still_selected_for_repair():
    from maintenance.sel_par_direct import technical_repair_needed,REQUIRED
    snapshot=dict(datum='2026-12-04',tech_koersdatum=date(2026,12,3),technicals_aanwezig=True,
                  **{'tech_'+k:1. for k in REQUIRED})
    assert technical_repair_needed(snapshot)
    snapshot['tech_koersdatum']=date(2026,12,4)
    assert not technical_repair_needed(snapshot)
    snapshot['tech_rsi14']=float('nan')
    assert technical_repair_needed(snapshot)
    snapshot['tech_rsi14']=1.
    snapshot.update(datum='2026-12-05',tech_koersdatum=date(2026,12,4))
    assert not technical_repair_needed(snapshot)


def test_rejected_release_writes_snapshot_diagnosis_before_raising(monkeypatch,tmp_path):
    import json
    from maintenance.sel_par_direct import publish_input_manifest,REQUIRED
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('FEATURE_BUILD_MANIFEST',str(tmp_path/'manifest.json'))
    snapshot=dict(ticker='TEST',datum='2026-12-04',bar_datum='2026-12-03',selection_seeded=True,
                  koers_selectiedatum=100.,verrijking_status={'technicals':'aangevuld'},
                  conflicterende_kolommen=['koers_selectiedatum'],
                  source_prices=[{'strategie':'bot-a','bron_id':1,'koers':100.},
                                 {'strategie':'bot-b','bron_id':2,'koers':100.05}],
                  **{'tech_'+k:1. for k in REQUIRED})
    class Cursor:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def execute(self,*args):pass
        def fetchall(self):return [snapshot]
    class Conn:
        def cursor(self,**kw):return Cursor()
    with pytest.raises(ValueError,match='geen vrijgave'):
        publish_input_manifest(Conn(),date(2026,12,4),required_parts={})
    report=json.loads(Path('results/sel_par_input_diagnostics.json').read_text())
    assert report['rejection_reasons']=={'2026-12-04':{'wrong_technical_date':1}}
    assert report['rejected_snapshots'][0]['ticker']=='TEST'
    assert report['rejected_snapshots'][0]['source_prices']==snapshot['source_prices']
    assert report['rejected_snapshots'][0]['conflicting_columns']==['koers_selectiedatum']
    assert report['rejected_snapshots'][0]['selection_price']==100.
    assert not (tmp_path/'manifest.json').exists()


def test_identical_status_only_retry_skips_write_within_day_but_renews_next_day():
    from unittest.mock import MagicMock
    from maintenance.sel_par_direct import update_row
    conn=MagicMock()
    previous={'geprobeerd_op':'2026-12-06T01:00:00+00:00','data_review':'Geen koershistorie'}
    selected=row(verrijking_status=previous)
    assert update_row(conn,selected,{},status=dict(previous,geprobeerd_op='2026-12-06T02:00:00+00:00')) is False
    conn.cursor.assert_not_called()
    assert update_row(conn,selected,{},status=dict(previous,geprobeerd_op='2026-12-07T01:00:00+00:00')) is True
    conn.cursor.assert_called_once()


def test_changed_review_or_new_data_is_never_skipped():
    from unittest.mock import MagicMock
    from maintenance.sel_par_direct import update_row
    status={'geprobeerd_op':'2026-12-06T01:00:00+00:00','data_review':'old'}
    conn=MagicMock();selected=row(verrijking_status=status)
    assert update_row(conn,selected,{},status=dict(status,data_review='new')) is True
    assert update_row(conn,selected,{'tech_rsi14':42.},status=status) is True
    assert conn.cursor.call_count == 2


def test_enrichment_plan_fetches_only_needed_columns_without_large_strategy_json():
    from unittest.mock import MagicMock
    from maintenance.sel_par_direct import enrichment_plan,HORIZONS
    conn=MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value=[]
    assert enrichment_plan(conn,date(2026,12,5)) == ([],{})
    query,args=conn.cursor.return_value.__enter__.return_value.execute.call_args.args
    projection=query.split(' FROM ')[0]
    assert '*' not in projection and 'strategie_details' not in projection
    assert 'verrijking_status' in projection and 'tech_koersdatum' in projection
    assert all(f'koers_{h}d' in projection and f'rendement_{h}d_pct' in projection for h in HORIZONS)
    assert args == [date(2026,12,5)]*6
