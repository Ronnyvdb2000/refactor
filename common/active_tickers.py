"""Current scan eligibility, separate from raw/historical ticker universes."""
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
import json
from common.corporate_events import events, exclusions, policy_hash
from common import market_data_quality as quality

_HISTORICAL = ContextVar('historical_ticker_universe', default=False)


def filter_active_tickers(tickers, *, on_date=None, source='scan'):
    """Preserve order; apply dated corporate and reviewed data-quality exclusions."""
    day = on_date or datetime.now(timezone.utc).date()
    known = {event['ticker'] for event in events()}
    reviewed=quality.entries()
    accepted, rejected = [], []
    for ticker in tickers:
        reasons = exclusions(ticker, day) if ticker in known else []
        quarantine=quality.active(ticker,day,registry=reviewed)
        if reasons or quarantine:
            row=dict(ticker=ticker,event_ids=[event['id'] for event in reasons])
            if quarantine:row['quality_ids']=[item['id'] for item in quarantine]
            rejected.append(row)
        else:
            accepted.append(ticker)
    if rejected:
        print(json.dumps(dict(status='active_tickers_excluded', source=str(source),
                              as_of=str(day), policy_hash=policy_hash(),
                              quality_policy_hash=quality.fingerprint(reviewed),excluded=rejected)), flush=True)
    return accepted


def historical_ticker_lists(function):
    """Legacy backtests retain the raw universe, including through helper calls."""
    @wraps(function)
    def historical(*args, **kwargs):
        token = _HISTORICAL.set(True)
        try:
            return function(*args, **kwargs)
        finally:
            _HISTORICAL.reset(token)
    return historical


def historical_lists_enabled():
    return _HISTORICAL.get()
