"""Exercise the two real batched readers; no news, company or live scan calls."""
from datetime import datetime
from dataclasses import asdict
import json
from pathlib import Path
from unittest.mock import Mock
import pandas as pd
import pytest
import yaml
from common.shared_quotes import empty_frame,verification_scope
from maintenance.shared_quote_pilot import calculate
from test_provider_quotes import history,publish,NOW
from test_shared_quotes import Objects


@pytest.mark.parametrize('consumer',['bot_01cointegr','bot_01marktsent'])
def test_batched_readers_reuse_shared_tickers_and_only_fetch_outside_subset(tmp_path,monkeypatch,consumer):
    from common import io,shared_quotes,provider_subset
    from strats import bot_01cointegr as pairs,bot_01marktsent as sentiment
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    monkeypatch.setattr(shared_quotes,'datetime',Clock)
    monkeypatch.setattr(provider_subset,'datetime',Clock)
    monkeypatch.setattr(provider_subset,'live_symbols',lambda:{'AAPL':'NASDAQ','RL':'NYSE'})
    frame=pd.concat([history(t) for t in ('AAPL','RL')],ignore_index=True)
    objects=Objects();store,key,_=publish(objects,frame,{'AAPL':'yahoo','RL':'twelve_data_free'})
    store.fetch(key,tmp_path,now=NOW)
    monkeypatch.delenv('SHARED_QUOTES_PATH',raising=False)
    monkeypatch.setenv('SHARED_QUOTES_SUBSET_PATH',str(tmp_path))
    monkeypatch.setenv('SHARED_QUOTES_CONSUMER',consumer)
    outside=history('AAPL').assign(Ticker='OTHER')
    yahoo=Mock(return_value=outside)
    monkeypatch.setattr(io,'_download_yahoo_history',yahoo)
    if consumer=='bot_01cointegr':
        monkeypatch.setattr(pairs,'DOWNLOAD_BATCH_SIZE',1)
        monkeypatch.setattr(pairs.time,'sleep',lambda _:None)
        result=pairs.download_history(['RL','OTHER','AAPL','AAPL'])
    else:
        result=pd.concat([sentiment.download_history(['AAPL'],period='2y',request_timeout=15),
            sentiment.download_history(['RL','OTHER'],period='2y',request_timeout=15)],ignore_index=True)
    assert yahoo.call_count==1 and yahoo.call_args.args[0]==['OTHER']
    for ticker in ('AAPL','RL'):
        pd.testing.assert_frame_equal(result[result.Ticker==ticker].reset_index(drop=True),
            frame[frame.Ticker==ticker].reset_index(drop=True),check_exact=True)
    yahoo.reset_mock()
    # Explicit historical/date ranges still use the existing history route.
    reader=pairs.download_history if consumer=='bot_01cointegr' else sentiment.download_history
    reader(['AAPL'],start='2021-01-01',end='2026-01-01')
    assert yahoo.call_count==1 and yahoo.call_args.args[2]=='2021-01-01' and yahoo.call_args.args[3]=='2026-01-01'


def test_pairs_proof_runs_real_pair_selection_and_preserves_statistical_results(monkeypatch):
    from strats import bot_01cointegr as pairs
    from test_01cointegr import prices,longframe
    from maintenance.source_bot import encode
    frame=longframe(prices())
    monkeypatch.setattr(pairs,'today_str',lambda:'2026-11-13')
    prepared,issues=pairs.prepare_prices(frame,['A','B'])
    expected=pairs.selecteer_gecointegreerde_paren(['A','B'],prepared)
    assert expected and 0<expected[0].half_life<=pairs.MAX_HALF_LIFE
    proof=json.loads(calculate(frame,'bot_01cointegr'))
    assert proof==encode(dict(issues=issues,signals=[asdict(x) for x in expected]))
    assert proof['signals'][0]['signal_date']=='2026-11-12'


def test_sentiment_proof_checks_real_technical_scores_without_news_or_company_requests(monkeypatch):
    from strats import bot_01marktsent as sentiment
    monkeypatch.setattr(sentiment,'today_str',lambda:NOW.date().isoformat())
    forbidden=Mock(side_effect=AssertionError('No news/company requests in quote proof'))
    for name in ('add_sentiment','fetch_news_sentiment','resolve_company_name'):
        monkeypatch.setattr(sentiment,name,forbidden)
    # Rising prices and nonzero daily range make all technical values computable.
    frame=history('AAPL');ramp=pd.Series(range(len(frame)),dtype=float).to_numpy()*.01
    for col in ('Open','High','Low','Close'):frame[col]+=ramp
    result=json.loads(calculate(frame,'bot_01marktsent'))
    expected=asdict(sentiment.analyse_ticker('AAPL',sentiment.prepare_history(frame)))
    assert result=={'scope':'technical_only','issues':{},'signals':{'AAPL':expected}}
    assert result['signals']['AAPL']['sentiment_score'] is None
    assert result['signals']['AAPL']['signal_date']=='2026-12-24'
    forbidden.assert_not_called()


def test_empty_subset_and_explicit_verification_scopes_are_safe():
    assert json.loads(calculate(empty_frame(),'bot_01cointegr'))=={'issues':{},'signals':[]}
    assert json.loads(calculate(empty_frame(),'bot_01marktsent'))=={'scope':'technical_only','issues':{},'signals':{}}
    assert verification_scope('bot_01cointegr')=='calculator'
    assert verification_scope('bot_01marktsent')=='technical_only'
    assert verification_scope('bot_00cs')=='quote_input_only'
    with pytest.raises(ValueError):verification_scope('unknown')


def test_workflows_prepare_before_writer_and_retain_news_budget_and_backend_boundaries():
    for filename,job,consumer in [('run_01cointr.yml','run-bot-r2','bot_01cointegr'),
                                ('run_01marktsent.yml','bot-01marktsent-r2','bot_01marktsent')]:
        jobs=yaml.safe_load((Path('.github/workflows')/filename).read_text())['jobs']
        assert jobs[job]['needs']==['backend','prepare-quotes']
        assert jobs['prepare-quotes']['concurrency']['group']=='refactor-yahoo-daily'
        assert jobs[job]['concurrency']['group']=='project-r2-writer'
        assert jobs[job]['env']['SHARED_QUOTES_CONSUMER']==consumer
        assert 'prepare-quotes' in jobs['pipeline-followup']['needs']
        assert 'secrets.SUPABASE_DB_URL' not in json.dumps(jobs[job])
        fetch=[s for s in jobs[job]['steps'] if 'provider_live fetch' in s.get('run','')]
        assert len(fetch)==1
        assert fetch[0]['env']['SHARED_MANIFEST_KEY']=='${{ needs.prepare-quotes.outputs.manifest_key }}'
        assert 'NEWSAPI_KEY' not in json.dumps(jobs['prepare-quotes'])
        if consumer=='bot_01marktsent':
            execute=next(s for s in jobs[job]['steps'] if s.get('uses')=='./.github/actions/project-r2-module')
            assert execute['env']['NEWSAPI_KEY']=='${{ secrets.NEWSAPI_KEY }}'
    # Neither the provider budget nor the reviewed universe expands.
    config=json.loads(Path('config/provider_universe.json').read_text())
    assert config['daily_credits']==128 and config['max_symbols']==128


@pytest.mark.parametrize('backend,mode,prepared,cancelled,expected',[
    ('r2','live','success',False,True),('r2','','success',False,True),
    ('r2','live','failure',False,False),('r2','live','skipped',False,False),
    ('r2','backtest','skipped',False,True),('r2','backtest','success',False,False),
    ('r2','backtest','failure',False,False),('supabase','live','success',False,False),
    ('supabase','backtest','skipped',False,False),('r2','live','success',True,False),
    ('r2','backtest','skipped',True,False)])
def test_pairs_live_requires_package_but_backtest_skips_it(backend,mode,prepared,cancelled,expected):
    jobs=yaml.safe_load(Path('.github/workflows/run_01cointr.yml').read_text())['jobs']
    # Evaluate this restricted, repository-owned GitHub condition over its input table.
    expression=jobs['run-bot-r2']['if'].removeprefix('${{').removesuffix('}}').strip()
    replacements={'needs.backend.outputs.backend':repr(backend),'inputs.mode':repr(mode),
                  'needs.prepare-quotes.result':repr(prepared),'!cancelled()':repr(not cancelled),
                  '&&':' and ','||':' or '}
    for key,value in replacements.items():expression=expression.replace(key,value)
    assert eval(expression,{'__builtins__':{}},{}) is expected
    assert jobs['prepare-quotes']['if']=="needs.backend.outputs.backend == 'r2' && inputs.mode != 'backtest'"
    fetch=next(s for s in jobs['run-bot-r2']['steps'] if 'provider_live fetch' in s.get('run',''))
    assert fetch['if']=="needs.prepare-quotes.result == 'success'"
    assert jobs['run-bot-r2']['env']['SHARED_QUOTES_SUBSET_PATH']=="${{ needs.prepare-quotes.result == 'success' && 'shared-provider-quotes' || '' }}"
