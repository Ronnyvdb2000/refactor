from copy import deepcopy
from pathlib import Path
from unittest.mock import MagicMock
import json

import pytest
import yaml

from analyses import backtest_report as report


def row(key='ml_compare_10d:123', status='complete'):
    def book(ret):
        return dict(net_return_pct=ret, max_drawdown_pct=-2., ending_equity=100000*(1+ret/100),
                    valued_through='2026-11-20')
    return dict(run_key=key,status=status,source_sha='a'*40,updated_at='2026-11-21T00:00:00Z',
                config=dict(initial_cash=100000,horizon=10,commission_bps_per_side=5,slippage_bps_per_side=10),
                result=dict(closed_batches=3,planned_batches=3,required_batches=12,
                    valuation_start='2026-09-10',valuation_end='2026-11-20',
                    books={'xgboostV3:walk_forward_abs':book(4.5),'benchmark':book(2.0)}))


def test_exact_index_difference_and_net_results_are_presented_without_ranking():
    text = report.markdown(row())
    for value in ('+4.50%', '+2.50', '104500.00', '-2.00%', 'SPY', '2026-09-10', '3/3', '12', 'Geen bewezen'):
        assert value in text
    assert 'vormen geen gezamenlijke ranglijst' in text
    assert 'vs index +2.50 pp' in report.telegram(row())


@pytest.mark.parametrize('bad', [None,float('nan'),float('inf'),True,'invalid'])
def test_missing_or_invalid_numbers_are_never_reported_as_zero(bad):
    r=row();r['result']['books']['benchmark']['net_return_pct']=bad
    assert report.excess(r['result']['books'],'xgboostV3:walk_forward_abs') is None
    assert report.display(bad)=='—'


def test_mismatched_index_dates_cannot_produce_a_comparison():
    r=row();r['result']['books']['benchmark']['valued_through']='2026-11-19'
    assert report.excess(r['result']['books'],'xgboostV3:walk_forward_abs') is None
    assert 'afwijkende waarderingsdatums' in report.markdown(r)


def test_no_history_and_partial_results_are_explicit():
    r=row(status='insufficient_history');r['result']['books']={}
    text=report.markdown(r)
    assert 'ontbrekende cijfers zijn geen 0%' in text
    assert 'Indexresultaat ontbreekt' in text
    assert 'tussentijdse' in text
    assert 'geen definitieve uitslag' in report.telegram(r)


def test_eur_benchmark_and_eight_portfolios_fit_telegram():
    r=row('europe_ml_10d:123');r['config'].update(currency='EUR',benchmark='EXSA.DE')
    r['result']['books'].update({k:deepcopy(r['result']['books']['benchmark']) for k in report.LABELS})
    text=report.telegram(r)
    assert 'EXSA.DE' in text and 'EUR' in text
    assert len(text.encode('utf-16-le'))//2<3900


def test_safe_files_and_raw_source_report_survive_without_notifications(tmp_path,monkeypatch):
    monkeypatch.setenv('GITHUB_STEP_SUMMARY',str(tmp_path/'summary.md'))
    r=row('../../unsafe:123')
    path=report.save(r,tmp_path/'results')
    assert path.parent==tmp_path/'results'
    assert json.loads(path.with_suffix('.json').read_text())['run_key']==r['run_key']
    assert '+2.50' in path.read_text() and '+2.50' in (tmp_path/'summary.md').read_text()


def test_latest_attempt_is_shown_even_if_it_failed_and_horizons_stay_separate():
    conn=MagicMock();cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value=[row(status='error'),row('ml_compare_10d:122'),row('ml_compare_30d:124')]
    rows,limited=report.latest_rows(conn)
    assert [r['run_key'] for r in rows]==['ml_compare_10d:123','ml_compare_30d:124']
    assert rows[0]['status']=='error' and not limited
    query=cur.execute.call_args.args[0]
    assert 'selection_snapshot' not in query and 'research_backtest_cache' not in query
    assert 'LIMIT 201' in query


def test_export_index_never_hides_bounded_inventory(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('GITHUB_STEP_SUMMARY',str(tmp_path/'summary'))
    monkeypatch.setattr(report,'latest_rows',lambda conn:([row()],True))
    report.export_stored(MagicMock())
    index=Path('results/backtest-reports/index.md').read_text()
    assert 'Begrensd' in index
    assert '+2.50' in (tmp_path/'summary').read_text()


def install_notifications(monkeypatch, notices):
    import analyses.backtest_telegram as tg
    import common.research_r2 as r2
    import common.notify as mail
    for k in ('TELEGRAM_TOKEN','TELEGRAM_CHAT_ID','EMAIL_USER','EMAIL_PASS','EMAIL_RECEIVER'):
        monkeypatch.setenv(k,'configured')
    monkeypatch.setattr(r2,'connect',lambda *a,**k:MagicMock())
    monkeypatch.setattr(tg,'notify',notices)
    monkeypatch.setattr(mail,'send_email',lambda *a,**k:True)


def test_telegram_and_email_use_durable_notice_transport(monkeypatch):
    calls=[]
    def notify(conn,key,token,chat,sender=None,formatter=None):
        text=formatter({k:v for k,v in row().items() if k in ('run_key','status','config','result')})
        calls.append(text)
        if sender:
            assert sender(text,token,chat)==('sent',None)
        return 1
    install_notifications(monkeypatch,notify)
    report.send([row()])
    assert len(calls)==2
    assert calls[0].startswith('📊') and calls[1].startswith('E-mailoverzicht')


def test_email_is_attempted_when_telegram_is_not_confirmed(monkeypatch):
    seen=[]
    def notify(conn,key,token,chat,sender=None,formatter=None):
        seen.append(bool(sender))
        if sender:return 1
        raise RuntimeError('uncertain')
    install_notifications(monkeypatch,notify)
    with pytest.raises(RuntimeError,match='mail is afzonderlijk verwerkt'):
        report.send([row()])
    assert seen==[False,True]


def test_changed_results_are_not_sent_as_the_frozen_report(monkeypatch):
    def notify(conn,key,token,chat,sender=None,formatter=None):
        if sender:return 1
        current=row();current['status']='partial'
        return formatter(current)
    install_notifications(monkeypatch,notify)
    with pytest.raises(RuntimeError,match='niet bevestigd'):
        report.send([row()])


def test_report_mode_has_no_supabase_secret_and_does_not_invoke_smoke_or_training():
    workflow=yaml.load(Path('.github/workflows/research_r2_smoke.yml').read_text(),Loader=yaml.BaseLoader)
    job=workflow['jobs']['smoke']
    assert 'SUPABASE_DB_URL' not in job['env']
    read=next(s for s in job['steps'] if 'analyses.backtest_report' in s.get('run',''))
    assert read['if']=="steps.request.outputs.mode == 'report'"
    assert '--stored --notify' in read['run']
    assert 'SUPABASE_DB_URL' not in read.get('env',{})
    verify=next(s for s in job['steps'] if 'maintenance.research_r2_smoke' in s.get('run',''))
    assert verify['if']=="steps.request.outputs.mode == 'verify'"
    assert workflow['concurrency']['group']=='research-r2-store'


def test_telegram_is_one_fixed_ten_day_overview_and_email_stays_detailed(monkeypatch):
    rows=[row('ml_compare_10d:123'),row('europe_ml_10d:456'),row('ml_compare_5d:789')]
    rows[1]['config'].update(currency='EUR',benchmark='EXSA.DE')
    rows[2]['result']['books']['xgboostV3:walk_forward_abs']['net_return_pct']=999
    text=report.telegram_summary(rows)
    assert '10 handelsdagen' in text and 'VS · USD' in text and 'Europa · EUR' in text
    assert 'XGBoost V3: +4,50% | +2,50 pp' in text
    assert '999' not in text and 'ml_compare_' not in text and 'Max. terugval' not in text
    assert 'SPY' in text and 'EXSA.DE' in text and 'alle horizons' in text
    calls=[]
    def notify(conn,key,token,chat,sender=None,formatter=None):
        calls.append(formatter(rows[0]))
        return 0 if sender else 1  # Already delivered mail must remain deduplicated.
    install_notifications(monkeypatch,notify)
    report.send(rows)
    assert len(calls)==2  # One Telegram overview and one durable email lookup, never per-run spam.
    assert 'ml_compare_5d:789' in calls[1] and '+999.00%' in calls[1]


def test_summary_does_not_replace_missing_ten_day_results_with_a_better_horizon():
    text=report.telegram_summary([row('ml_compare_5d:123')])
    assert text.count('Geen opgeslagen 10-daagse vergelijking.')==2
    assert '+4,50%' not in text


def test_tussentijdse_summary_and_missing_index_numbers_remain_explicit():
    r=row(status='pending_final_period');r['result']['books'].pop('benchmark')
    text=report.telegram_summary([r])
    assert 'tussentijds' in text and 'Index SPY: —' in text and '| —' in text
