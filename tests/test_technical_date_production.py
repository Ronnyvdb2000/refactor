import pandas as pd
from maintenance.sel_par_direct import TECH, technical_values


def features():
    days = pd.bdate_range(end='2026-12-04', periods=300)
    return pd.DataFrame({name.upper(): 1.0 for name in TECH}, index=days)


def test_missing_weekday_is_not_replaced_by_previous_bar():
    assert technical_values(features(), '2026-12-07') == {}


def test_weekend_uses_exact_preceding_friday():
    for day in ('2026-12-05', '2026-12-06'):
        assert str(technical_values(features(), day)['tech_koersdatum']) == '2026-12-04'


def test_missing_friday_is_not_replaced_by_thursday():
    assert technical_values(features().iloc[:-1], '2026-12-06') == {}


def test_later_bar_cannot_fill_missing_required_day():
    data = features()
    data.loc[pd.Timestamp('2026-12-08')] = 1.0
    assert technical_values(data, '2026-12-07') == {}
