"""Cycle eligibility and explicit source identities, separate from bot start times."""
from datetime import datetime, time, timezone

EVENING_CYCLE_START = time(19, 15)
PREFIX = 'Pipeline source | '


def ready_at(slot):
    # Intraday market scans retain their distinct data moments. All evening
    # sources share one cycle boundary and then follow dependency/order progress.
    if slot.hour < 19:
        return slot
    return datetime.combine(slot.date(), EVENING_CYCLE_START, timezone.utc)


def matches(run, slot, until):
    """Early pipeline starts need an exact cycle tag; timestamps alone cannot prove it."""
    if run.get('event') not in ('schedule', 'workflow_dispatch'):
        return False
    created = datetime.fromisoformat(run['created_at'].replace('Z', '+00:00'))
    title = run.get('display_title', '')
    if title.startswith(PREFIX):
        return (run.get('event') == 'workflow_dispatch'
                and title.startswith(PREFIX + slot.isoformat() + ' | ')
                and ready_at(slot) <= created < until)
    return slot <= created < until
