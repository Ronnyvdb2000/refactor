from copy import deepcopy
from datetime import date

from maintenance.sel_par_progress import acknowledgement, pending_rows

DAY = date(2026, 12, 27)


def test_restart_after_full_batch_advances_past_unavailable_rows():
    rows = [dict(ticker=str(i), datum='2026-12-24', koers_selectiedatum=10,
                 rendement_basis_koers='raw', verrijking_status={}) for i in range(2039)]
    # Persist acknowledgements for the first batch, including unavailable input.
    for row in pending_rows(rows, DAY)[:2000]:
        row['verrijking_status'] = dict(data_review='Geen koershistorie',
                                      feature_attempt=acknowledgement(row, DAY))
    rows = deepcopy(rows)
    remaining = pending_rows(rows, DAY)
    assert len(remaining) == 39
    for row in remaining:
        row['verrijking_status']['feature_attempt'] = acknowledgement(row, DAY)
    assert pending_rows(rows, DAY) == []
    assert len(pending_rows(rows, date(2026,12,28))) == 2039


def test_rollback_new_row_or_changed_source_remains_pending():
    row = dict(ticker='TEST', datum='2026-12-24', koers_selectiedatum=10,
               rendement_basis_koers='raw', verrijking_status={})
    assert pending_rows([row], DAY) == [row]
    row['verrijking_status']['feature_attempt'] = acknowledgement(row, DAY)
    row['technicals_aanwezig'] = False
    assert pending_rows([row], DAY) == []  # Attempted does not mean usable.
    row['koers_selectiedatum'] = 11
    assert pending_rows([row], DAY) == [row]
