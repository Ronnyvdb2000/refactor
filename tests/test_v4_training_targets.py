"""Exercise the trainer boundary: unknown outcomes cannot alter retained targets."""
import pandas as pd
import pytest
from models import xgboostV4 as v4


@pytest.mark.parametrize('mode', ['top25', 'abs'])
@pytest.mark.parametrize('late_end,review', [('2100-01-01', None), (None, None),
    ('invalid', None), ('2023-01-16', 'split_review')])
def test_unknown_outcome_cannot_change_training_targets(monkeypatch, mode, late_end, review):
    for name in ['FEATURE_BUILD_MANIFEST', 'FEATURE_BUILD_REQUIRED']:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(v4, 'TARGET_MODE', mode)
    days = pd.date_range('2023-01-01', periods=100, freq='7D')
    raw = pd.DataFrame([dict(ticker=t, datum=d, fwd_ret_10d=value,
        label_end_10d=d+pd.offsets.BDay(10), labels_review=None,
        **{f:1. for f in v4.FEATURE_TECHNISCH})
        for d in days for t, value in zip('ABCD', [-1., 1., 2., 100.])])
    raw['label_end_10d'] = raw.label_end_10d.astype(object)
    raw.loc[3, ['label_end_10d', 'labels_review']] = [late_end, review]
    observed = []

    class CapturedTraining(Exception):
        pass

    def capture(train, *args):
        observed.append(train[['ticker', 'datum', 'is_profitable']].copy())
        raise CapturedTraining

    monkeypatch.setattr(v4, 'selecteer_features', capture)
    for future_return in [100., -100.]:
        frame = raw.copy()
        frame.loc[3, 'fwd_ret_10d'] = future_return
        with pytest.raises(CapturedTraining):
            v4.train_voor_horizon(frame, '10d')
    pd.testing.assert_frame_equal(*observed)
    first = observed[0].loc[observed[0].datum == days[0]]
    assert first.ticker.tolist() == list('ABC')
    assert first.is_profitable.tolist() == ([0, 0, 1] if mode == 'top25' else [0, 1, 1])
