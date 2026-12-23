"""Reviewed, dated active-scan quarantines; never remove historical observations."""
from datetime import date
import hashlib
import json
from pathlib import Path
import re

REGISTRY=Path(__file__).resolve().parents[1]/'config/market_data_quality.json'


def entries():
    value=json.loads(REGISTRY.read_text())
    if value['version']!=1:raise ValueError('Unknown market-data quality registry version')
    seen=set()
    for item in value['quarantines']:
        start=date.fromisoformat(item['known_from'])
        review=date.fromisoformat(item['review_on'])
        end=date.fromisoformat(item['exclude_through']) if item['exclude_through'] else None
        if (item['id'] in seen or not re.fullmatch(r'[A-Z0-9._-]+',item['ticker'])
                or review<start or (end and end<start)
                or item['reason']!='repeated_inconsistent_ohlc'
                or len(set(item['evidence_urls']))<2
                or any(not re.fullmatch(r'https://github.com/Ronnyvdb2000/refactor/actions/runs/[0-9]+/job/[0-9]+',url)
                       for url in item['evidence_urls'])):
            raise ValueError('Invalid reviewed market-data quarantine')
        seen.add(item['id'])
    return value['quarantines']


def active(ticker,on_date,*,registry=None):
    day=date.fromisoformat(str(on_date)[:10]).isoformat()
    return [item for item in (entries() if registry is None else registry)
            if item['ticker']==ticker and item['known_from']<=day
            and (item['exclude_through'] is None or day<=item['exclude_through'])]


def fingerprint(registry):
    return hashlib.sha256(json.dumps(registry,sort_keys=True,separators=(',',':')).encode()).hexdigest()
