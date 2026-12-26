from datetime import datetime
from unittest.mock import Mock
import json
from pathlib import Path
import pandas as pd
import pytest
import yaml
from common.shared_quotes import CONSUMERS,local_history
from maintenance.shared_quote_pilot import calculate
from test_shared_quotes import Objects,publish,frame,NOW


@pytest.mark.parametrize('consumer',['bot_00db','bot_00supervar-na'])
def test_extra_real_calculators_read_shared_input_without_yahoo(frame,tmp_path,monkeypatch,consumer):
    from common import io,shared_quotes
    import strats.bot_00supervar as supervar
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return NOW
    objects=Objects();store,key,_=publish(objects,frame)
    store.fetch(key,tmp_path,now=NOW)
    monkeypatch.setattr(shared_quotes,'datetime',Clock)
    monkeypatch.setattr(supervar,'today_str',lambda:NOW.date().isoformat())
    monkeypatch.setenv('SHARED_QUOTES_PATH',str(tmp_path));monkeypatch.setenv('SHARED_QUOTES_CONSUMER',consumer)
    network=Mock(side_effect=AssertionError('No Yahoo access for shared requests'))
    monkeypatch.setattr(io,'_download_yahoo_history',network)
    actual=io.download_history(['AAA','BBB'])
    pd.testing.assert_frame_equal(actual,frame,check_exact=True)
    assert calculate(actual,consumer)==calculate(frame,consumer)
    network.assert_not_called()


def test_consumer_policy_and_workflows_activate_only_reviewed_routes():
    assert set(CONSUMERS)=={'bot_00vcp','bot_00mr-eod','bot_00db','bot_00supervar-na'}
    policy=json.loads(Path('config/shared_quotes.json').read_text())
    assert set(policy['enabled_consumers'])==set(CONSUMERS)
    for filename,job,consumer in [('run_00db.yml','bot-00db-r2','bot_00db'),
        ('run_00supervar.yml','bot-00super-na-r2','bot_00supervar-na')]:
        jobs=yaml.safe_load((Path('.github/workflows')/filename).read_text())['jobs']
        assert jobs[job]['needs']==['backend','prepare-quotes']
        assert jobs['prepare-quotes']['if']==jobs[job]['if']
        assert jobs['prepare-quotes']['concurrency']['group']=='refactor-yahoo-daily'
        assert jobs[job]['concurrency']['group']=='project-r2-writer'
        assert jobs[job]['env']['SHARED_QUOTES_CONSUMER']==consumer
        assert jobs[job]['env']['SHARED_QUOTES_SUBSET_PATH']=='shared-provider-quotes'
        assert 'prepare-quotes' in jobs['pipeline-followup']['needs']
        assert sum('provider_live fetch' in s.get('run','') for s in jobs[job]['steps'])==1
        if filename=='run_00supervar.yml':
            eu=jobs['bot-00super-eu-r2']
            assert eu['needs']=='backend' and 'SHARED_QUOTES_SUBSET_PATH' not in eu['env']
            assert "inputs.region == 'namerika'" in jobs['prepare-quotes']['if']
            assert "inputs.region == 'europa'" in eu['if']


def test_empty_input_is_safe_for_both_extra_calculators():
    from common.shared_quotes import empty_frame
    assert json.loads(calculate(empty_frame(),'bot_00db'))=={}
    assert json.loads(calculate(empty_frame(),'bot_00supervar-na'))=={'signals':{},'skipped':{}}
