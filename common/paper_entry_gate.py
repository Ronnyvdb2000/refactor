"""Operational veto on NEW decisions only; frozen engines and baskets stay intact."""
from contextlib import contextmanager
import json
from common.corporate_events import exclusions, policy_hash


@contextmanager
def guard_new_decisions(engine, *, enabled=True):
    report = dict(policy_hash=policy_hash(), exclusions=[], follow_only=not enabled)
    if not enabled:
        yield report
        return
    original = engine.freeze_batch

    def guarded(conn, trial, now, fetch=None):
        candidates, _ = engine.load_candidates(conn, trial, now)
        blocked = []
        for ticker in sorted({row['ticker'] for rows in candidates.values() for row in rows}):
            for event in exclusions(ticker, now.date()):
                blocked.append(dict(ticker=ticker, event_id=event['id'], reason=event['reason'],
                                    known_from=event['known_from'], source_url=event['source_url']))
        if blocked:
            report['exclusions'] = blocked
            print('::warning::Nieuwe paperbeslissing geweigerd wegens bekende corporate event; mandjes behouden.')
            print(json.dumps(dict(status='paper_entry_excluded', exclusions=blocked,
                                  policy_hash=policy_hash())), flush=True)
            return None  # Do not silently fill the slot with a lower-ranked candidate.
        if isinstance(trial,dict):
            required=trial['protocol']['top_n']
            pools=[{row['ticker'] for row in rows} for rows in candidates.values()]
            common=set.intersection(*pools) if pools else set()
            report.update(required_candidates=required,common_candidates=len(common),
                          candidate_counts={key:len(rows) for key,rows in candidates.items()})
            if not candidates or len(common)<required:
                report['status']='waiting_for_current_scores' if not candidates else 'insufficient_common_candidates'
                print(json.dumps({**report,'stage':'paper_entry_waiting'}),flush=True)
                return None
        report['status']='candidate_gate_passed'
        return original(conn, trial, now, fetch) if fetch is not None else original(conn, trial, now)

    engine.freeze_batch = guarded
    try:
        yield report
    finally:
        engine.freeze_batch = original
