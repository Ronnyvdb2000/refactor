"""Classify explicitly missing provider quotes without inventing paper inputs."""
import json
from functools import wraps


def optional_quotes(provider):
    @wraps(provider)
    def fetch(ticker,start,end):
        from yfinance.exceptions import YFPricesMissingError
        try:
            return provider(ticker,start,end)
        except YFPricesMissingError:
            # Missing instruments remain missing in the frozen engine. Never
            # catch throttling, transport, protocol, database or storage errors.
            print(json.dumps(dict(status='missing_paper_quotes',ticker=str(ticker)),ensure_ascii=True),flush=True)
            return None,None
    return fetch
