"""Bounded free-first US history collection; whole-source packages per ticker."""
from datetime import timedelta
import pandas as pd
from common.provider_universe import live_symbols
from common.provider_router import route,ProviderUnavailable
from common.provider_sessions import coverage,last_session
from common.shared_quotes import COLUMNS,validate_frame


def history_start(cutoff):
    return (pd.Timestamp(cutoff)+pd.Timedelta(days=1)-pd.DateOffset(years=2)).date()


def validate_history(ticker,frame,cutoff):
    cutoff=pd.Timestamp(cutoff).date()
    if ticker not in live_symbols():raise ValueError('Unreviewed quote exchange')
    validate_frame(frame,[ticker],cutoff)
    if frame.empty or frame.Date.max().date()!=cutoff:
        raise ValueError('Cutoff coverage unavailable')
    status=coverage(ticker,frame.Date,history_start(cutoff),cutoff)
    if last_session(ticker,cutoff)!=cutoff or status['missing_sessions'] or status['unexpected_sessions']:
        raise ValueError('Quote session coverage unavailable')


def collect(tickers,cutoff,free_client,*,yahoo_loader=None):
    tickers=list(dict.fromkeys(tickers))
    if not tickers or not set(tickers)<=set(live_symbols()):raise ValueError('Unreviewed quote universe')
    if yahoo_loader is None:
        from common.io import download_history
        yahoo_loader=download_history
    calls=[]
    def yahoo(ticker):
        from common.yahoo import YahooRateLimited
        calls.append(ticker)
        try:frame=yahoo_loader([ticker],start=str(history_start(cutoff)),
            end=str(cutoff+timedelta(days=1)),auto_adjust=True)
        except YahooRateLimited:raise ProviderUnavailable('Yahoo throttle') from None
        if frame.empty:return None
        return frame[COLUMNS].rename_axis(None,axis=1).copy()
    from common.active_tickers import filter_active_tickers
    eligible=filter_active_tickers(tickers,source='provider-universe')
    excluded=sorted(set(tickers)-set(eligible))
    # Prefer the two existing sentinels, covering NASDAQ and NYSE.
    eligible=[t for t in ('AAPL','RL') if t in eligible]+[t for t in eligible if t not in ('AAPL','RL')]
    stale_count=0;freshness_guard=False
    def free(ticker):
        nonlocal stale_count,freshness_guard
        if stale_count>=2:
            freshness_guard=True
            raise ProviderUnavailable('Conservative free-feed freshness guard')
        try:frame=free_client.history(ticker,cutoff,start=history_start(cutoff))
        except ValueError:
            stale_count=0
            raise
        stale=(frame is not None and not frame.empty and frame.Date.max().date()<cutoff)
        stale_count=stale_count+1 if stale else 0
        return frame
    result=route(eligible,[('twelve_data_free',free),
        ('yahoo',yahoo)],lambda t,f:validate_history(t,f,cutoff))
    result['free_freshness_guard_triggered']=freshness_guard
    result['missing']=sorted(set(result['missing'])|set(excluded))
    result['complete']=not result['missing']
    result['attempts'] += [dict(ticker=t,provider='active_policy',status='excluded') for t in excluded]
    return result,calls


def validate_sources(sources,present,requested):
    if (not isinstance(sources,dict) or set(sources)!=set(present)
            or not set(requested)<=set(live_symbols())
            or any(source not in ('twelve_data_free','yahoo') for source in sources.values())):
        raise ValueError('Invalid routed quote provenance')


def expected_cutoff(day,requested):
    values={last_session(t,day-timedelta(days=1)) for t in requested}
    if len(values)!=1:raise ValueError('Distinct exchange cutoffs required')
    return str(values.pop())
