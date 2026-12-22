"""Preserve one complete prepared decision per strategy and UTC decision day."""


def guard_publication(cursor, payload, rows):
    report = payload['scan_report']
    origin = report['origin_identity']['GITHUB_RUN_ID']
    available = report['available_at']
    cursor.execute("SELECT ticker,datum,beurs,parameters->>'source_origin_run_id', "
                   "parameters->>'source_available_at' FROM public.selecties "
                   "WHERE strategie=%s AND datum=%s",
                   (payload['inputs']['config']['strategie'], payload['day']))
    existing = cursor.fetchall()
    if not existing:
        return
    keys = {(row['ticker'], str(row['datum']), row.get('beurs')) for row in rows}
    stored_keys = {(ticker, str(day), exchange) for ticker, day, exchange, _, _ in existing}
    if (len(existing) != len(rows) or stored_keys != keys
            or any(old_origin != origin or old_available != available
                   for _, _, _, old_origin, old_available in existing)):
        raise ValueError('Existing day snapshot requires review; no additions or replacement')
