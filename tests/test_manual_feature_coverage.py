"""Manual repair releases only complete dated snapshots with explicit reduced coverage."""
from copy import deepcopy
from datetime import date

import pytest

from common.feature_coverage import POLICY, publication_policy
from common.run_manifest import validate_release, validate_stored, manifest_hash
from common.feature_pipeline import context_summary

DAY = '2026-12-31'
COUNTS = dict(expected_tickers=1512, valid_tickers=794, excluded_tickers=718, pending_tickers=0)
MANUAL = dict(GITHUB_EVENT_NAME='workflow_dispatch', ALLOW_PARTIAL_SOURCE_REPAIR='true',
              ALLOW_PARTIAL_TECHNICAL_REPAIR='true')


def context():
    return dict(schema_version=2, status='ready', data_ready=True, selection_cutoff=DAY,
                source_event='workflow_dispatch', rows_written=794, readiness=dict(
                    latest_selection_date=DAY, minimum_coverage=.5, technical_coverage=dict(POLICY),
                    coverage_by_selection_date={DAY:dict(COUNTS)}, required_parts=dict(
                        selection_seed=True, source_scans=True, feature_enrichment=True)))


def test_actual_repair_counts_are_accepted_only_with_explicit_manual_policy():
    assert publication_policy(date.fromisoformat(DAY), DAY, COUNTS, MANUAL) == (.5, POLICY)
    assert validate_release(context())['rows_written'] == 794
    notice = context_summary(dict(context(), source_run_id='123', source_run_attempt='1', source_sha='a'*40))
    assert '794/1512' in notice and '718 uitgesloten' in notice


@pytest.mark.parametrize('env', [{}, dict(MANUAL, GITHUB_EVENT_NAME='schedule'),
                                 dict(MANUAL, ALLOW_PARTIAL_SOURCE_REPAIR='false'),
                                 dict(MANUAL, ALLOW_PARTIAL_TECHNICAL_REPAIR='false')])
def test_ordinary_runs_retain_eighty_percent(env):
    assert publication_policy(DAY, DAY, COUNTS, env) == (.8, None)
    ctx = context()
    del ctx['readiness']['technical_coverage']
    with pytest.raises(ValueError):
        validate_release(ctx)


@pytest.mark.parametrize('change', ['event', 'policy', 'cutoff', 'count', 'ratio', 'pending', 'parts', 'rows'])
def test_manual_repair_cannot_bypass_other_release_guards(change):
    ctx = context(); readiness = ctx['readiness']; counts = readiness['coverage_by_selection_date'][DAY]
    if change == 'event': ctx['source_event'] = 'schedule'
    if change == 'policy': readiness['technical_coverage']['minimum_coverage'] = .4
    if change == 'cutoff': ctx['selection_cutoff'] = '2027-01-01'
    if change == 'count':
        counts.update(valid_tickers=499, excluded_tickers=1013)
        ctx['rows_written'] = 499
    if change == 'ratio': counts['expected_tickers'] = 1600; counts['excluded_tickers'] = 806
    if change == 'pending': counts.update(excluded_tickers=717, pending_tickers=1)
    if change == 'parts': readiness['required_parts']['feature_enrichment'] = False
    if change == 'rows': ctx['rows_written'] = 795
    with pytest.raises(ValueError): validate_release(ctx)


def test_minimum_count_and_current_day_and_pending_guards():
    for counts in [dict(COUNTS, valid_tickers=499), dict(COUNTS, expected_tickers=2000),
                   dict(COUNTS, pending_tickers=1)]:
        assert publication_policy(DAY, DAY, counts, MANUAL) == (.8, None)
    assert publication_policy('2027-01-01', DAY, COUNTS, MANUAL) == (.8, None)
    assert publication_policy(DAY, DAY, dict(COUNTS, valid_tickers=1400), MANUAL) == (.8, None)


def test_reduced_coverage_still_requires_exact_durable_release():
    ctx = context()
    value = dict(input_released=True, data_ready=True, enrichment=dict(complete_execution=True),
                 run_manifest=ctx, manifest_hash=manifest_hash(ctx),
                 bronruns=dict(missing=[],active=[],failed_sources=[]))
    assert validate_stored(value, ctx) is value
    changed = deepcopy(ctx)
    changed['readiness']['technical_coverage']['minimum_valid_tickers'] = 1
    with pytest.raises(ValueError): validate_stored(value, changed)
    with pytest.raises(RuntimeError): validate_stored(dict(value, manifest_hash='wrong'), ctx)


def test_producer_excludes_incomplete_rows_and_publishes_policy(monkeypatch, tmp_path):
    from unittest.mock import MagicMock
    from maintenance.sel_par_direct import publish_input_manifest, REQUIRED
    from common.feature_pipeline import load_feature_context
    monkeypatch.chdir(tmp_path)
    for key, value in dict(MANUAL, FEATURE_BUILD_MANIFEST=str(tmp_path/'feature.json'),
                           GITHUB_RUN_ID='123', GITHUB_RUN_ATTEMPT='1', GITHUB_SHA='a'*40).items():
        monkeypatch.setenv(key, value)
    for key in ('FEATURE_EXPECTED_RUN_ID', 'FEATURE_EXPECTED_RUN_ATTEMPT', 'FEATURE_EXPECTED_SHA'):
        monkeypatch.delenv(key, raising=False)
    rows = [dict(ticker=f'T{i}', datum=DAY, koers_selectiedatum=10,
                 verrijking_status=dict(geprobeerd_op='2027-01-01'), selection_seeded=True,
                 bar_datum=DAY, **{'tech_'+k:1 if i < 500 else None for k in REQUIRED})
            for i in range(1000)]
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value = rows
    ctx = publish_input_manifest(conn, date.fromisoformat(DAY), required_parts=dict(
        selection_seed=True, source_scans=True, feature_enrichment=True))
    assert ctx['rows_written'] == 500
    assert ctx['readiness']['coverage_by_selection_date'][DAY]['excluded_tickers'] == 500
    assert ctx['readiness']['technical_coverage'] == POLICY
    assert load_feature_context() == ctx
    monkeypatch.setenv('ALLOW_PARTIAL_SOURCE_REPAIR', 'false')
    with pytest.raises(ValueError, match='bruikbare technische snapshots'):
        publish_input_manifest(conn, date.fromisoformat(DAY), required_parts=dict(
            selection_seed=True, source_scans=True, feature_enrichment=True))
