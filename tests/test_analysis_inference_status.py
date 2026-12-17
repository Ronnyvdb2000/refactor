from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from analyses import analyse_parameter_correlatie as ic
from analyses import analyse_forward_returns as forward


@pytest.mark.parametrize('bad_covariance', [None, np.array([[0.]]), np.array([[-1.]]),
                                         np.array([[np.nan]]), np.array([[np.inf]])])
def test_hac_failure_never_reads_ordinary_standard_error(monkeypatch, bad_covariance):
    class Model:
        params = np.array([0.2])
        @property
        def bse(self):
            pytest.fail('Ordinary OLS standard error must never substitute for HAC')
    monkeypatch.setattr(ic.sm, 'OLS', lambda *args: SimpleNamespace(fit=lambda: Model()))
    cov = Mock(return_value=bad_covariance)
    if bad_covariance is None:
        cov.side_effect = ValueError('covariance unavailable')
    monkeypatch.setattr(ic.sm.stats.sandwich_covariance, 'cov_hac', cov)
    with pytest.raises(ic.HACUnavailable):
        ic._t_toets_newey_west(np.linspace(-.2, .4, 30), 10, 5)


def test_valid_hac_keeps_existing_test_calculation(monkeypatch):
    model = SimpleNamespace(params=np.array([.2]))
    monkeypatch.setattr(ic.sm, 'OLS', lambda *args: SimpleNamespace(fit=lambda: model))
    monkeypatch.setattr(ic.sm.stats.sandwich_covariance, 'cov_hac', lambda *a, **k: np.array([[.04]]))
    mean, statistic, probability = ic._t_toets_newey_west(np.arange(30.), 10, 5)
    assert mean == .2 and statistic == pytest.approx(1.)
    assert 0 < probability < 1


def test_failed_hac_stays_visible_and_cannot_be_significant(monkeypatch, capsys):
    monkeypatch.setattr(ic, 'HORIZONS', [5])
    monkeypatch.setattr(ic.sm.stats.sandwich_covariance, 'cov_hac', Mock(side_effect=RuntimeError('failed')))
    df = pd.DataFrame([dict(datum=day, strategie='source', feature=i, flag=i < 10, fwd_ret_5d=i+.1*day)
                       for day in range(12) for i in range(20)])
    result = ic.bereken_correlaties(df, ['feature'], ['flag'], 10, 10, 10, 1)
    assert len(result) == 2
    assert set(result['toets_status']) == {'niet_beschikbaar'}
    assert result['p_waarde'].isna().all()
    assert not result['significant_fdr'].any()
    text = ic.print_rapport(result, 5, 10, 1)
    assert 'N/B' in text and 'RuntimeError' in text and 'per horizon' in text
    assert 'geen significantieclaim' in capsys.readouterr().out


def test_unavailable_test_does_not_shrink_fdr_family(monkeypatch):
    monkeypatch.setattr(ic, 'HORIZONS', [5])
    def result(df, column, *args):
        return dict(coefficient=.2, t_stat=2., p_waarde=.04 if column == 'a' else np.nan,
                    n_dagen=20, n_obs=100, toets_status='HAC' if column == 'a' else 'niet_beschikbaar')
    monkeypatch.setattr(ic, 'cross_sectionele_ic', result)
    df = pd.DataFrame([dict(datum=i, strategie='s', a=i, b=i, fwd_ret_5d=i) for i in range(30)])
    out = ic.bereken_correlaties(df, ['a', 'b'], [], 1, 1, 1, 1)
    assert not out['significant_fdr'].any()  # .04 does not pass a two-test BH family.


def test_forward_description_unchanged_but_naive_inference_is_explicit():
    df = pd.DataFrame([dict(strategie='s', datum=f'2026-01-{i//10+1:02}',
                            fwd_ret_5d=i, fwd_ret_10d=i, fwd_ret_20d=i) for i in range(30)])
    out = forward.bereken_statistieken(df, 30)
    assert len(out) == 3
    assert set(out['n']) == {30} and set(out['n_datums']) == {3}
    assert set(out['gemiddelde_pct']) == {14.5}
    report = forward.print_rapport(out, 20)
    assert 'VERKENNEND' in report and 'naïeve p' in report
    assert 'geen bevestigde significantie' in report and 'per horizon' in report
