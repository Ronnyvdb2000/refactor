import ast
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
from common.io import load_active_tickers_from_file, load_tickers_from_file
from common.active_tickers import historical_ticker_lists


@pytest.fixture
def scan_clock(monkeypatch):
    import common.active_tickers as active
    monkeypatch.setattr(active,'datetime',SimpleNamespace(
        now=lambda tz:datetime(2026,12,11,tzinfo=timezone.utc)))


def test_active_reader_preserves_file_and_historical_knowledge_boundary(tmp_path):
    path=tmp_path/'tickers.txt';content='DV;SAFE\nDV\n# original list\n'
    path.write_text(content)
    assert load_tickers_from_file(path)==['DV','SAFE']
    assert load_active_tickers_from_file(path,on_date='2026-08-06')==['DV','SAFE']
    assert load_active_tickers_from_file(path,on_date='2026-08-07')==['SAFE']
    assert path.read_text()==content


def test_backtest_context_reaches_helpers_and_resets_after_failure(tmp_path,scan_clock):
    path=tmp_path/'tickers.txt';path.write_text('DV,SAFE')
    def nested():return load_active_tickers_from_file(path)
    @historical_ticker_lists
    def backtest():
        assert nested()==['DV','SAFE']
        raise RuntimeError('historical stop')
    with pytest.raises(RuntimeError,match='historical stop'):backtest()
    assert nested()==['SAFE']


def test_every_strategy_list_reader_is_active_and_backtests_retain_raw_universe():
    for path in Path('strats').glob('*.py'):
        tree=ast.parse(path.read_text())
        imports=[alias for node in tree.body if isinstance(node,ast.ImportFrom)
                 and node.module in ('common','common.io') for alias in node.names]
        assert not any(alias.name=='load_tickers_from_file' for alias in imports),path
        if any(alias.name=='load_active_tickers_from_file' for alias in imports):
            for node in tree.body:
                if isinstance(node,ast.FunctionDef) and node.name=='run_backtest':
                    assert any(isinstance(d,ast.Name) and d.id=='historical_ticker_lists'
                               for d in node.decorator_list),path


def test_real_superbot_entry_excludes_before_provider_call(tmp_path,monkeypatch,scan_clock):
    from strats import bot_00supervar as bot
    path=tmp_path/'tickers_048x.txt';path.write_text('DV,SAFE')
    monkeypatch.setattr(bot,'REEKS_START',48);monkeypatch.setattr(bot,'REEKS_EINDE',48)
    monkeypatch.setattr(bot,'pad_export',lambda code:str(path))
    provider=MagicMock(side_effect=RuntimeError('stop before provider'))
    monkeypatch.setattr(bot,'download_history',provider)
    with pytest.raises(RuntimeError,match='stop before provider'):bot.run_live_engine()
    provider.assert_called_once_with(['SAFE'],period='2y')


def test_weekly_reader_uses_report_date_not_todays_knowledge(tmp_path,monkeypatch):
    from weekly import shared
    (tmp_path/'data').mkdir();path=tmp_path/'data/tickers_048a.txt';path.write_text('DV,SAFE')
    monkeypatch.setattr(shared,'ROOT',tmp_path)
    assert shared.laad_lijsten('a','2026-08-06')['tickers_048a.txt']==['DV','SAFE']
    assert shared.laad_lijsten('a','2026-08-07')['tickers_048a.txt']==['SAFE']


def test_generated_active_export_excludes_but_master_and_source_remain(tmp_path,monkeypatch,scan_clock):
    from scripts import bot_041mV2 as native
    monkeypatch.chdir(tmp_path);(tmp_path/'data').mkdir()
    source=Path(native.pad_bron('048'));source.write_text('DV,SAFE')
    master={ticker:dict(status='actief') for ticker in ('DV','SAFE')}
    assert native.sla_export_op('048',master)==['SAFE']
    assert source.read_text()=='DV,SAFE' and 'DV' in master
    assert load_tickers_from_file(native.pad_export('048'))==['SAFE']


def test_prospective_research_records_exclusion_without_provider_work(tmp_path,monkeypatch,scan_clock):
    from research import filter_ab as study
    path=tmp_path/'tickers.txt';path.write_text('DV')
    monkeypatch.setattr(study,'VENUES',('048',))
    monkeypatch.setattr(study.native,'pad_bron',lambda venue:str(path))
    monkeypatch.setattr(study.native,'laad_master',lambda venue:{})
    recorder=MagicMock();recorder.finish_safe.return_value=('complete',{})
    monkeypatch.setattr(study.Recorder,'open',lambda *a,**kw:recorder)
    history=MagicMock(return_value={});fundamentals=MagicMock()
    monkeypatch.setattr(study.native,'batch_download',history)
    monkeypatch.setattr(study.native,'check_fundamenteel',fundamentals)
    assert study.collect_sample() is True
    history.assert_called_once_with([]);fundamentals.assert_not_called()
    recorder.observe_safe.assert_called_once_with('DV',{},None,applied=False,blocked=True)
