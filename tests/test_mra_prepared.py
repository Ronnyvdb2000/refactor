from datetime import datetime,timezone
import json
from pathlib import Path
import threading
from unittest.mock import MagicMock

import pytest
import yaml
from maintenance import mra_prepared as mra
from research import filter_ab as ab
from scripts import bot_041mV2 as native
from test_filter_ab import inputs


def prepared_fixture(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path('data').mkdir()
    Path('data/tickers_048a.txt').write_text('A, B')
    for key,value in dict(GITHUB_SHA='a'*40,GITHUB_RUN_ID='123',GITHUB_RUN_ATTEMPT='1',MRA_PREPARE_ATTEMPT='1').items():
        monkeypatch.setenv(key,value)
    info,hist=inputs(.6)
    def scan(**kwargs):
        assert kwargs['notify'] is False and kwargs['fundamental_workers']==2
        recorder=kwargs['recorder_factory']('048',['A','B'],{},mode='weekly')
        recorder.observe_safe('A',info,hist)
        recorder.observe_safe('B',{},None,applied=False,blocked=True)
        recorder.finish_safe(['A'],['B'])
        Path('data/tickers_048x.txt').write_text('A')
        return 'native report'
    monkeypatch.setattr(native,'scan_alle',scan)
    # Preparation has no SQL connection or R2 client, even while calculating A/B.
    monkeypatch.setattr(ab,'project_connect',lambda *a,**kw:pytest.fail('DB during prepare'))
    manifest=mra.prepare('prepared')
    # A publish/deliver job starts with the original checked-out files.
    Path('data/tickers_048x.txt').unlink()
    return manifest


def test_prepare_and_deliver_preserve_values_and_delay_notification(tmp_path,monkeypatch):
    manifest=prepared_fixture(tmp_path,monkeypatch)
    checked,cycles=mra.read('prepared')
    assert checked==manifest and cycles[0]['actual_a']==['A']
    assert cycles[0]['observations'][0]['native_pass_A'] is True
    assert cycles[0]['observations'][1]['blocked'] is True
    send=MagicMock();monkeypatch.setattr(native,'send_telegram',send)
    mra.deliver('prepared')
    assert Path('data/tickers_048x.txt').read_text()=='A'
    assert Path('data/tickers_048a.txt').read_text()=='A, B'
    send.assert_not_called()
    mra.notify('prepared')
    send.assert_called_once_with('native report')


@pytest.mark.parametrize('bad',['sha','run','attempt','age','protocol','file','cycle','source','path'])
def test_artifact_mismatch_rejected_before_publication(tmp_path,monkeypatch,bad):
    manifest=prepared_fixture(tmp_path,monkeypatch)
    if bad=='sha':manifest['source_sha']='b'*40
    if bad=='run':manifest['run_id']='999'
    if bad=='attempt':manifest['attempt']='2'
    if bad=='age':manifest['created_at']='2000-01-01T00:00:00+00:00'
    if bad=='protocol':manifest['protocol']['B']['VOL_MIN']=.1
    if bad=='file':Path('prepared/files/tickers_048x.txt').write_text('CORRUPT')
    if bad=='cycle':Path('prepared/048.json').write_text('{}')
    if bad=='source':Path('data/tickers_048a.txt').write_text('DIFFERENT')
    if bad=='path':manifest['files']={'../outside': 'bad'}
    Path('prepared/manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError):mra.read('prepared')


def test_two_fundamental_workers_are_bounded_and_keep_original_results(monkeypatch):
    info,_=inputs(.6)
    barrier=threading.Barrier(2)
    original=native.check_fundamenteel
    def check(ticker,crit,*,capture):
        barrier.wait(timeout=3)
        return original(ticker,crit,info=info,capture=capture)
    monkeypatch.setattr(native,'check_fundamenteel',check)
    monkeypatch.setattr(native.time,'sleep',lambda _:None)
    results=list(native.fundamental_scan(['B','A','D','C'],native.get_criteria('048'),workers=2))
    assert [r[0] for r in results]==['B','A','D','C']
    expected=original('A',native.get_criteria('048'),info=info)
    assert all(r[1:4]==expected for r in results)


def test_rate_limit_stops_before_submitting_next_batch(monkeypatch):
    from common.yahoo import YahooRateLimited
    seen=[]
    def check(ticker,*a,**kw):
        seen.append(ticker)
        return False,{},'api_fout: HTTP Error 429'
    monkeypatch.setattr(native,'check_fundamenteel',check)
    with pytest.raises(YahooRateLimited):
        list(native.fundamental_scan(['A','B','C','D'],{},workers=2))
    assert set(seen)<= {'A','B'}


def test_precomputed_observations_commit_per_batch_and_detect_conflicting_retry():
    recorder=object.__new__(ab.Recorder);recorder.conn=MagicMock()
    recorder.key='test';recorder.expected=[str(i) for i in range(201)]
    observations=[dict(ticker=t,observed_at='2026-12-06T00:00:00+00:00') for t in recorder.expected]
    cur=recorder.conn.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value=[dict(ticker=r['ticker'],observation_hash=ab.fingerprint(r)) for r in observations]
    recorder.record_prepared(observations)
    assert recorder.conn.commit.call_count==3
    assert [len(call.args[1]) for call in cur.executemany.call_args_list]==[100,100,1]
    cur.fetchall.return_value[0]['observation_hash']='bad'
    with pytest.raises(ValueError,match='differs'):
        recorder.record_prepared(observations)


def test_workflow_downloads_only_in_preparation_and_sends_only_after_publish():
    root=Path(__file__).resolve().parents[1]
    workflow=yaml.load((root/'.github/workflows/run__filtertickersmungerV2.yml').read_text(),Loader=yaml.BaseLoader)
    prepare=workflow['jobs']['prepare-r2'];writer=workflow['jobs']['filter_tickers-r2'];deliver=workflow['jobs']['deliver-r2']
    assert prepare['concurrency']['group']=='refactor-yahoo-full'
    assert 'R2_SECRET' not in json.dumps(prepare) and 'TELEGRAM_TOKEN' not in json.dumps(prepare)
    assert writer['concurrency']['group']=='project-r2-writer'
    assert 'concurrency' not in deliver
    step=next(s for s in writer['steps'] if s.get('uses')=='./.github/actions/project-r2-module')
    assert step['with']['module']=='maintenance.mra_prepared' and step['with']['argv-json']=='["publish"]'
    assert 'TELEGRAM_TOKEN' not in json.dumps(writer)
    for job in (writer,deliver):
        download=next(s for s in job['steps'] if s.get('uses', '').split('@')[0] == 'actions/download-artifact')
        assert download['with']['name']=='${{ needs.prepare-r2.outputs.artifact_name }}'
        assert job['env']['MRA_PREPARE_ATTEMPT']=='${{ needs.prepare-r2.outputs.attempt }}'
    names=[s.get('name') for s in deliver['steps']]
    assert names.index('Publish filter files without holding the R2 writer')<names.index('Send native filter report after file publication')


def test_native_filter_files_and_decisions_equal_with_parallel_preparation(tmp_path,monkeypatch):
    info,hist=inputs(.6)
    original=native.check_fundamenteel
    monkeypatch.setattr(native,'check_fundamenteel',lambda t,c,*,capture:original(t,c,info=info,capture=capture))
    monkeypatch.setattr(native,'batch_download',lambda ts:{t:hist.copy() for t in ts})
    monkeypatch.setattr(native.time,'sleep',lambda _:None)
    monkeypatch.setenv('FILTER_AB_CAPTURE','1')
    snapshots=[]
    for workers in (1,2):
        root=tmp_path/str(workers);root.mkdir();(root/'data').mkdir()
        monkeypatch.chdir(root)
        Path('data/tickers_048a.txt').write_text('B, A')
        spool=mra.Spool()
        result=native.scan_lijst('048',recorder_factory=spool.open,fundamental_workers=workers)
        snapshots.append((result,{p.name:p.read_text() for p in Path('data').glob('*')}))
    assert snapshots[0]==snapshots[1]


def test_delayed_publication_keeps_original_observation_date_in_shadow_state():
    info,hist=inputs(.6)
    observation=ab.paired_observation('A',info,hist,now=datetime(2026,11,28,tzinfo=timezone.utc))
    result=ab.compare_states({}, {},[observation],actual_a=['A'])
    assert result['B_state']['A']['opname']=='2026-11-28'


def test_conflicting_immutable_retry_stops_publication(tmp_path,monkeypatch):
    prepared_fixture(tmp_path,monkeypatch)
    monkeypatch.setattr('common.project_db.current_runtime',lambda:object())
    def conflicting(*a,**kw):
        raise ab.PreparedObservationConflict('Stored observation differs from prepared artifact')
    monkeypatch.setattr(ab.Recorder,'open',conflicting)
    with pytest.raises(ab.PreparedObservationConflict):mra.publish('prepared')
    assert not Path('data/tickers_048x.txt').exists()


def test_suffix_aliases_are_scanned_once_and_preserve_single_symbol_result(tmp_path,monkeypatch):
    from types import SimpleNamespace
    info,hist=inputs(.6)
    original=native.check_fundamenteel
    captured=[]
    def fundamental(ticker,crit,*,capture=None,**kwargs):
        if capture is not None:
            captured.append(ticker)
        return original(ticker,crit,info=kwargs.get('info',info),capture=capture)
    monkeypatch.setattr(native,'check_fundamenteel',fundamental)
    monkeypatch.setattr(native,'batch_download',lambda ts:{t:hist.copy() for t in ts})
    monkeypatch.setattr(native,'provider',lambda:SimpleNamespace(Ticker=lambda t:SimpleNamespace(fast_info=SimpleNamespace(last_price=1))))
    monkeypatch.setattr(native.time,'sleep',lambda _:None)
    monkeypatch.setenv('FILTER_AB_CAPTURE','1')
    outcomes=[]
    for index,symbols in enumerate(['MKC','MKC, MKC.V']):
        root=tmp_path/str(index);root.mkdir();(root/'data').mkdir();monkeypatch.chdir(root)
        Path('data/tickers_057a.txt').write_text(symbols)
        spool=mra.Spool()
        captured.clear()
        native.scan_lijst('057',recorder_factory=spool.open,fundamental_workers=2)
        cycle=spool.cycles['057'].value
        mra.validate_observation_identities(cycle)
        assert captured==['MKC']
        assert [o['ticker'] for o in cycle['observations']]==['MKC']
        outcomes.append((Path('data/tickers_057m.txt').read_text(),Path('data/tickers_057x.txt').read_text(),cycle['actual_a']))
    assert outcomes[0]==outcomes[1]


def test_duplicate_observation_blocks_preparation_before_artifact_creation(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path);Path('data').mkdir();Path('data/tickers_048a.txt').write_text('A')
    def scan(**kwargs):
        recorder=kwargs['recorder_factory']('048',['A'],{},mode='weekly')
        recorder.value['observations']=[{'ticker':'A'},{'ticker':'A'}]
        recorder.finish_safe(['A'],[])
        return 'report'
    monkeypatch.setattr(native,'scan_alle',scan)
    with pytest.raises(ValueError,match='identities differ'):mra.prepare('prepared')
    assert not Path('prepared').exists()
