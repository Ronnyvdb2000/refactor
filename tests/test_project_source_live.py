"""Daily source preparation, current-input checks and durable publication."""
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from maintenance import project_r2_source_live as source
from test_project_checkpoint import native


def fake_engine(bot='hoogl'):
    strategy = {'hoogl':'bot_01hoogl','beurssign':'bot_01beurssig','can-slim':'bot_00cs','mr-orb':'bot_00mr_orb'}[bot]
    config=dict(bestand_suffix='x',strategie=strategy,top_n=5)
    if bot in ('mr-orb','can-slim'): config['day_snapshot_policy']='first_observation'
    return SimpleNamespace(MODUS_CFG={'live':config},
        bouw_bestandslijst=lambda suffix:['universe'],label_voor=lambda name:'US',
        load_tickers_from_file=lambda name:['SAFE','NEW'],
        send_telegram_report=lambda message:True,send_email=lambda *args:True)


def envelope(monkeypatch, engine, bot='hoogl', now=None):
    now = now or datetime.now(timezone.utc)
    for key, value in dict(GITHUB_SHA='code', GITHUB_RUN_ID='42', GITHUB_RUN_ATTEMPT='1').items():
        monkeypatch.setenv(key, value)
    payload = dict(version=1, bot=bot, identity=source.identity(), day=str(now.date()),
        started_at=now.isoformat(), completed_at=now.isoformat(), inputs=source.inputs(engine),
        rows=[dict(ticker='SAFE',datum=str(now.date()),strategie=engine.MODUS_CFG['live']['strategie'],
                   beurs='US',koers=12.345678901,parameters={})], telegram=['report'],
        email=[dict(subject='source',body='report')],scan_error=None,scan_complete=True)
    return dict(payload=payload,sha256=source.digest(payload))


def install(monkeypatch,tmp_path,engine):
    monkeypatch.setattr(source,'engine_for',lambda bot:engine)
    monkeypatch.setattr(source,'PATH',tmp_path/'prepared.json')
    monkeypatch.setattr(source,'RECEIPT',tmp_path/'receipt.json')
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')


@pytest.mark.parametrize('change',['digest','sha','attempt','bot','age','future','config','universe','policy','duplicate','strategy','exchange','price'])
def test_changed_or_invalid_preparation_rejects(monkeypatch,change):
    engine = fake_engine()
    now = datetime(2026,12,12,12,tzinfo=timezone.utc)
    data = envelope(monkeypatch,engine,now=now)
    if change == 'digest': data['sha256']='bad'
    if change == 'sha': monkeypatch.setenv('GITHUB_SHA','changed')
    if change == 'attempt': monkeypatch.setenv('GITHUB_RUN_ATTEMPT','2')
    if change == 'bot': data['payload']['bot']='beurssign'
    if change == 'age': now += timedelta(hours=7)
    if change == 'future': data['payload']['completed_at']=(now+timedelta(seconds=1)).isoformat()
    if change == 'config': engine.MODUS_CFG['live']['top_n']=3
    if change == 'universe': engine.load_tickers_from_file=lambda name:['NEW']
    if change == 'policy': data['payload']['inputs']['corporate_policy']='changed'
    if change == 'duplicate': data['payload']['rows']*=2
    if change == 'strategy': data['payload']['rows'][0]['strategie']='other'
    if change == 'exchange': data['payload']['rows'][0]['beurs']='other'
    if change == 'price': data['payload']['rows'][0]['koers']=None
    if change != 'digest': data['sha256']=source.digest(data['payload'])
    with pytest.raises(ValueError):source.validate(data,'hoogl',engine,now)


def test_preparation_has_no_writer_or_delivery_and_retains_partial_failure(monkeypatch,tmp_path):
    engine=fake_engine()
    install(monkeypatch,tmp_path,engine)
    data=envelope(monkeypatch,engine)
    monkeypatch.setattr(source,'require_backend',lambda:None)
    from common import project_db
    monkeypatch.setattr(project_db,'connect',lambda **kw:pytest.fail('Preparation must not connect'))
    engine.send_email=lambda *args:pytest.fail('No email during preparation')
    engine.send_telegram_report=engine.send_email
    def run(mode, *, store_selection, telegram, email):
        assert mode=='live'
        assert store_selection(**data['payload']['rows'][0])
        telegram('incomplete')
        email('incomplete','provider stopped')
        raise RuntimeError('Yahoo provider stopped')
    engine.run_engine=run
    source.prepare('hoogl')
    payload=json.loads(source.PATH.read_text())['payload']
    assert payload['rows']==data['payload']['rows']
    assert payload['scan_error']=='Yahoo provider stopped'
    assert not source.RECEIPT.exists()


def test_report_requires_durable_receipt_then_reports_partial_failure(monkeypatch,tmp_path):
    engine=fake_engine()
    install(monkeypatch,tmp_path,engine)
    data=envelope(monkeypatch,engine)
    data['payload']['scan_error']='provider stopped'
    data['sha256']=source.digest(data['payload'])
    source.PATH.write_text(json.dumps(data))
    deliveries=[]
    engine.send_telegram_report=lambda body:deliveries.append('telegram') or True
    engine.send_email=lambda *args:deliveries.append('email') or True
    receipt=dict(status='published',identity=source.identity(),bot='hoogl',rows=1,sha256='wrong')
    source.RECEIPT.write_text(json.dumps(receipt))
    with pytest.raises(ValueError,match='acknowledgement'):source.notify('hoogl')
    assert not deliveries
    receipt['sha256']=data['sha256']
    source.RECEIPT.write_text(json.dumps(receipt))
    with pytest.raises(RuntimeError,match='incomplete'):source.notify('hoogl')
    assert deliveries==['telegram','email']


@pytest.mark.parametrize('filename,job',[('run_01hoogl.yml','bot-01hoogl-r2'),('run_01beurssign.yml','bot-01beurssig-r2'),('run_00cs.yml','bot-00cs-r2')])
def test_only_bounded_publication_holds_writer(filename,job):
    jobs=yaml.safe_load((Path('.github/workflows')/filename).read_text())['jobs']
    prepare=jobs['prepare-source-r2'];publish=jobs[job];report=jobs['report-source-r2']
    assert prepare['concurrency']['group']=='refactor-yahoo-daily'
    assert publish['concurrency']['group']=='project-r2-writer'
    assert publish['needs']==['backend','prepare-source-r2']
    assert report['needs']==job and 'concurrency' not in report
    if filename in ('run_00cs.yml','run_01beurssign.yml'):
        materialize=[s for s in prepare['steps'] if 'provider_live fetch' in s.get('run','')]
        assert len(materialize)==1
        assert set(materialize[0]['env'])=={'SHARED_MANIFEST_KEY','R2_ENDPOINT_URL','R2_BUCKET','R2_ACCESS_KEY_ID','R2_SECRET_ACCESS_KEY'}
        assert 'secrets.' not in json.dumps(prepare['env'])
        assert all('secrets.' not in json.dumps(s) for s in prepare['steps'] if s is not materialize[0])
    else:
        assert 'secrets.' not in json.dumps(prepare)
    assert 'secrets.EMAIL' not in json.dumps(publish)
    assert 'secrets.TELEGRAM' not in json.dumps(publish)
    assert 'secrets.R2' not in json.dumps(report)


@pytest.mark.parametrize('bot',['hoogl','beurssign','can-slim'])
def test_native_atomic_publication_idempotence_and_fresh_replay(native,monkeypatch,tmp_path,bot):
    import psycopg2
    from common.backtest_storage import R2Store,MARKER
    from common import project_checkpoint as checkpoint
    from common.project_journal import Journal
    from common.project_runtime import prepared
    from test_project_runtime import FilesS3,clear_runner
    source_dsn,local_dsn=native
    with psycopg2.connect(source_dsn) as conn,conn.cursor() as cur:
        cur.execute('CREATE TABLE public.selecties(id bigserial PRIMARY KEY,ticker text,datum text,'
                    'strategie text,beurs text,koers real,parameters jsonb,created_at timestamptz DEFAULT now())')
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    snapshot=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(snapshot['manifest'][MARKER]['sha256'],snapshot['manifest'])
    engine=fake_engine(bot)
    # Old strict preparations must still abort and roll back every new row.
    engine.MODUS_CFG['live']['day_snapshot_policy']='strict'
    install(monkeypatch,tmp_path,engine)
    data=envelope(monkeypatch,engine,bot)
    source.PATH.write_text(json.dumps(data))
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects):
        source.publish(bot)
        assert json.loads(source.RECEIPT.read_text())['rows_written']==1
        source.publish(bot)
        assert json.loads(source.RECEIPT.read_text())['rows_written']==0
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects) as runtime:
        with runtime.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT ticker FROM public.selecties')
            assert cur.fetchall()==[('SAFE',)]
        row=data['payload']['rows'][0]
        data['payload']['rows']=[{**row,'ticker':'NEW'},{**row,'koers':99}]
        data['sha256']=source.digest(data['payload'])
        source.PATH.write_text(json.dumps(data))
        source.RECEIPT.unlink()
        with pytest.raises(ValueError,match='immutable source'):source.publish(bot)
        assert not source.RECEIPT.exists()
        with runtime.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT ticker FROM public.selecties')
            assert cur.fetchall()==[('SAFE',)]


def test_original_nonfatal_data_limitations_are_marked_without_inventing_scan_success(monkeypatch,tmp_path):
    engine=fake_engine()
    install(monkeypatch,tmp_path,engine)
    envelope(monkeypatch,engine)
    monkeypatch.setattr(source,'require_backend',lambda:None)
    def run(mode, *, store_selection, telegram, email):
        email('[ONVOLLEDIG] source','one provider snapshot unavailable')
        return dict(scan_complete=False,selected=0,stored=0)
    engine.run_engine=run
    source.prepare('hoogl')
    payload=json.loads(source.PATH.read_text())['payload']
    assert payload['scan_complete'] is False
    assert payload['scan_error'] is None  # Preserve the engine's nonfatal-warning behavior.


def test_immutable_conflict_reports_selection_and_rolls_back(monkeypatch,tmp_path):
    from unittest.mock import MagicMock
    from common import project_db, db_logger
    engine=fake_engine()
    install(monkeypatch,tmp_path,engine)
    data=envelope(monkeypatch,engine)
    source.PATH.write_text(json.dumps(data))
    monkeypatch.setattr(source,'CONFLICT',tmp_path/'conflict.json')
    monkeypatch.setattr(project_db,'current_runtime',lambda:object())
    conn=MagicMock()
    conn.__enter__.return_value=conn
    cursor=conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value=[(True,)]
    monkeypatch.setattr(project_db,'connect',lambda **kw:conn)
    write=MagicMock();monkeypatch.setattr(db_logger,'_write_selectie',write)
    with pytest.raises(ValueError,match='SAFE'):
        source.publish('hoogl')
    write.assert_not_called()
    assert conn.__exit__.call_args.args[0] is ValueError
    assert not source.RECEIPT.exists()
    report=json.loads(source.CONFLICT.read_text())
    assert report['selection']['ticker']=='SAFE'
    assert report['existing_snapshot_preserved'] is True
    assert report['prepared_sha256']==data['sha256']


def test_source_specific_day_guard_runs_before_any_selection_write(monkeypatch, tmp_path):
    from unittest.mock import MagicMock
    from common import project_db, db_logger
    engine = fake_engine()
    engine.guard_publication = MagicMock(side_effect=ValueError('Existing day snapshot'))
    install(monkeypatch, tmp_path, engine)
    data = envelope(monkeypatch, engine)
    source.PATH.write_text(json.dumps(data))
    monkeypatch.setattr(project_db, 'current_runtime', lambda: object())
    conn = MagicMock(); conn.__enter__.return_value = conn
    monkeypatch.setattr(project_db, 'connect', lambda **kw: conn)
    write = MagicMock(); monkeypatch.setattr(db_logger, '_write_selectie', write)
    with pytest.raises(ValueError, match='day snapshot'):
        source.publish('hoogl')
    engine.guard_publication.assert_called_once()
    write.assert_not_called()
    assert conn.__exit__.call_args.args[0] is ValueError
    assert not source.RECEIPT.exists()


@pytest.mark.parametrize('bot',['mr-orb','can-slim'])
def test_native_daily_observations_preserve_first_snapshot_and_replay(native,monkeypatch,tmp_path,bot):
    import psycopg2
    from common.backtest_storage import R2Store,MARKER
    from common import project_checkpoint as checkpoint
    from common.project_journal import Journal
    from common.project_runtime import prepared
    from test_project_runtime import FilesS3,clear_runner
    fixture=json.loads((Path(__file__).parent/'fixtures/mr_orb_same_day_observations.json').read_text())
    source_dsn,local_dsn=native
    with psycopg2.connect(source_dsn) as conn,conn.cursor() as cur:
        cur.execute('CREATE TABLE public.selecties(id bigserial PRIMARY KEY,ticker text,datum text,'
                    'strategie text,beurs text,koers real,parameters jsonb,created_at timestamptz DEFAULT now(),'
                    'breakout boolean,stop real)')
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    snapshot=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(snapshot['manifest'][MARKER]['sha256'],snapshot['manifest'])
    engine=fake_engine(bot)
    engine.load_tickers_from_file=lambda name:['PAG.L','NEW']
    engine.label_voor=lambda name:'045 Londen'
    install(monkeypatch,tmp_path,engine)
    data=envelope(monkeypatch,engine,bot)
    day=data['payload']['day']
    morning={**fixture['morning'],'datum':day,'strategie':engine.MODUS_CFG['live']['strategie']}
    afternoon={**fixture['afternoon'],'datum':day,'strategie':engine.MODUS_CFG['live']['strategie']}
    data['payload']['rows']=[morning]
    data['sha256']=source.digest(data['payload']);source.PATH.write_text(json.dumps(data))
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects):
        source.publish(bot)
    # A new current-run envelope, not a replay of an old attempt's artifact.
    monkeypatch.setenv('GITHUB_RUN_ID','43')
    data['payload']['identity']=source.identity()
    data['payload']['rows']=[afternoon,{**afternoon,'ticker':'NEW',
                                      'parameters':{**afternoon['parameters'],'ticker':'NEW'}}]
    data['sha256']=source.digest(data['payload']);source.PATH.write_text(json.dumps(data))
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects):
        source.publish(bot)
        receipt=json.loads(source.RECEIPT.read_text())
        assert receipt['rows_written']==1 and receipt['rows_retained']==1
        assert receipt['changed_observations_retained']==1
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects) as runtime:
        with runtime.connect() as conn,conn.cursor() as cur:
            cur.execute("SELECT koers,parameters,breakout,stop FROM public.selecties WHERE ticker='PAG.L'")
            price,parameters,breakout,stop=cur.fetchone()
            assert price==morning['koers'] and parameters==morning['parameters']
            assert breakout==morning['parameters']['breakout'] and stop==morning['parameters']['stop']
            cur.execute("SELECT koers FROM public.selecties WHERE ticker='NEW'")
            assert cur.fetchone()[0]==afternoon['koers']
        # Repeated publication creates no duplicate and preserves both records.
        source.publish(bot)
        assert json.loads(source.RECEIPT.read_text())['rows_written']==0


@pytest.mark.parametrize('bot,policy',[('hoogl','first_observation'),('mr-orb','strict'),('can-slim','strict')])
def test_first_observation_exception_cannot_spread_to_other_sources_or_old_preparations(monkeypatch,tmp_path,bot,policy):
    from unittest.mock import MagicMock
    from common import project_db,db_logger
    engine=fake_engine(bot)
    engine.MODUS_CFG['live']['day_snapshot_policy']=policy
    install(monkeypatch,tmp_path,engine)
    data=envelope(monkeypatch,engine,bot)
    source.PATH.write_text(json.dumps(data))
    monkeypatch.setattr(source,'CONFLICT',tmp_path/'conflict.json')
    monkeypatch.setattr(project_db,'current_runtime',lambda:object())
    conn=MagicMock();conn.__enter__.return_value=conn
    cursor=conn.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value=[(True,)]
    monkeypatch.setattr(project_db,'connect',lambda **kw:conn)
    write=MagicMock();monkeypatch.setattr(db_logger,'_write_selectie',write)
    with pytest.raises(ValueError,match='immutable source'):source.publish(bot)
    write.assert_not_called()
    assert not source.RECEIPT.exists()


def test_retained_hoogland_day_does_not_insert_or_report_new_scan(monkeypatch,tmp_path):
    from unittest.mock import MagicMock
    from common import project_db,db_logger
    engine=fake_engine()
    engine.guard_publication=MagicMock(return_value=dict(status='retained_existing_day',rows_retained=3))
    install(monkeypatch,tmp_path,engine)
    data=envelope(monkeypatch,engine)
    source.PATH.write_text(json.dumps(data))
    monkeypatch.setattr(project_db,'current_runtime',lambda:object())
    conn=MagicMock();conn.__enter__.return_value=conn
    monkeypatch.setattr(project_db,'connect',lambda **kw:conn)
    write=MagicMock();monkeypatch.setattr(db_logger,'_write_selectie',write)
    engine.send_telegram_report=MagicMock();engine.send_email=MagicMock()
    source.publish('hoogl')
    receipt=json.loads(source.RECEIPT.read_text())
    assert receipt['rows_written']==0
    assert receipt['retained_day']['rows_retained']==3
    write.assert_not_called()
    source.notify('hoogl')
    engine.send_telegram_report.assert_not_called();engine.send_email.assert_not_called()


def test_native_hoogland_whole_day_retention_and_fresh_journal_replay(native,monkeypatch,tmp_path):
    import psycopg2
    from common.backtest_storage import R2Store,MARKER
    from common import project_checkpoint as checkpoint
    from common.project_journal import Journal
    from common.project_runtime import prepared
    from maintenance.project_r2_hoogland_source import guard_publication
    from test_project_runtime import FilesS3,clear_runner
    source_dsn,local_dsn=native
    with psycopg2.connect(source_dsn) as conn,conn.cursor() as cur:
        cur.execute('CREATE TABLE public.selecties(id bigserial PRIMARY KEY,ticker text,datum text,'
                    'strategie text,beurs text,koers real,parameters jsonb,created_at timestamptz DEFAULT now())')
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    snapshot=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(snapshot['manifest'][MARKER]['sha256'],snapshot['manifest'])
    engine=fake_engine();engine.guard_publication=guard_publication
    install(monkeypatch,tmp_path,engine)
    data=envelope(monkeypatch,engine)
    available=data['payload']['completed_at']
    data['payload']['scan_report']=dict(origin_identity=source.identity(),available_at=available)
    data['payload']['rows'][0]['parameters']=dict(source_origin_run_id='42',source_available_at=available)
    data['sha256']=source.digest(data['payload']);source.PATH.write_text(json.dumps(data))
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects):source.publish('hoogl')
    monkeypatch.setenv('GITHUB_RUN_ID','43')
    data['payload']['identity']=source.identity()
    row=data['payload']['rows'][0]
    data['payload']['rows']=[{**row,'ticker':'NEW'},{**row,'koers':99}]
    data['sha256']=source.digest(data['payload']);source.PATH.write_text(json.dumps(data))
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects):
        source.publish('hoogl')
        receipt=json.loads(source.RECEIPT.read_text())
        assert receipt['rows_written']==0 and receipt['retained_day']['rows_retained']==1
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects) as runtime:
        with runtime.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT ticker,koers,parameters FROM public.selecties')
            rows=cur.fetchall()
            assert len(rows)==1 and rows[0][0]=='SAFE' and rows[0][1]==pytest.approx(row['koers'])
            assert rows[0][2]['source_origin_run_id']=='42'
