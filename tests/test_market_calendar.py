"""Gesloten beurzen tellen niet mee; ontbrekende koersen op open beurzen wel."""
from datetime import date

import pandas as pd
import pytest

from common import run_manifest
from common.market_calendar import all_markets_closed, market_closed
from common.model_inputs import InputUnavailable, scoring_inputs


def frame(rows, day='2026-12-31'):
    return pd.DataFrame([dict(ticker=t, datum=day, technische_datum=day if v is not None else None, rsi14=v)
                         for t, v in rows])


def run(data):
    return scoring_inputs(data, ['rsi14'], date_column='datum', today='2027-01-01')


def test_calendar():
    assert market_closed('SAP.DE', date(2026, 12, 31))
    assert not market_closed('AAPL', date(2026, 12, 31))
    assert market_closed('AAPL', date(2027, 1, 1))
    assert not market_closed('ONBEKEND.XX', date(2027, 1, 1))
    assert all_markets_closed(date(2027, 1, 1))
    assert not all_markets_closed(date(2026, 12, 31))


def test_closed_market_is_not_counted():
    ready, coverage = run(frame([('AAPL', 1.0), ('ABI.BR', 2.0), ('SAP.DE', None), ('NESN.SW', None)]))
    assert list(ready.ticker) == ['AAPL', 'ABI.BR']
    assert coverage[0]['usable'] == coverage[0]['total'] == 2


def test_missing_quote_on_open_market_still_blocks():
    with pytest.raises(InputUnavailable, match='1/2'):
        run(frame([('AAPL', 1.0), ('MSFT', None)]))


def test_day_without_any_market_is_skipped():
    data = pd.concat([frame([('AAPL', 1.0)]), frame([('AAPL', None)], day='2027-01-01')])
    ready, coverage = run(data)
    assert [c['datum'] for c in coverage] == ['2026-12-31']


def release(latest, closed_days):
    parts = {name: True for name in run_manifest.PARTS}
    counts = dict(expected_tickers=1, valid_tickers=1, excluded_tickers=0, pending_tickers=0)
    readiness = dict(required_parts=parts, latest_selection_date=latest, minimum_coverage=.8,
                     coverage_by_selection_date={latest: counts})
    if closed_days:
        readiness['market_closed_days'] = closed_days
    return dict(schema_version=2, data_ready=True, selection_cutoff='2027-01-01',
                rows_written=1, readiness=readiness)


def test_release_may_end_before_a_closed_day_only_when_recorded():
    run_manifest.validate_release(release('2026-12-31', ['2027-01-01']))
    with pytest.raises(ValueError, match='peildatum'):
        run_manifest.validate_release(release('2026-12-31', None))
    with pytest.raises(ValueError, match='peildatum'):
        run_manifest.validate_release(release('2026-12-30', ['2027-01-01']))
