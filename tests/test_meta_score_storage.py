"""Exercise the scorer's write path with the production single-statement guard."""
from unittest.mock import MagicMock

import numpy as np
import pandas as pd

from common.project_sql_guard import validate
from meta_models import a_meta_model_score as meta


def test_meta_scores_use_guarded_single_statement_and_commit_before_notification(monkeypatch):
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    events = []
    def write(query, rows):
        validate(query)
        assert len(rows) == 12
        assert rows[0] == ('2026-12-02', 'T0', 'bot', 0.0, 'v1', meta.MODEL_HORIZON)
        events.append('write')
    cur.executemany.side_effect = write
    cur.execute.side_effect = lambda query, *args: validate(query)
    conn.commit.side_effect = lambda: events.append('commit')
    frame = pd.DataFrame(dict(ticker=[f'T{i}' for i in range(12)], strategie='bot', koers=10.))
    model = dict(versie='v1', horizon_dagen=meta.MODEL_HORIZON)
    monkeypatch.setattr(meta.sys, 'argv', ['score'])
    monkeypatch.setattr(meta, 'SUPABASE_DB_URL', 'test')
    monkeypatch.setattr(meta, 'project_connect', lambda *a: conn)
    monkeypatch.setattr(meta, 'haal_laatste_model', lambda *a: model)
    monkeypatch.setattr(meta, 'model_parameters', lambda *a: (['x'], None, None, None))
    monkeypatch.setattr(meta, 'haal_selecties', lambda *a: (frame, '2026-12-02'))
    monkeypatch.setattr(meta, 'scoring_inputs', lambda *a, **k: (frame, [dict(usable=12,total=12,datum='2026-12-02',technische_datum='2026-12-02')]))
    monkeypatch.setattr(meta, 'predict_scores', lambda *a: np.arange(12, dtype=float))
    monkeypatch.setattr(meta, 'bouw_telegram_bericht', lambda *a: 'report')
    monkeypatch.setattr(meta, 'send_telegram', lambda *a, **k: events.append('notify') or True)
    meta.main()
    assert events == ['write', 'commit', 'notify']
    conn.close.assert_called_once()
