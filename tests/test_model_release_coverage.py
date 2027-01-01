"""Consumers honor the exact manual release policy without accepting bad rows."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from common import model_inputs as inputs
from common.feature_coverage import POLICY

DAY = (datetime.now(timezone.utc).date()-timedelta(days=1)).isoformat()


@pytest.fixture(autouse=True)
def isolate_calendar_and_expected_identity(monkeypatch):
    monkeypatch.setattr(inputs, 'market_closed', lambda *args:False)
    for key in ('FEATURE_EXPECTED_RUN_ID', 'FEATURE_EXPECTED_RUN_ATTEMPT', 'FEATURE_EXPECTED_SHA'):
        monkeypatch.delenv(key, raising=False)


def context():
    return dict(schema_version=2, status='ready', data_ready=True, selection_cutoff=DAY,
                source_run_id='123', source_run_attempt='1', source_sha='a'*40,
                source_event='workflow_dispatch', generated_at=datetime.now(timezone.utc).isoformat(),
                rows_written=500, rows_by_date={DAY:500}, readiness=dict(
                    latest_selection_date=DAY, minimum_coverage=.5, technical_coverage=dict(POLICY),
                    coverage_by_selection_date={DAY:dict(expected_tickers=1000, valid_tickers=500,
                        excluded_tickers=500, pending_tickers=0)}, required_parts=dict(
                        selection_seed=True, source_scans=True, feature_enrichment=True)))


def frame(day=DAY):
    return pd.DataFrame(dict(ticker=[f'T{i}' for i in range(10)], datum=[day]*10,
        technische_datum=[inputs.technical_day(day)]*10, feature=[1.0]*7+[None]*3))


def test_only_complete_rows_from_explicit_partial_release_are_accepted():
    with pytest.raises(inputs.InputUnavailable): inputs.scoring_inputs(frame(), ['feature'], date_column='datum')
    accepted, coverage = inputs.scoring_inputs(frame(), ['feature'], date_column='datum', feature_context=context())
    assert list(accepted.ticker) == [f'T{i}' for i in range(7)]
    assert accepted.feature.notna().all()
    assert coverage[0]['total'] == 10 and coverage[0]['usable'] == 7
    assert coverage[0]['ratio'] == .7 and coverage[0]['minimum_required'] == .5
    assert coverage[0]['feature_source_run_id'] == '123'


def test_wrong_dates_still_excluded_and_minimum_rows_still_enforced():
    data = frame(); data.loc[0, 'technische_datum'] -= pd.Timedelta(days=1)
    accepted, _ = inputs.scoring_inputs(data, ['feature'], date_column='datum', feature_context=context())
    assert 'T0' not in set(accepted.ticker)
    with pytest.raises(inputs.InputUnavailable):
        inputs.scoring_inputs(data, ['feature'], date_column='datum', min_rows=7, feature_context=context())


@pytest.mark.parametrize('bad', ['policy', 'event', 'stale', 'parts', 'count'])
def test_invalid_partial_manifest_cannot_lower_consumer_minimum(bad):
    ctx = context()
    if bad == 'policy': ctx['readiness']['technical_coverage']['policy'] = 'unreviewed'
    if bad == 'event': ctx['source_event'] = 'schedule'
    if bad == 'stale': ctx['generated_at'] = (datetime.now(timezone.utc)-timedelta(hours=31)).isoformat()
    if bad == 'parts': ctx['readiness']['required_parts']['feature_enrichment'] = False
    if bad == 'count': ctx['readiness']['coverage_by_selection_date'][DAY]['valid_tickers'] = 499
    with pytest.raises(ValueError):
        inputs.scoring_inputs(frame(), ['feature'], date_column='datum', feature_context=ctx)


def test_history_other_days_and_stricter_model_requirements_keep_original_minimum():
    ctx = context()
    with pytest.raises(inputs.InputUnavailable):
        inputs.scoring_inputs(frame(), ['feature'], date_column='datum', historical=True, feature_context=ctx)
    with pytest.raises(inputs.InputUnavailable):
        inputs.scoring_inputs(frame(), ['feature'], date_column='datum', min_coverage=.9, feature_context=ctx)
    previous = (pd.Timestamp(DAY)-pd.Timedelta(days=1)).date().isoformat()
    with pytest.raises(inputs.InputUnavailable):
        inputs.scoring_inputs(frame(previous), ['feature'], date_column='datum', feature_context=ctx)


def test_future_cohort_is_not_authorized_by_partial_release():
    future = (pd.Timestamp(DAY)+pd.Timedelta(days=1)).date().isoformat()
    with pytest.raises(inputs.InputUnavailable, match='nieuwer'):
        inputs.scoring_inputs(frame(future), ['feature'], date_column='datum', feature_context=context())


def test_ordinary_manifest_does_not_change_default_coverage():
    ctx = context(); del ctx['readiness']['technical_coverage']
    with pytest.raises(inputs.InputUnavailable):
        inputs.scoring_inputs(frame(), ['feature'], date_column='datum', feature_context=ctx)


@pytest.mark.parametrize('meta,expected', [(False,794),(True,724)])
def test_recovery_cohort_keeps_calendar_and_model_specific_exclusions(monkeypatch, meta, expected):
    # Mirror the observed failure: 1512 individual stocks plus one pair row;
    # 456 rejected stocks had a closed market. Meta additionally needs a bot score.
    ctx = context(); ctx['rows_written'] = 794; ctx['rows_by_date'] = {DAY:794}
    ctx['readiness']['coverage_by_selection_date'][DAY].update(
        expected_tickers=1512, valid_tickers=794, excluded_tickers=718)
    data = pd.DataFrame(dict(ticker=[f'T{i}' for i in range(1513)], datum=[DAY]*1513,
        technische_datum=[inputs.technical_day(DAY)]*1513, feature=[1.0]*794+[None]*719))
    closed = {f'T{i}' for i in range(794,1250)}
    monkeypatch.setattr(inputs, 'market_closed', lambda ticker, day:ticker in closed)
    kwargs = {}
    features = ['feature']
    if meta:
        data['strategie'] = ['bot_00mr_orb']*64+['bot_00cs']*(1513-64)
        data['score'] = [None]*64+[1.0]*(1513-64)
        data.loc[64:69, 'feature'] = None
        features.append('score')
        kwargs = dict(scoreless_strategies=('bot_00mr_orb',), min_rows=10)
    with pytest.raises(inputs.InputUnavailable):
        inputs.scoring_inputs(data, features, date_column='datum', **kwargs)
    accepted, coverage = inputs.scoring_inputs(data, features, date_column='datum',
                                              feature_context=ctx, **kwargs)
    assert len(accepted) == expected
    assert accepted[features].notna().all().all()
    assert not set(accepted.ticker) & closed
    assert coverage[0]['total'] == 1057
    if meta: assert coverage[0]['eligible'] == 993
