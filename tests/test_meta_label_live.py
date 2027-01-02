"""De meta-labelclassifier bewaart een live onderzoeksselectie, of niets."""
import numpy as np
import pandas as pd

from meta_models import a_meta_label_classifier as meta

BASE = ['pct_from_ma200', 'score']


class Cursor:
    def __init__(self, rows): self.rows = rows
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, *a): pass
    def fetchall(self): return self.rows


class Conn:
    def __init__(self, rows): self.rows = rows
    def cursor(self, **k): return Cursor(self.rows)
    def commit(self): pass


def run(monkeypatch, rows, train_rows=40):
    saved = []
    monkeypatch.setattr(meta, 'load_feature_context', lambda: dict(selection_cutoff='2026-12-31'))
    monkeypatch.setattr(meta, 'sel_par_query', lambda q: q)
    real = meta.scoring_inputs
    monkeypatch.setattr(meta, 'scoring_inputs', lambda *a, **k: real(
        *a, date_column=k['date_column'], today='2027-01-01'))
    monkeypatch.setattr('common.model_archive.record', lambda conn, data, **k: saved.append((data, k)))
    x = np.linspace(0, 1, train_rows)
    train = pd.DataFrame(dict(datum=pd.Timestamp('2026-09-01'), F_pct_from_ma200=x,
                              F_score=0., label_end=pd.Timestamp('2026-09-15'), label=(x > .5).astype(float)))
    count = meta.live_selectie(
        Conn(rows), train, ['F_pct_from_ma200', 'F_score'], BASE, ['bot_a'], horizon=10,
        threshold=3.0, model_type='logreg', embargo_dagen=20, min_train=30)
    return count, saved


def row(ticker, value, strategie='bot_a'):
    return dict(ticker=ticker, datum='2026-12-31', strategie=strategie, koers=10.,
                technische_datum=None if value is None else '2026-12-31',
                pct_from_ma200=value, score=None)


def test_saves_ranked_research_cohort(monkeypatch):
    count, saved = run(monkeypatch, [row('AAPL', 1.), row('MSFT', 5.), row('IBM', 3., 'bot_b')])
    data, options = saved[0]
    assert count == 2 and list(data.ticker) == ['MSFT', 'AAPL']
    assert options['mode'] == 'prospective' and options['config']['candidate_only']


def test_missing_input_or_training_saves_nothing(monkeypatch):
    assert run(monkeypatch, [row('AAPL', 1.), row('MSFT', None)]) == (0, [])
    assert run(monkeypatch, [row('AAPL', 1.)], train_rows=10) == (0, [])
    assert run(monkeypatch, []) == (0, [])
