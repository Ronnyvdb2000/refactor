"""Use the reviewed shared US subset alongside the existing Yahoo universe."""
import json
import os
from pathlib import Path
import pandas as pd
from common.shared_quotes import local_history,validate_manifest,empty_frame,policy,CONSUMERS,QuoteSnapshotExpired
from datetime import datetime,timezone
from common.provider_universe import live_symbols


def history(folder,tickers,*,period,start,end,auto_adjust,consumer,remaining):
    if consumer not in CONSUMERS:raise ValueError('Unreviewed subset consumer')
    if policy()['activation']!='limited_live_subset':raise ValueError('Daily shared subset is not enabled')
    if period!='2y' or start or end or auto_adjust is not True:
        return remaining(tickers)
    value=json.loads((Path(folder)/'manifest.json').read_bytes())
    try:
        validate_manifest(value,datetime.now(timezone.utc))
    except QuoteSnapshotExpired:
        print('::warning::Gedeeld koerspakket verlopen; bestaande providerroute wordt gebruikt.',flush=True)
        return remaining(tickers)
    if value.get('version')!=2 or set(value['requested'])!=set(live_symbols()):
        raise ValueError('Unreviewed shared subset')
    selected=[t for t in dict.fromkeys(tickers) if t in value['requested']]
    other=[t for t in tickers if t not in value['requested']]
    frames=[]
    if selected:
        shared=local_history(folder,selected,period=period,start=start,end=end,
            auto_adjust=auto_adjust,consumer=consumer)
        print(f'Shared quotes: {len(set(shared.Ticker))} reused; missing: {sorted(set(selected)&set(value["missing"]))}',flush=True)
        frames.append(shared)
    if other:frames.append(remaining(other))
    frames=[f for f in frames if not f.empty]
    if not frames:return empty_frame()
    result=pd.concat(frames,ignore_index=True).sort_values(['Ticker','Date']).reset_index(drop=True)
    result.columns.name=None
    return result


def prepared_daily(tickers,consumer,*,start=None,end=None):
    """Return consumed tickers and a bounded view of the existing 2y package.

    Declared missing tickers are consumed too; never retry/splice their rows.
    An unsupported older interval uses the original complete-provider route.
    """
    folder=os.getenv('SHARED_QUOTES_SUBSET_PATH')
    if not folder:return [],empty_frame()
    if os.getenv('SHARED_QUOTES_CONSUMER')!=consumer:
        raise ValueError('Prepared daily consumer mismatch')
    selected=[t for t in dict.fromkeys(tickers) if t in live_symbols()]
    if not selected:return [],empty_frame()
    try:
        validate_manifest(json.loads((Path(folder)/'manifest.json').read_bytes()),datetime.now(timezone.utc))
    except QuoteSnapshotExpired:
        # Consume nothing, so the caller uses its own complete provider route.
        return [],empty_frame()
    def no_provider(_):raise AssertionError('Prepared tickers must not use a provider')
    frame=history(folder,selected,period='2y',start=None,end=None,
        auto_adjust=True,consumer=consumer,remaining=no_provider)
    # history/local_history checked manifest and Parquet checksums before these bounds.
    value=json.loads((Path(folder)/'manifest.json').read_bytes())
    from common.provider_quotes import history_start
    lower=pd.Timestamp(start) if start else pd.Timestamp(history_start(pd.Timestamp(value['cutoff']).date()))
    upper=pd.Timestamp(end) if end else None
    if lower.tzinfo is not None or (upper is not None and upper.tzinfo is not None):
        raise ValueError('Prepared daily range must use local calendar dates')
    if pd.isna(lower) or (upper is not None and (pd.isna(upper) or upper<=lower)):
        raise ValueError('Invalid prepared daily range')
    if lower<pd.Timestamp(history_start(pd.Timestamp(value['cutoff']).date())):
        return [],empty_frame()
    frame=frame.loc[frame.Date>=lower]
    if upper is not None:frame=frame.loc[frame.Date<upper]
    return selected,frame.reset_index(drop=True)
