"""Late canonical selections must invalidate the completed-day shortcut."""
from datetime import date
from unittest.mock import MagicMock

import pytest

from maintenance.sel_par_seed import seed_selections
from maintenance import refresh_sel_par as refresh

DAY = date(2026, 12, 8)
TICKERS = ('APN.L', 'BCG.L', 'CEPU', 'CMP.WA', 'CXM', 'GRDN', 'PARR', 'PAS.WA', 'PNTG')


def test_late_nine_selections_bypass_day_marker_then_repeat_without_force():
    # Model the stored function's existing-day shortcut: without force it leaves
    # all late selections missing; with force its upsert copies them.
    cur = MagicMock()
    missing = [(ticker, DAY.isoformat()) for ticker in TICKERS]
    forces = []
    def execute(sql, params):
        if 'NOT EXISTS' in sql:
            cur.fetchall.return_value = list(missing)
        elif 'zaai_sel_par' in sql:
            forces.append(params[1])
            if params[1]:
                missing.clear()
            cur.fetchone.return_value = ({'status': 'selecties_overgezet' if params[1] else 'al_ververst'},)
    cur.execute.side_effect = execute
    result = seed_selections(cur, DAY, False, {})
    assert result['missing_seed_rows_reconciled'] == 9
    assert missing == []
    seed_selections(cur, DAY, False, {})
    assert forces == [True, False]


def test_failed_seed_reconciliation_blocks_before_enrichment():
    cur = MagicMock()
    cur.fetchall.return_value = [('APN.L', '2026-12-08')]
    cur.fetchone.return_value = ({'status': 'al_ververst'},)
    with pytest.raises(RuntimeError, match='APN.L@2026-12-08'):
        seed_selections(cur, DAY, False, {})


def test_explicit_force_still_applies_without_missing_rows():
    cur = MagicMock()
    cur.fetchall.return_value = []
    cur.fetchone.return_value = ({'status': 'selecties_overgezet'},)
    seed_selections(cur, DAY, True, {})
    call = next(args for args, _ in cur.execute.call_args_list if 'zaai_sel_par' in args[0])
    assert call[1][1] is True


def test_valid_old_release_with_new_canonical_rows_is_not_completed(monkeypatch):
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    old_manifest = {'selection_cutoff': DAY.isoformat()}
    cur.fetchone.return_value = ({'run_manifest': old_manifest},)
    cur.fetchall.return_value = [('APN.L', '2026-12-08')]
    monkeypatch.setattr('common.run_manifest.validate_stored', lambda *args: old_manifest)
    assert refresh.completed_refresh(conn, DAY) is None
    cur.fetchall.return_value = []
    assert refresh.completed_refresh(conn, DAY) == old_manifest
