"""Only reviewed persistent failures leave active scans; historical data stay intact."""
from copy import deepcopy
import json
from pathlib import Path

import pytest
from common import market_data_quality as quality
from common.active_tickers import filter_active_tickers,historical_ticker_lists
from common.io import load_active_tickers_from_file,load_tickers_from_file

BAD=['AAIF.L','AAZ.L','ABF.L','ACSO.L']
GOOD=['A3M.MC','AALB.AS','ACA.PA','AAPL','ATH.TO','ADM.L']


def test_exactly_four_repeated_ohlc_failures_are_reviewed_not_rounding_or_one_missed_day():
    assert sorted(x['ticker'] for x in quality.entries())==sorted(BAD)
    assert filter_active_tickers(BAD+GOOD,on_date='2026-12-23')==GOOD
    assert filter_active_tickers(BAD+GOOD,on_date='2026-12-22')==BAD+GOOD


def test_master_lists_and_backtest_context_are_unchanged(tmp_path):
    path=tmp_path/'tickers.txt';content=','.join(BAD+['AAPL']);path.write_text(content)
    assert load_active_tickers_from_file(path,on_date='2026-12-23')==['AAPL']
    assert set(load_tickers_from_file(path))==set(BAD+['AAPL'])
    @historical_ticker_lists
    def historical():return load_active_tickers_from_file(path,on_date='2026-12-23')
    assert set(historical())==set(BAD+['AAPL'])
    assert path.read_text()==content


def test_review_due_is_not_automatic_reenable_and_reviewed_end_is_dated():
    rows=quality.entries()
    assert quality.active('ABF.L','2027-01-10',registry=rows)
    rows=deepcopy(rows)
    next(r for r in rows if r['ticker']=='ABF.L')['exclude_through']='2026-12-30'
    assert quality.active('ABF.L','2026-12-30',registry=rows)
    assert not quality.active('ABF.L','2026-12-31',registry=rows)


@pytest.mark.parametrize('change',['review','end','evidence','reason','ticker','duplicate'])
def test_invalid_registry_fails_closed(tmp_path,monkeypatch,change):
    rows=deepcopy(quality.entries());row=rows[0]
    if change=='review':row['review_on']='2026-12-01'
    elif change=='end':row['exclude_through']='2026-12-01'
    elif change=='evidence':row['evidence_urls']=row['evidence_urls'][:1]
    elif change=='reason':row['reason']='one_missing_day'
    elif change=='ticker':row['ticker']='../bad'
    elif change=='duplicate':rows.append(deepcopy(row))
    path=tmp_path/'quality.json';path.write_text(json.dumps(dict(version=1,quarantines=rows)))
    monkeypatch.setattr(quality,'REGISTRY',path)
    with pytest.raises(ValueError):quality.entries()


def test_active_scan_log_identifies_reviewed_quality_policy(capsys):
    assert filter_active_tickers(['ABF.L','AAPL'],on_date='2026-12-23')==['AAPL']
    report=json.loads(capsys.readouterr().out)
    assert report['excluded'][0]['quality_ids']==['OHLC_REVIEW_20261223_ABF_L']
    assert report['quality_policy_hash']==quality.fingerprint(quality.entries())
