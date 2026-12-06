from datetime import datetime,timezone
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest
from common.yahoo import YahooRateLimited
from maintenance.mra_resume import Resume,retry_prepare
from scripts import bot_041mV2 as native


def cache(tmp_path,monkeypatch,backend=None,identity=None):
    monkeypatch.chdir(tmp_path)
    Path('data').mkdir(exist_ok=True)
    source=Path('data/tickers_048a.txt')
    if not source.exists():source.write_text('A, B')
    return Resume('progress',identity=identity or {'run':'1'},files={'tickers_048a.txt','tickers_048m.txt'},backend=backend or MagicMock())


def test_completed_requests_are_reused_without_provider_and_preserve_layout(tmp_path,monkeypatch):
    backend=MagicMock()
    columns=pd.MultiIndex.from_tuples([('Close','A'),('Volume','A')],names=['Price','Ticker'])
    frame=pd.DataFrame([[1.2345678901234567,100.],[2.,None]],columns=columns,index=pd.date_range('2026-12-01',periods=2))
    backend.download.return_value=frame
    backend.Ticker.return_value.info={'returnOnEquity':.12345678901234567}
    c=cache(tmp_path,monkeypatch,backend)
    assert c.Ticker('A').info==backend.Ticker.return_value.info
    pd.testing.assert_frame_equal(c.download(['A'],period='1y'),frame,check_freq=False)
    backend.reset_mock()
    resumed=cache(tmp_path,monkeypatch,backend)
    assert resumed.Ticker('A').info['returnOnEquity']==.12345678901234567
    pd.testing.assert_frame_equal(resumed.download(['A'],period='1y'),frame,check_freq=False)
    backend.download.assert_not_called();backend.Ticker.assert_not_called()


def test_logged_429_is_never_cached_as_success(tmp_path,monkeypatch):
    import logging
    backend=MagicMock()
    def rate(*a,**kw):
        logging.getLogger('yfinance').error('HTTP Error 429: Too Many Requests')
        return pd.DataFrame()
    backend.download.side_effect=rate
    c=cache(tmp_path,monkeypatch,backend)
    with pytest.raises(YahooRateLimited):c.download(['A'],period='1y')
    assert not list(Path('progress/inputs').glob('*.json'))


def test_repeated_stop_restores_original_master_and_reuses_last_completed_ticker(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path);Path('data').mkdir();Path('data/master').write_text('0')
    monkeypatch.setenv('GITHUB_SHA','a'*40);monkeypatch.setenv('GITHUB_RUN_ID','123')
    backend=MagicMock();backend.Ticker.return_value.info={'returnOnEquity':.1}
    calls=[];pauses=[]
    def prepare(root,progress,workers):
        calls.append(workers)
        assert Path('data/master').read_text()=='0'
        progress.Ticker('DONE').info
        Path('data/master').write_text('1')
        if len(calls)<3:raise YahooRateLimited('429')
        return 'ready'
    result=retry_prepare('prepared',prepare=prepare,files={'master'},protocol={},backend=backend,
                         provider_session=native.provider_session,pauses=(60,180),sleep=pauses.append)
    assert result=='ready' and pauses==[60,180] and calls==[2,1,1]
    backend.Ticker.assert_called_once_with('DONE')
    assert Path('data/master').read_text()=='1' and native.provider() is native.yf


def test_retry_limit_stops_without_a_release_and_can_resume_after_process_restart(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path);Path('data').mkdir();Path('data/master').write_text('old')
    monkeypatch.setenv('GITHUB_SHA','a'*40);monkeypatch.setenv('GITHUB_RUN_ID','123')
    calls=[]
    def stopped(root,progress,workers):
        calls.append(1)
        progress.cached('ticker','DONE',lambda:{'observed_at':'2026-12-06T01:00:00+00:00'})
        raise YahooRateLimited('429')
    options=dict(files={'master'},protocol={},backend=MagicMock(),provider_session=native.provider_session,pauses=(0,),sleep=lambda _:None)
    with pytest.raises(YahooRateLimited):retry_prepare('prepared',prepare=stopped,**options)
    assert len(calls)==2 and not Path('prepared').exists()
    def resumed(root,progress,workers):
        return progress.cached('ticker','DONE',lambda:pytest.fail('Repeated provider request'))
    assert retry_prepare('prepared',prepare=resumed,**options)['observed_at']=='2026-12-06T01:00:00+00:00'


@pytest.mark.parametrize('bad',['identity','age','checksum'])
def test_expired_wrong_run_or_corrupt_resume_is_rejected(tmp_path,monkeypatch,bad):
    c=cache(tmp_path,monkeypatch)
    if bad=='identity':
        with pytest.raises(ValueError):cache(tmp_path,monkeypatch,identity={'run':'other'})
    elif bad=='age':
        state=c.read(Path('progress/resume.json'));state['started_at']='2000-01-01T00:00:00+00:00'
        c.write(Path('progress/resume.json'),state)
        with pytest.raises(ValueError,match='expired'):cache(tmp_path,monkeypatch)
    else:
        value=json.loads(Path('progress/resume.json').read_text());value['value']['files']['tickers_048a.txt']='BAD'
        Path('progress/resume.json').write_text(json.dumps(value))
        with pytest.raises(ValueError,match='checksum'):cache(tmp_path,monkeypatch)


def test_rate_limit_in_suffix_lookup_is_not_a_bad_symbol(tmp_path,monkeypatch):
    backend=MagicMock();backend.Ticker.return_value.fast_info=SimpleNamespace(last_price=None)
    def rate(*a,**kw):raise YahooRateLimited('429')
    c=cache(tmp_path,monkeypatch,backend);monkeypatch.setattr(c,'cached',rate)
    with native.provider_session(c),pytest.raises(YahooRateLimited):native.corrigeer_suffix('A',['.DE'])


def test_observation_resume_preserves_first_observed_time(tmp_path,monkeypatch):
    from maintenance.mra_prepared import Spool
    from research import filter_ab as ab
    c=cache(tmp_path,monkeypatch)
    observed=dict(ticker='A',observed_at='2026-12-06T01:00:00+00:00')
    monkeypatch.setattr(ab,'paired_observation',lambda *a,**kw:observed)
    first=Spool(c).open('048',['A'],{})
    first.observe_safe('A',{},None)
    monkeypatch.setattr(ab,'paired_observation',lambda *a,**kw:pytest.fail('Recomputed observation'))
    second=Spool(c).open('048',['A'],{})
    second.observe_safe('A',{},None)
    assert second.value['observations']==first.value['observations']==[observed]


def test_progress_survives_failed_actions_attempt_and_no_failed_scan_can_publish():
    import yaml
    root=Path(__file__).resolve().parents[1]
    jobs=yaml.load((root/'.github/workflows/run__filtertickersmungerV2.yml').read_text(),Loader=yaml.BaseLoader)['jobs']
    steps=jobs['prepare-r2']['steps']
    restore=next(s for s in steps if s.get('name')=='Restore progress from earlier attempts of this run')
    assert restore['if']=='github.run_attempt != 1' and restore['with']['merge-multiple']=='true'
    save=next(s for s in steps if s.get('name')=='Preserve completed provider inputs even after a stop')
    assert save['if']=='always()' and save['with']['path']=='mra-resume/'
    assert save['with']['name']=='mra-progress-${{ github.run_id }}-${{ github.run_attempt }}'
    legacy=next(s for s in jobs['filter_tickers']['steps'] if s.get('name')=='Opslaan resultaten')
    assert legacy['if']=='success()'
    assert jobs['deliver-r2']['needs']==['prepare-r2','filter_tickers-r2']


def test_corrupt_saved_history_cannot_be_mistaken_for_missing_ticker_data(tmp_path,monkeypatch):
    from common.yahoo import YahooInputCacheInvalid
    c=cache(tmp_path,monkeypatch)
    def corrupt(*a,**kw):raise YahooInputCacheInvalid('MRA resume checksum differs')
    monkeypatch.setattr(c,'cached',corrupt)
    with native.provider_session(c),pytest.raises(YahooInputCacheInvalid):native.batch_download(['A'])
    from maintenance.mra_prepared import Spool
    recorder=Spool(c).open('048',['A'],{})
    with pytest.raises(YahooInputCacheInvalid):recorder.observe_safe('A',{},None)
