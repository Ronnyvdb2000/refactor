from datetime import date

import pandas as pd
import pytest

from maintenance.sel_par_direct import labels, LabelReview


def prices(target):
    days = pd.bdate_range('2026-01-05', periods=6)
    return pd.DataFrame({'Close': [100.]*5+[target], 'Stock Splits': 0.}, index=days)


@pytest.mark.parametrize('target', [0.1, 2., 5000., 10000.])
def test_finite_extreme_returns_are_not_censored(target):
    details = {}
    values, dates = labels(prices(target), dict(datum='2026-01-05', koers_selectiedatum=100.),
                           date(2026, 1, 12), diagnostics=details)
    assert values['koers_5d'] == target
    assert values['rendement_5d_pct'] == pytest.approx((target/100.-1)*100)
    assert dates == {'5': '2026-01-12'}
    assert details['5'] == 'computed'
    assert details['10'] == 'insufficient_observed_sessions'


@pytest.mark.parametrize('target', [0., -1., float('nan'), float('inf')])
def test_missing_or_invalid_price_is_explicit_not_a_fabricated_total_loss(target):
    details = {}
    values, dates = labels(prices(target), dict(datum='2026-01-05', koers_selectiedatum=100.),
                           date(2026, 1, 12), diagnostics=details)
    assert 'rendement_5d_pct' not in values and dates == {}
    assert details['5'] == 'invalid_price_or_history_gap'


def test_existing_extreme_label_and_split_review_stay_protected():
    row = dict(datum='2026-01-05', koers_selectiedatum=100., koers_5d=0.1,
               rendement_5d_pct=-99.9, koersdatums={'5': '2026-01-12'})
    details = {}
    values, _ = labels(prices(1.), row, date(2026, 1, 12), diagnostics=details)
    assert 'rendement_5d_pct' not in values
    assert details['5'] == 'stored_label_preserved'
    history = prices(0.1)
    history.loc[history.index[2], 'Stock Splits'] = 2.
    with pytest.raises(LabelReview, match='onbekende splitbasis'):
        labels(history, row, date(2026, 1, 12))


def test_missing_provider_history_records_unknown_outcomes_without_imputation(monkeypatch):
    from unittest.mock import MagicMock
    import yfinance as yf
    from maintenance import sel_par_direct as direct
    selected = dict(ticker='MISSING', datum='2026-01-05', koers_selectiedatum=100.)
    monkeypatch.delenv('SEL_PAR_PREPARED_INPUTS', raising=False)
    monkeypatch.setattr(direct, 'enrichment_plan', lambda *args: ([selected], {'MISSING': [selected]}))
    monkeypatch.setattr(yf, 'Ticker', lambda *args: MagicMock(history=lambda **kwargs: pd.DataFrame()))
    monkeypatch.setattr(direct.time, 'sleep', lambda *args: None)
    writes = []
    monkeypatch.setattr(direct, 'update_row', lambda conn, row, values, **kwargs: writes.append((values, kwargs)))
    report = direct.enrich(MagicMock(), date(2026, 1, 12))
    assert report['label_rows'] == 0
    assert report['review'][0]['ticker'] == 'MISSING'
    values, detail = writes[0]
    assert values == {}
    assert set(detail['status']['label_horizons'].values()) == {'history_or_input_unavailable'}
