"""Een kandidaatmodel bewaart een live selectie, of niets bij ongeldige invoer."""
from contextlib import nullcontext

import numpy as np
import pandas as pd

from common import candidate_picks, project_db


class Model:
    def predict_proba(self, x):
        p = np.linspace(.2, .8, len(x))
        return np.c_[1 - p, p]


def run(monkeypatch, values):
    saved = []
    frame = pd.DataFrame([dict(ticker=t, datum='2026-12-31', koers=10.,
                               technische_datum='2026-12-31', rsi14=v) for t, v in values])
    monkeypatch.setenv('SUPABASE_DB_URL', 'postgresql://unused')
    monkeypatch.setattr(candidate_picks, 'load_feature_context',
                        lambda: dict(selection_cutoff='2026-12-31',
                                     readiness=dict(minimum_coverage=.8)))
    monkeypatch.setattr(project_db, 'connect', lambda *a, **k: nullcontext(object()))
    monkeypatch.setattr(candidate_picks, 'sel_par_query', lambda query: query)
    monkeypatch.setattr(candidate_picks.pd, 'read_sql_query', lambda *a, **k: frame)
    monkeypatch.setattr(candidate_picks, 'record', lambda conn, data, **k: saved.append((data, k)))
    # De testdag ligt vast; de leeftijdscontrole mag niet van de klok afhangen.
    real = candidate_picks.scoring_inputs
    monkeypatch.setattr(candidate_picks, 'scoring_inputs',
                        lambda *a, **k: real(*a, today='2027-01-01', **k))
    count = candidate_picks.publish_candidate_picks(
        Model(), ['rsi14'], model='lightgbm', version='v', horizon='10d', target='excess',
        train=pd.DataFrame(dict(datum=pd.to_datetime(['2026-11-01']))))
    return count, saved


def test_saves_prospective_candidate_cohort(monkeypatch):
    count, saved = run(monkeypatch, [('AAPL', 1.), ('MSFT', 2.)])
    data, options = saved[0]
    assert count == 2 and options['mode'] == 'prospective'
    assert options['config']['candidate_only'] and options['run_key'].endswith(':live')


def test_insufficient_input_saves_nothing(monkeypatch):
    assert run(monkeypatch, [('AAPL', 1.), ('MSFT', None)]) == (0, [])
