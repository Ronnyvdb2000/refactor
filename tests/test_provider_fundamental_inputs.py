import json
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock
import pandas as pd
import pytest
import yaml
from common.shared_quotes import CONSUMERS,QUOTE_ONLY_CONSUMERS
from maintenance.shared_quote_pilot import calculate
from test_shared_quotes import Objects,publish,frame,NOW


@pytest.mark.parametrize('consumer',['bot_00cs','bot_00dm'])
def test_shared_quote_inputs_do_not_request_or_invent_fundamentals(frame,tmp_path,monkeypatch,consumer):
    from common import io,shared_quotes
    from strats import bot_00cs,bot_00dm
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    objects=Objects();store,key,_=publish(objects,frame);store.fetch(key,tmp_path,now=NOW)
    monkeypatch.setattr(shared_quotes,'datetime',Clock)
    monkeypatch.setenv('SHARED_QUOTES_PATH',str(tmp_path));monkeypatch.setenv('SHARED_QUOTES_CONSUMER',consumer)
    network=Mock(side_effect=AssertionError('No new price or company requests'))
    monkeypatch.setattr(io,'_download_yahoo_history',network)
    monkeypatch.setattr(bot_00cs,'get_fundamentals',network)
    monkeypatch.setattr(bot_00dm,'compute_revenue_growth',network)
    shared=io.download_history(['AAA','BBB'])
    pd.testing.assert_frame_equal(shared,frame,check_exact=True)
    result=json.loads(calculate(shared,consumer))
    assert result==json.loads(calculate(frame,consumer))
    assert set(result)=={'scope','rows','sha256'} and result['scope']=='quote_input_only'
    assert result['rows']==len(frame)
    network.assert_not_called()


def test_quote_input_proof_covers_prices_not_just_row_counts(frame):
    changed=frame.copy();changed.loc[0,'Close']+=.01
    for consumer in QUOTE_ONLY_CONSUMERS:
        assert calculate(changed,consumer)!=calculate(frame,consumer)


def test_cs_calculation_and_bounded_publication_remain_separate():
    jobs=yaml.safe_load(Path('.github/workflows/run_00cs.yml').read_text())['jobs']
    scan=jobs['prepare-source-r2'];writer=jobs['bot-00cs-r2']
    assert scan['needs']==['backend','prepare-quotes']
    assert scan['concurrency']['group']=='refactor-yahoo-daily'
    assert writer['needs']==['backend','prepare-source-r2']
    assert writer['concurrency']['group']=='project-r2-writer'
    assert scan['env']['SHARED_QUOTES_CONSUMER']=='bot_00cs'
    assert not any(key.startswith('R2_') for key in scan['env'])
    fetch=[s for s in scan['steps'] if 'provider_live fetch' in s.get('run','')]
    assert len(fetch)==1 and set(fetch[0]['env'])=={'SHARED_MANIFEST_KEY','R2_ENDPOINT_URL','R2_BUCKET','R2_ACCESS_KEY_ID','R2_SECRET_ACCESS_KEY'}
    calculation=next(s for s in scan['steps'] if 'project_r2_source_live prepare' in s.get('run',''))
    assert 'secrets.' not in json.dumps(calculation)
    assert 'prepare-quotes' in jobs['pipeline-followup']['needs']


def test_dm_stays_report_only_without_database_runtime_or_credentials():
    jobs=yaml.safe_load(Path('.github/workflows/run_00dm.yml').read_text())['jobs'];scan=jobs['bot-00dm']
    assert scan['needs']=='prepare-quotes'
    assert scan['env']['SHARED_QUOTES_CONSUMER']=='bot_00dm'
    assert 'PROJECT_DB_BACKEND' not in scan['env']
    assert not any(key.startswith('R2_') for key in scan['env'])
    assert all(s.get('uses')!='./.github/actions/project-r2-module' for s in scan['steps'])
    report=next(s for s in scan['steps'] if s.get('run')=='python -m strats.bot_00dm live')
    assert not any(key.startswith('R2_') or key=='SUPABASE_DB_URL' for key in report.get('env',{}))
    assert 'SUPABASE_DB_URL' not in json.dumps(jobs)
    assert 'prepare-quotes' in jobs['pipeline-followup']['needs']
    assert set(QUOTE_ONLY_CONSUMERS)=={'bot_00cs','bot_00dm'} and len(CONSUMERS)==10
