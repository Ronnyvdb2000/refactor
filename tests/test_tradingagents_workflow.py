"""Exercise workflow shell inputs and the bridge without credentials or LLM calls."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import types
import yaml
import pytest

ROOT=Path(__file__).resolve().parents[1]
CONFIG=yaml.safe_load((ROOT/'.github/workflows/tradingagentsbridge.yml').read_text())
JOB=CONFIG['jobs']['run-bridge']
STEPS={s.get('name'):s for s in JOB['steps']}


def environment(**overrides):
    return {**os.environ,'SOURCE':'par','HORIZON':'10d','TOP_N':'5','CHANNEL':'telegram',
            'DATE_ARG':'','GROQ_MODEL':'openai/gpt-oss-20b',**overrides}


@pytest.fixture
def bridge(monkeypatch):
    modules={name:types.ModuleType(name) for name in ['tradingagents','tradingagents.graph',
             'tradingagents.graph.trading_graph','tradingagents.default_config']}
    modules['tradingagents.graph.trading_graph'].TradingAgentsGraph=object
    modules['tradingagents.default_config'].DEFAULT_CONFIG={'data_vendors':{'news_data':'yfinance'}}
    for name,module in modules.items():monkeypatch.setitem(sys.modules,name,module)
    spec=importlib.util.spec_from_file_location('_tested_trading_bridge',ROOT/'tradingagents_bridge.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_push_schedule_and_manual_defaults_select_par_generation():
    # The producer and consumer use the SAME normalized source for every event.
    assert JOB['env']['SOURCE']=="${{ inputs.source || 'par' }}"
    assert STEPS['Run a_par_model (indien source=par)']['if']=="env.SOURCE == 'par'"
    assert STEPS['Haal VCP-signalen uit de laatste geslaagde bronrun']['if']=="env.SOURCE == 'vcp'"
    assert STEPS['Run TradingAgents bridge']['env']['TELEGRAM_TOKEN']=='${{ secrets.TELEGRAM_TOKEN }}'


@pytest.mark.parametrize('top_n',['0','11','bad','5; touch injected'])
def test_invalid_top_n_fails_before_running_any_model(tmp_path,top_n):
    result=subprocess.run(['bash','-e','-o','pipefail','-c',STEPS['Valideer invoer']['run']],
        env=environment(TOP_N=top_n),cwd=tmp_path,capture_output=True,text=True)
    assert result.returncode!=0
    assert not (tmp_path/'injected').exists()


def test_valid_inputs_and_safe_date_arguments_reach_both_commands(tmp_path):
    result=subprocess.run(['bash','-e','-c',STEPS['Valideer invoer']['run']],
        env=environment(DATE_ARG='2026-11-06'),cwd=tmp_path,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    bindir=tmp_path/'bin';bindir.mkdir()
    fake=bindir/'python'
    fake.write_text('#!'+sys.executable+'\nimport json,sys\nfrom pathlib import Path\nargs=sys.argv[1:]\nif args[0]=="-u": args=args[1:]\nif args[0]=="-m": args=args[1:]\nif args[0]=="maintenance.run_ready": args=args[1:]\nPath(args[0]+".args").write_text(json.dumps(args[1:]))\n')
    fake.chmod(0o755)
    env=environment(PATH=str(bindir)+os.pathsep+os.environ['PATH'],DATE_ARG='2026-11-06')
    for name in ['Run a_par_model (indien source=par)','Run TradingAgents bridge']:
        result=subprocess.run(['bash','-e','-o','pipefail','-c',STEPS[name]['run']],
            cwd=tmp_path,env=env,capture_output=True,text=True)
        assert result.returncode==0,result.stderr
    producer=json.loads((tmp_path/'meta_models.a_par_model.args').read_text())
    consumer=json.loads((tmp_path/'tradingagents_bridge.py.args').read_text())
    assert producer[producer.index('--datum')+1]=='2026-11-06'
    assert consumer[consumer.index('--date')+1]=='2026-11-06'
    assert consumer[consumer.index('--source')+1]=='par'


def test_missing_par_picks_is_an_explicit_workflow_failure(tmp_path):
    result=subprocess.run(['bash','-e','-c',STEPS['Controleer par-picks']['run']],
        cwd=tmp_path,env=environment(),capture_output=True,text=True)
    assert result.returncode!=0 and '::error::' in result.stdout


def test_bridge_and_workflow_use_same_supported_model_and_context_limits(bridge,monkeypatch):
    monkeypatch.delenv('GROQ_MODEL',raising=False)
    monkeypatch.delenv('GROQ_MAX_TOKENS',raising=False)
    config=bridge.build_config()
    assert config['deep_think_llm']==config['quick_think_llm']=='openai/gpt-oss-20b'
    assert config['deep_think_llm'] in JOB['env']['GROQ_MODEL']
    assert config['max_tool_rounds']==1 and config['max_tokens']==1024
    assert config['news_article_limit']==3 and 'online_tools' not in config
    config['data_vendors']['news_data']='modified'
    assert bridge.DEFAULT_CONFIG['data_vendors']['news_data']=='yfinance'


def test_vcp_respects_top_n_and_preserves_telegram(bridge,monkeypatch):
    monkeypatch.setattr(sys,'argv',['bridge','--source','vcp','--top-n','2','--sleep','0'])
    monkeypatch.setattr(bridge,'lees_vcp_signals',lambda *_:['A','B','C'])
    calls,sent=[],[]
    monkeypatch.setattr(bridge,'analyze_ticker',lambda t,*a,**kw:calls.append(t) or 'HOLD')
    monkeypatch.setattr(bridge,'send_telegram',sent.append)
    bridge.main()
    assert calls==['A','B']
    assert sent and '2 geanalyseerd' in sent[0]


def test_daily_limit_stops_remaining_tickers_without_hiding_failure(bridge,monkeypatch):
    monkeypatch.setattr(sys,'argv',['bridge','--source','par','--sleep','0'])
    monkeypatch.setattr(bridge,'lees_par_picks',lambda *_:['A','B'])
    calls,sent=[],[]
    def limit(t,*a,**kw):
        calls.append(t)
        raise bridge.DailyLimitReached('TPD')
    monkeypatch.setattr(bridge,'analyze_ticker',limit)
    monkeypatch.setattr(bridge,'send_telegram',sent.append)
    with pytest.raises(SystemExit) as exc:bridge.main()
    assert exc.value.code==1 and calls==['A']
    assert 'daglimiet' in sent[0].lower()


def test_every_workflow_shell_block_parses():
    for step in JOB['steps']:
        if 'run' in step:
            result=subprocess.run(['bash','-n'],input=step['run'],text=True,capture_output=True)
            assert result.returncode==0,(step.get('name'),result.stderr)


def test_par_command_failure_is_not_hidden_by_tee(tmp_path):
    bindir=tmp_path/'bin';bindir.mkdir()
    fake=bindir/'python';fake.write_text('#!/bin/bash\nexit 7\n');fake.chmod(0o755)
    result=subprocess.run(['bash','-e','-c',STEPS['Run a_par_model (indien source=par)']['run']],
        cwd=tmp_path,env=environment(PATH=str(bindir)+os.pathsep+os.environ['PATH']),capture_output=True,text=True)
    assert result.returncode==7


def test_tradingagents_consumes_json_picks(tmp_path, monkeypatch, bridge):
    monkeypatch.chdir(tmp_path)
    Path('results').mkdir()
    Path('results/a_par_model_10d_picks.json').write_text('[{"ticker":"A"},{"ticker":"B"}]')
    assert bridge.lees_par_picks('10d', 1) == ['A']


def test_r2_writer_is_released_before_llm_and_notifications():
    producer = CONFIG['jobs']['prepare-bridge-r2']
    consumer = CONFIG['jobs']['run-bridge-r2']
    assert producer['concurrency']['group'] == 'project-r2-writer'
    assert 'concurrency' not in consumer
    assert consumer['needs'] == ['backend', 'prepare-bridge-r2']
    assert any(step.get('uses') == './.github/actions/project-r2-module' for step in producer['steps'])
    assert not any(step.get('uses') == './.github/actions/project-r2-module' for step in consumer['steps'])
    assert not any(step.get('name') == 'Run TradingAgents bridge' for step in producer['steps'])
    transfer = next(step for step in producer['steps'] if step.get('uses') == 'actions/upload-artifact@v4')
    assert transfer['with']['if-no-files-found'] == 'error'
    assert producer['outputs']['artifact_name'] == '${{ steps.input_identity.outputs.artifact_name }}'
    identity = next(step for step in producer['steps'] if step.get('id') == 'input_identity')['run']
    assert '${{ github.run_id }}-${{ github.run_attempt }}' in identity
    download = next(step for step in consumer['steps'] if step.get('uses') == 'actions/download-artifact@v4')
    assert download['with']['name'] == '${{ needs.prepare-bridge-r2.outputs.artifact_name }}'
    assert consumer['steps'].index(download) < next(i for i, step in enumerate(consumer['steps'])
                                                  if step.get('name') == 'Run TradingAgents bridge')
    assert 'R2_ACCESS_KEY_ID' not in consumer['env']
    assert not any('R2_ACCESS_KEY_ID' in step.get('env', {}) for step in consumer['steps'])


def test_r2_producer_and_file_consumer_share_validated_selection_parameters(tmp_path):
    producer = CONFIG['jobs']['prepare-bridge-r2']
    consumer = CONFIG['jobs']['run-bridge-r2']
    for key in ('SOURCE', 'HORIZON', 'TOP_N', 'DATE_ARG', 'CHANNEL'):
        assert producer['env'][key] == consumer['env'][key]
    for job in (producer, consumer):
        validation = next(step for step in job['steps'] if step.get('name') == 'Valideer invoer')
        result = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', validation['run']],
                                env=environment(TOP_N='5; touch injected'), cwd=tmp_path,
                                capture_output=True, text=True)
        assert result.returncode != 0 and not (tmp_path / 'injected').exists()
        for step in job['steps']:
            if 'run' in step:
                parsed = subprocess.run(['bash', '-n'], input=step['run'], text=True, capture_output=True)
                assert parsed.returncode == 0, (step.get('name'), parsed.stderr)


def test_workflow_only_deployment_does_not_start_another_paid_analysis():
    events = CONFIG.get('on', CONFIG.get(True))
    assert '.github/workflows/tradingagentsbridge.yml' not in events['push']['paths']
    assert 'tradingagents_bridge.py' in events['push']['paths']
    assert 'workflow_dispatch' in events and 'schedule' in events


def test_tpm_retry_reuses_one_checkpointed_graph_after_full_cooldown(bridge, monkeypatch):
    from unittest.mock import MagicMock
    monkeypatch.setenv('GITHUB_RUN_ID', '123')
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT', '2')
    graph = MagicMock()
    graph.propagate.side_effect = [RuntimeError(
        '429 tokens per minute (TPM): Limit 8000, Used 7200, Requested 2175. Please try again in 4.8s.'),
        ({}, 'HOLD')]
    factory = MagicMock(return_value=graph)
    sleep = MagicMock()
    monkeypatch.setattr(bridge, 'TradingAgentsGraph', factory)
    monkeypatch.setattr(bridge.time, 'sleep', sleep)
    assert bridge.analyze_ticker('A', '2026-12-11', max_retries=2) == 'HOLD'
    factory.assert_called_once()
    config = factory.call_args.kwargs['config']
    assert config['checkpoint_enabled'] is True and config['llm_max_retries'] == 0
    assert config['data_cache_dir'] == os.path.join('results', 'tradingagents_resume', '123-2')
    assert graph.propagate.call_count == 2
    sleep.assert_called_once_with(63)


@pytest.mark.parametrize('message,exception', [
    ('429 tokens per day (TPD): no budget', 'DailyLimitReached'),
    ('413 Request too large', 'PromptTooLarge'),
    ('429 tokens per minute (TPM): Limit 8,000, Used 0, Requested 8,001', 'PromptTooLarge'),
    ('database or transport failure', 'RuntimeError'),
])
def test_nonrecoverable_bridge_errors_do_not_retry_or_wait(bridge, monkeypatch, message, exception):
    from unittest.mock import MagicMock
    graph = MagicMock()
    graph.propagate.side_effect = RuntimeError(message)
    monkeypatch.setattr(bridge, 'TradingAgentsGraph', MagicMock(return_value=graph))
    sleep = MagicMock()
    monkeypatch.setattr(bridge.time, 'sleep', sleep)
    kind = RuntimeError if exception == 'RuntimeError' else getattr(bridge, exception)
    with pytest.raises(kind):
        bridge.analyze_ticker('A', '2026-12-11')
    graph.propagate.assert_called_once()
    sleep.assert_not_called()


def test_exhausted_minute_budget_is_a_failure_not_an_invented_decision(bridge, monkeypatch):
    from unittest.mock import MagicMock
    graph = MagicMock()
    graph.propagate.side_effect = RuntimeError('429 tokens per minute (TPM)')
    monkeypatch.setattr(bridge, 'TradingAgentsGraph', MagicMock(return_value=graph))
    sleep = MagicMock()
    monkeypatch.setattr(bridge.time, 'sleep', sleep)
    with pytest.raises(RuntimeError, match='429'):
        bridge.analyze_ticker('A', '2026-12-11', max_retries=2)
    assert graph.propagate.call_count == 2
    sleep.assert_called_once_with(63)


def test_producing_and_later_run_attempts_never_share_checkpoints(bridge, monkeypatch):
    monkeypatch.setenv('GITHUB_RUN_ID', '123')
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT', '1')
    first = bridge.build_config()['data_cache_dir']
    monkeypatch.setenv('GITHUB_RUN_ATTEMPT', '2')
    assert bridge.build_config()['data_cache_dir'] != first
    for name in ('run-bridge', 'run-bridge-r2'):
        upload = next(step for step in CONFIG['jobs'][name]['steps']
                      if step.get('name') == 'Bewaar log + picks als artifact')
        assert 'results/tradingagents_resume/' in upload['with']['path']
