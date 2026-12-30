"""Bound manual feature priority so it cannot starve its source dependencies."""
from datetime import datetime, timedelta, timezone

def may_hold_sources(run, source_status, now):
    if any(source_status.get(k) for k in ('missing', 'failed_sources', 'active')):
        return False
    if run.get('status') == 'completed':
        return False
    try:
        created = datetime.fromisoformat(run['created_at'].replace('Z', '+00:00'))
    except (KeyError, TypeError, ValueError):
        return False
    if created.tzinfo is None:
        return False
    age = now.astimezone(timezone.utc) - created
    return timedelta(0) <= age < timedelta(minutes=15)
