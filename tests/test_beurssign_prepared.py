"""Daily decision availability, immutable days and an actual native R2 replay."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from maintenance import project_r2_beurssign_source as adapter
from maintenance import project_r2_source_live as source
from strats import bot_01beurssign as bot
from test_project_checkpoint import native

NOW = datetime(2026, 12, 22, 21, tzinfo=timezone.utc)


class Clock(datetime):
    current = NOW

    @classmethod
    def now(cls, tz=None):
        return cls.current if tz else cls.current.replace(tzinfo=None)


def signal(ticker='ARCAD.AS', day='2026-12-21', price=10.):
    return bot.BeursSigSignaal(ticker=ticker, price=price, score=3, max_score=3,
        is_us=False, vwap20_pct=.01, vwap50_pct=.02, vol_ratio_20d=2.,
        overhead_cleared=True, insider_net_shares=float('nan'),
        vwap_label='vwap', overhead_label='overhead', volume_label='volume',
        insider_label='not applicable', signal_date=day)


@pytest.fixture
def scan(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    Clock.current = NOW
    monkeypatch.setattr(source,'datetime',Clock)
    monkeypatch.setattr(adapter,'datetime',Clock)
    for key,value in dict(GITHUB_SHA='code',GITHUB_RUN_ID='42',GITHUB_RUN_ATTEMPT='1',
                          PROJECT_DB_BACKEND='r2').items():
        monkeypatch.setenv(key,value)
    monkeypatch.delenv('SOURCE_PIPELINE_SLOT',raising=False)
    monkeypatch.setattr(source,'require_backend',lambda:None)
    monkeypatch.setattr(bot,'today_str',lambda:Clock.current.date().isoformat())
    monkeypatch.setattr(bot,'bouw_bestandslijst',lambda suffix:['tickers_041x.txt'])
    monkeypatch.setattr(bot,'label_voor',lambda filename:'041 Benelux Ierland')
    monkeypatch.setattr(bot,'load_tickers_from_file',lambda filename:['ARCAD.AS'])
    monkeypatch.setattr(bot.time,'sleep',lambda *a:None)
    for name in ('log_selectie','send_telegram_report','send_email'):
        monkeypatch.setattr(bot,name,Mock(side_effect=AssertionError('No database or delivery in preparation')))
    analyse=Mock(side_effect=lambda ticker,cfg,us:signal(ticker))
    monkeypatch.setattr(bot,'analyse_with_cooldown',analyse)
    return analyse


def prepared():
    source.prepare('beurssign')
    return json.loads(source.PATH.read_text())


def test_real_engine_preserves_quote_day_but_never_backdates_daily_decision(scan):
    data=prepared();payload=data['payload'];row=payload['rows'][0]
    assert row['datum']=='2026-12-22' and row['koers']==10.
    assert row['parameters']['signal_date']=='2026-12-21'
    assert row['parameters']['source_signal_date']=='2026-12-21'
    assert row['parameters']['source_observed_at']==NOW.isoformat()
    assert row['parameters']['source_available_at']==NOW.isoformat()
    assert row['parameters']['source_origin_run_id']=='42'
    assert payload['scan_report']['decision_date']=='2026-12-22'
    assert payload['scan_complete'] is True
    bot.log_selectie.assert_not_called();bot.send_email.assert_not_called()
    bot.send_telegram_report.assert_not_called()


def test_same_cached_analysis_keeps_observation_time_across_exchanges(scan,monkeypatch):
    monkeypatch.setattr(bot,'bouw_bestandslijst',lambda suffix:['tickers_041x.txt','tickers_042x.txt'])
    monkeypatch.setattr(bot,'label_voor',lambda filename:filename)
    data=prepared()
    assert scan.call_count==1 and len(data['payload']['rows'])==2
    assert {r['parameters']['source_observed_at'] for r in data['payload']['rows']}=={NOW.isoformat()}


def test_provider_error_discards_partial_collection_and_stale_artifacts(scan,monkeypatch):
    monkeypatch.setattr(bot,'load_tickers_from_file',lambda name:['ARCAD.AS','BAD'])
    scan.side_effect=[signal(),RuntimeError('synthetic provider failure')]
    source.PATH.parent.mkdir(exist_ok=True);source.PATH.write_text('{"stale":true}')
    source.RECEIPT.parent.mkdir(exist_ok=True);source.RECEIPT.write_text('{"stale":true}')
    with pytest.raises(ValueError,match='no publication'):source.prepare('beurssign')
    assert not source.PATH.exists() and not source.RECEIPT.exists()


def test_midnight_or_changed_inputs_cannot_publish(scan,monkeypatch):
    def crossing(*args):
        Clock.current=NOW+timedelta(days=1)
        return signal()
    scan.side_effect=crossing
    with pytest.raises(ValueError,match='day or inputs changed'):source.prepare('beurssign')
    assert not source.PATH.exists()


def test_old_central_slot_stops_before_provider_calls(scan,monkeypatch):
    monkeypatch.setenv('SOURCE_PIPELINE_SLOT','2026-12-21T20:05:00+00:00')
    with pytest.raises(ValueError,match='another UTC day'):source.prepare('beurssign')
    scan.assert_not_called()
    assert not source.PATH.exists()


def test_future_signal_does_not_forward_even_an_earlier_valid_selection(scan,monkeypatch):
    monkeypatch.setattr(bot,'load_tickers_from_file',lambda name:['ARCAD.AS','BAD'])
    scan.side_effect=[signal(),signal('BAD','2026-12-23')]
    sink=Mock()
    with pytest.raises(ValueError,match='future'):
        adapter.run_engine('live',store_selection=sink,telegram=lambda *a:True,email=lambda *a:True)
    sink.assert_not_called()


@pytest.mark.parametrize('change',['selection_day','decision_day','origin','available','observation','signal'])
def test_publication_revalidates_availability_not_just_envelope_digest(scan,change):
    data=prepared();payload=data['payload'];row=payload['rows'][0]
    if change=='selection_day':row['datum']='2026-12-21'
    if change=='decision_day':payload['scan_report']['decision_date']='2026-12-21'
    if change=='origin':row['parameters']['source_origin_run_id']='99'
    if change=='available':row['parameters']['source_available_at']=(NOW-timedelta(days=1)).isoformat()
    if change=='observation':row['parameters']['source_observed_at']=(NOW+timedelta(seconds=1)).isoformat()
    if change=='signal':row['parameters']['source_signal_date']='2026-12-23'
    data['sha256']=source.digest(payload)
    with pytest.raises(ValueError):source.validate(data,'beurssign',adapter,NOW)


@pytest.mark.parametrize('change',['other_origin','other_available','partial','disjoint','empty_new','legacy'])
def test_existing_daily_decision_cannot_be_mixed_or_replaced(scan,change):
    payload=prepared()['payload'];row=payload['rows'][0]
    existing=[(row['ticker'],row['datum'],row['beurs'],'42',NOW.isoformat())]
    if change=='other_origin':existing[0]=(*existing[0][:3],'41',NOW.isoformat())
    if change=='other_available':existing[0]=(*existing[0][:4],(NOW-timedelta(seconds=1)).isoformat())
    if change=='partial':existing.append(('OTHER',row['datum'],row['beurs'],'42',NOW.isoformat()))
    if change=='disjoint':existing[0]=('OTHER',*existing[0][1:])
    if change=='legacy':existing[0]=(*existing[0][:3],None,None)
    cursor=Mock();cursor.fetchall.return_value=existing
    rows=[] if change=='empty_new' else payload['rows']
    with pytest.raises(ValueError,match='day snapshot'):adapter.guard_publication(cursor,payload,rows)


def test_initial_publication_and_exact_replay_pass_whole_day_guard(scan):
    payload=prepared()['payload'];row=payload['rows'][0];cursor=Mock()
    cursor.fetchall.return_value=[]
    adapter.guard_publication(cursor,payload,payload['rows'])
    cursor.fetchall.return_value=[(row['ticker'],row['datum'],row['beurs'],'42',NOW.isoformat())]
    adapter.guard_publication(cursor,payload,payload['rows'])


def test_workflow_binds_collection_to_exact_central_slot():
    root=Path(__file__).resolve().parents[1]
    doc=yaml.load((root/'.github/workflows/run_01beurssign.yml').read_text(),Loader=yaml.BaseLoader)
    assert doc['jobs']['prepare-source-r2']['env']['SOURCE_PIPELINE_SLOT']=='${{ inputs.pipeline_slot }}'
    assert source.BOTS['beurssign']=='maintenance.project_r2_beurssign_source'


def test_native_daily_decision_preserves_previous_day_and_survives_fresh_restore(native,scan,monkeypatch):
    import psycopg2
    from common.backtest_storage import R2Store,MARKER
    from common import project_checkpoint as checkpoint
    from common.project_journal import Journal
    from common.project_runtime import prepared as runtime
    from test_project_runtime import FilesS3,clear_runner
    source_dsn,local_dsn=native
    with psycopg2.connect(source_dsn) as conn,conn.cursor() as cur:
        cur.execute('CREATE TABLE public.selecties(id bigserial PRIMARY KEY,ticker text,datum text,'
                    'strategie text,beurs text,koers real,parameters jsonb,created_at timestamptz DEFAULT now(),score real,rank real,vol_ratio_20d real,breakout boolean,grafiek text)')
        cur.execute("INSERT INTO public.selecties(ticker,datum,strategie,beurs,koers,parameters,score) "
                    "VALUES('ARCAD.AS','2026-12-21','bot_01beurssig','041 Benelux Ierland',9,'{\"score\":2}',2)")
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    snapshot=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(snapshot['manifest'][MARKER]['sha256'],snapshot['manifest'])
    prepared()
    clear_runner(local_dsn)
    with runtime(local_dsn,journal,snapshot['manifest'],objects):
        source.publish('beurssign')
        assert json.loads(source.RECEIPT.read_text())['rows_written']==1
        source.publish('beurssign')
        assert json.loads(source.RECEIPT.read_text())['rows_written']==0
    clear_runner(local_dsn)
    with runtime(local_dsn,journal,snapshot['manifest'],objects) as restored:
        with restored.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT datum,koers,score,parameters FROM public.selecties ORDER BY datum')
            old,new=cur.fetchall()
            assert old==('2026-12-21',9.,2.,dict(score=2))
            assert new[:3]==('2026-12-22',10.,3.)
            assert new[3]['source_signal_date']=='2026-12-21'
        changed=json.loads(source.PATH.read_text());value=changed['payload']['rows'][0]
        changed['payload']['rows'].append(dict(value,ticker='NEW'))
        monkeypatch.setattr(bot,'load_tickers_from_file',lambda name:['ARCAD.AS','NEW'])
        changed['payload']['inputs']=source.inputs(adapter)
        changed['sha256']=source.digest(changed['payload']);source.PATH.write_text(json.dumps(changed))
        with pytest.raises(ValueError,match='day snapshot'):source.publish('beurssign')
        with restored.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT count(*) FROM public.selecties')
            assert cur.fetchone()[0]==2


def pause_collection(scan, monkeypatch):
    monkeypatch.setattr(bot,'load_tickers_from_file',lambda name:['ARCAD.AS','BAD','NEXT'])
    scan.side_effect=[signal(), bot.DataUnavailable('missing history'), bot.YahooRateLimited('limited')]
    from maintenance.source_scan_checkpoint import PreparationPaused
    with pytest.raises(PreparationPaused,match='checkpoint saved'):
        source.prepare('beurssign')
    assert adapter.CHECKPOINT.exists() and not source.PATH.exists()
    saved=json.loads(adapter.CHECKPOINT.read_text())
    assert len(saved['payload']['records'])==2
    assert json.dumps(['NEXT',False]) not in saved['payload']['records']
    return saved


def resume_collection(saved, monkeypatch):
    from maintenance import source_scan_checkpoint as checkpoint
    checkpoint.CONTEXT.write_text(json.dumps(dict(identity=saved['payload']['identity'])))
    path=Path('resume-source/beurssign_checkpoint.json');path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(saved))
    monkeypatch.setenv('SOURCE_RESUME_RUN_ID','42')
    monkeypatch.setenv('GITHUB_RUN_ID','43')
    Clock.current=NOW+timedelta(hours=1,minutes=1)


def test_rate_limit_checkpoints_and_resumes_only_unfinished_analyses(scan,monkeypatch):
    saved=pause_collection(scan,monkeypatch)
    resume_collection(saved,monkeypatch)
    scan.reset_mock();scan.side_effect=lambda ticker,cfg,us:signal(ticker)
    payload=prepared()['payload']
    assert [call.args[0] for call in scan.call_args_list]==['NEXT']
    assert len(payload['rows'])==2
    assert payload['scan_complete'] is False  # Missing history remains visible.
    assert payload['scan_report']['resumed_observations']==2
    rows={r['ticker']:r for r in payload['rows']}
    assert rows['ARCAD.AS']['parameters']['source_observed_at']==NOW.isoformat()
    assert rows['NEXT']['parameters']['source_observed_at']==Clock.current.isoformat()
    assert {r['parameters']['source_origin_run_id'] for r in payload['rows']}=={'42'}
    assert payload['scan_report']['origin_identity']==saved['payload']['identity']


@pytest.mark.parametrize('change',['cooldown','day','sha','inputs','digest','market'])
def test_resume_rejects_invalid_checkpoint_before_any_provider_request(scan,monkeypatch,change):
    from common.source_manifest import digest
    saved=pause_collection(scan,monkeypatch)
    resume_collection(saved,monkeypatch)
    if change=='cooldown':Clock.current=NOW+timedelta(minutes=59)
    elif change=='day':Clock.current=NOW+timedelta(days=1)
    elif change=='sha':monkeypatch.setenv('GITHUB_SHA','different-code')
    elif change=='inputs':monkeypatch.setattr(bot,'load_tickers_from_file',lambda name:['CHANGED'])
    elif change=='digest':saved['sha256']='bad'
    elif change=='market':
        saved['payload']['records'][json.dumps(['ARCAD.AS',False])]['signal']['is_us']=True
        saved['sha256']=digest(saved['payload'])
    Path('resume-source/beurssign_checkpoint.json').write_text(json.dumps(saved))
    scan.reset_mock()
    with pytest.raises(ValueError):source.prepare('beurssign')
    scan.assert_not_called()
    assert not source.PATH.exists()


def test_second_rate_limit_retains_first_observations_and_origin(scan,monkeypatch):
    saved=pause_collection(scan,monkeypatch)
    resume_collection(saved,monkeypatch)
    scan.reset_mock();scan.side_effect=bot.YahooRateLimited('still limited')
    from maintenance.source_scan_checkpoint import PreparationPaused
    with pytest.raises(PreparationPaused):source.prepare('beurssign')
    newer=json.loads(adapter.CHECKPOINT.read_text())['payload']
    assert newer['identity']['GITHUB_RUN_ID']=='43'
    assert newer['origin_identity']['GITHUB_RUN_ID']=='42'
    assert newer['records']==saved['payload']['records']
    assert [call.args[0] for call in scan.call_args_list]==['NEXT']
    assert not source.PATH.exists()
