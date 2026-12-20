"""Preparation fences, workflow lease separation and real durable publication."""
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
import yaml
from maintenance import project_r2_combi as combi
from test_project_checkpoint import native


def fake_engine():
    return SimpleNamespace(MIN_ATR_PCT=4., MAX_ATR_PCT=25., TOP_N=10,
        FORCE_STATIC_GEWICHTEN=False, MIN_OBSERVATIES=30, GEWICHT_HORIZON='10d',
        herbereken_gewichten=lambda **kw: {'a': .5})


def envelope(monkeypatch, engine, now=None, rows=None):
    now = now or datetime.now(timezone.utc)
    for key, value in dict(GITHUB_SHA='code', GITHUB_RUN_ID='42', GITHUB_RUN_ATTEMPT='1').items():
        monkeypatch.setenv(key, value)
    payload = dict(version=1, identity=combi.identity(), day=str(now.date()),
                   started_at=now.isoformat(), completed_at=now.isoformat(),
                   settings=combi.settings(engine), weights={'a': .5}, rows=rows or [],
                   telegram=[], email=[])
    return dict(payload=payload, sha256=combi.digest(payload))


@pytest.mark.parametrize('change', ['digest', 'code', 'attempt', 'age', 'settings'])
def test_preparation_fails_closed_for_changed_or_expired_inputs(monkeypatch, change):
    engine = fake_engine()
    now = datetime(2026,12,12,12,tzinfo=timezone.utc)
    data = envelope(monkeypatch, engine, now)
    if change == 'digest': data['payload']['rows'].append({})
    if change == 'code': monkeypatch.setenv('GITHUB_SHA','different')
    if change == 'attempt': monkeypatch.setenv('GITHUB_RUN_ATTEMPT','2')
    if change == 'age': now += timedelta(hours=7)
    if change == 'settings': engine.TOP_N = 5
    with pytest.raises(ValueError): combi.validate(data, engine, now)


def test_notify_requires_matching_durable_receipt_before_any_delivery(monkeypatch, tmp_path):
    import combiners
    engine = fake_engine()
    engine.send_telegram = lambda *a, **k: pytest.fail('Uncommitted notification')
    engine.send_email = engine.send_telegram
    monkeypatch.setattr(combiners,'a_trade_combi',engine,raising=False)
    monkeypatch.setattr(combi,'PATH',tmp_path/'prepared.json')
    monkeypatch.setattr(combi,'RECEIPT',tmp_path/'receipt.json')
    data = envelope(monkeypatch,engine)
    data['payload']['telegram']=[dict(message='started',options={})]
    data['sha256']=combi.digest(data['payload'])
    combi.PATH.write_text(json.dumps(data))
    combi.RECEIPT.write_text(json.dumps(dict(status='published',identity=combi.identity(),sha256='wrong')))
    with pytest.raises(ValueError,match='receipt'): combi.notify()


def test_only_publication_holds_shared_writer_queue():
    workflow=yaml.safe_load(Path('.github/workflows/a_trade_combi.yml').read_text())
    jobs=workflow['jobs']
    assert jobs['bot-combi-volatiel-r2']['concurrency']['group']=='project-r2-writer'
    assert jobs['prepare-combi-r2']['concurrency']['group']!='project-r2-writer'
    assert 'concurrency' not in jobs['report-combi-r2']
    assert jobs['bot-combi-volatiel-r2']['needs']==['backend','prepare-combi-r2']
    assert jobs['report-combi-r2']['needs']=='bot-combi-volatiel-r2'
    assert 'secrets.EMAIL' not in json.dumps(jobs['prepare-combi-r2'])
    assert 'secrets.EMAIL' not in json.dumps(jobs['bot-combi-volatiel-r2'])


def test_changed_weights_reject_before_any_publication(monkeypatch,tmp_path):
    import combiners
    from common import project_db
    engine=fake_engine()
    data=envelope(monkeypatch,engine)
    engine.herbereken_gewichten=lambda **kw:{'a':.6}
    monkeypatch.setattr(combiners,'a_trade_combi',engine,raising=False)
    monkeypatch.setattr(project_db,'current_runtime',lambda:object())
    monkeypatch.setattr(project_db,'connect',lambda **kw:pytest.fail('No publication permitted'))
    monkeypatch.setattr(combi,'PATH',tmp_path/'prepared.json')
    combi.PATH.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='weights changed'):combi.publish()


def test_native_publication_replay_is_idempotent_and_conflict_is_atomic(native,monkeypatch,tmp_path):
    import psycopg2
    import combiners
    from common.backtest_storage import R2Store,MARKER
    from common import project_checkpoint as checkpoint
    from common.project_journal import Journal
    from common.project_runtime import prepared
    from test_project_runtime import FilesS3,clear_runner
    source_dsn,local_dsn=native
    with psycopg2.connect(source_dsn) as source,source.cursor() as cur:
        cur.execute('CREATE TABLE public.selecties(id bigserial PRIMARY KEY,ticker text,datum text,'
                    'strategie text,beurs text,koers real,parameters jsonb,atr_pct double precision,created_at timestamptz DEFAULT now())')
    objects=R2Store(FilesS3(),'private-test','project/v1/manifests')
    snapshot=checkpoint.export_and_verify(source_dsn,local_dsn,objects=objects)
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    journal.initialize(snapshot['manifest'][MARKER]['sha256'],snapshot['manifest'])
    engine=fake_engine()
    monkeypatch.setattr(combiners,'a_trade_combi',engine,raising=False)
    monkeypatch.setenv('PROJECT_DB_BACKEND','r2')
    monkeypatch.setattr(combi,'PATH',tmp_path/'prepared.json')
    monkeypatch.setattr(combi,'RECEIPT',tmp_path/'receipt.json')
    row=dict(ticker='SAFE',datum='2026-12-10',strategie='bot_combi_volatiel',beurs='US',
             koers=12.345678901,parameters={'atr_pct':4.693478451388964,
                 'research_signal':{'atr_pct':4.693478451388964,'score':1.55}})
    data=envelope(monkeypatch,engine,rows=[row])
    combi.PATH.write_text(json.dumps(data))
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects) as runtime:
        combi.publish()
        assert json.loads(combi.RECEIPT.read_text())['rows_written']==1
        combi.publish()
        assert json.loads(combi.RECEIPT.read_text())['rows_written']==0
        data['payload']['rows'][0]['parameters'] = {'atr_pct':4.693478451388975,
            'research_signal':{'atr_pct':4.693478451388975,'score':1.55}}
        data['sha256']=combi.digest(data['payload'])
        combi.PATH.write_text(json.dumps(data))
        combi.publish()
        receipt=json.loads(combi.RECEIPT.read_text())
        assert receipt['rows_written']==0 and receipt['rows_retained']==1
        # Exercise the larger observed production drift through SQL coercion,
        # durable publication and readback, not just the pure comparator.
        data['payload']['rows'][0]['parameters'] = {'atr_pct':4.693478451388964+1.6588064255529389e-9,
            'research_signal':{'atr_pct':4.693478451388964+1.6588064255529389e-9,'score':1.55}}
        data['sha256']=combi.digest(data['payload'])
        combi.PATH.write_text(json.dumps(data))
        combi.publish()
        assert json.loads(combi.RECEIPT.read_text())['rows_retained']==1
        with runtime.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT parameters FROM public.selecties')
            assert cur.fetchone()[0]['atr_pct']==4.693478451388964
    clear_runner(local_dsn)
    with prepared(local_dsn,journal,snapshot['manifest'],objects) as runtime:
        with runtime.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT count(*) FROM public.selecties')
            assert cur.fetchone()[0]==1
        data['payload']['rows']=[{**row,'ticker':'NEW'},{**row,'koers':99}]
        data['sha256']=combi.digest(data['payload'])
        combi.PATH.write_text(json.dumps(data))
        combi.RECEIPT.unlink()
        with pytest.raises(ValueError,match='immutable selection'):combi.publish()
        assert not combi.RECEIPT.exists()
        with runtime.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT ticker FROM public.selecties')
            assert cur.fetchall()==[('SAFE',)]
