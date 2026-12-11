"""Reviewed, dated corporate-event exclusions; never delete source observations."""
from datetime import date
import hashlib
import json
from pathlib import Path
import re

REGISTRY = Path(__file__).resolve().parents[1] / 'config/corporate_events.json'


def events():
    data = json.loads(REGISTRY.read_text())
    if data['version'] != 1:
        raise ValueError('Unknown corporate-event registry version')
    seen = set()
    for event in data['events']:
        if event['id'] in seen or not re.fullmatch(r'[A-Z0-9._-]+', event['ticker']):
            raise ValueError('Invalid corporate-event identity')
        seen.add(event['id'])
        published = date.fromisoformat(event['published_on'])
        start = date.fromisoformat(event['known_from'])
        end = date.fromisoformat(event['exclude_through']) if event['exclude_through'] else None
        if start <= published or (end and end < start) or not event['source_url'].startswith('https://'):
            raise ValueError('Invalid dated corporate-event evidence')
    return data['events']


def policy_hash():
    return hashlib.sha256(json.dumps(events(), sort_keys=True).encode()).hexdigest()


def exclusions(ticker, on_date):
    matching = [event for event in events() if event['ticker'] == ticker]
    if not matching:
        return []
    day = date.fromisoformat(str(on_date)[:10])
    return [event for event in matching if event['ticker'] == ticker
            and event['known_from'] <= day.isoformat()
            and (event['exclude_through'] is None or day.isoformat() <= event['exclude_through'])]


def eligible_sql():
    """Only validated registry literals; aliases are fixed internal identifiers."""
    clauses = []
    for event in events():
        clause = f"p.ticker='{event['ticker']}' AND p.datum::date>=DATE '{event['known_from']}'"
        if event['exclude_through']:
            clause += f" AND p.datum::date<=DATE '{event['exclude_through']}'"
        clauses.append('('+clause+')')
    return 'NOT ('+' OR '.join(clauses)+')' if clauses else 'TRUE'
