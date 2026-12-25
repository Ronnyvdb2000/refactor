"""Use the reviewed shared US subset alongside the existing Yahoo universe."""
import json
from pathlib import Path
import pandas as pd
from common.shared_quotes import local_history,validate_manifest,empty_frame,policy
from datetime import datetime,timezone
from common.provider_universe import live_symbols


def history(folder,tickers,*,period,start,end,auto_adjust,consumer,remaining):
    if consumer not in ('bot_00vcp','bot_00mr-eod'):raise ValueError('Unreviewed subset consumer')
    if policy()['activation']!='limited_live_subset':raise ValueError('Daily shared subset is not enabled')
    if period!='2y' or start or end or auto_adjust is not True:
        return remaining(tickers)
    value=json.loads((Path(folder)/'manifest.json').read_bytes())
    validate_manifest(value,datetime.now(timezone.utc))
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
