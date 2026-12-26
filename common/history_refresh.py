"""Incremental single-provider history; never splice providers or hide restatements."""
from datetime import timedelta
import pandas as pd
from common.shared_quotes import COLUMNS


def refresh_history(previous,*,ticker,provider,start,cutoff,loader,validate):
    """Return validated history and measured requests; callers persist atomically.

    validate(frame, start, cutoff) must enforce identity, OHLCV and session coverage.
    start is the oldest required session boundary, not a daily rolling truncation.
    """
    if provider not in ('yahoo','stooq'):raise ValueError('Unreviewed history provider')
    start=pd.Timestamp(start).date();cutoff=pd.Timestamp(cutoff).date()
    if start>cutoff:raise ValueError('Invalid history interval')
    calls=[]
    def fetch(begin):
        calls.append({'start':str(begin),'end':str(cutoff+timedelta(days=1))})
        frame=loader(ticker,start=str(begin),end=str(cutoff+timedelta(days=1)))
        validate(frame,begin,cutoff)
        return frame[COLUMNS].sort_values('Date').reset_index(drop=True)
    if previous is None:
        return fetch(start),{'mode':'bootstrap','requests':calls,'provider':provider}
    if previous['ticker']!=ticker or previous['provider']!=provider:
        raise ValueError('History identity/provider mismatch; separate archive required')
    old=previous['frame'].copy()
    oldest=pd.Timestamp(previous['start']).date()
    last=old.Date.max().date() if not old.empty else None
    if last is None or last>cutoff:raise ValueError('Empty or future history archive')
    validate(old,oldest,last)
    begin=min(start,oldest)
    if start<oldest:
        return fetch(begin),{'mode':'extend','requests':calls,'provider':provider}
    if last==cutoff:
        return old,{'mode':'reuse','requests':calls,'provider':provider}
    overlap=max(oldest,last-timedelta(days=35))
    recent=fetch(overlap)
    left=old.loc[old.Date>=pd.Timestamp(overlap)].reset_index(drop=True)
    right=recent.loc[recent.Date<=pd.Timestamp(last)].reset_index(drop=True)
    if not left.equals(right):
        # A split, dividend or historical correction may affect every older bar.
        return fetch(begin),{'mode':'restatement','requests':calls,'provider':provider}
    combined=pd.concat([old,recent.loc[recent.Date>pd.Timestamp(last)]],ignore_index=True)
    validate(combined,oldest,cutoff)
    return combined,{'mode':'incremental','requests':calls,'provider':provider}
