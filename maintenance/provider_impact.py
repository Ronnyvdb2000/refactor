"""Replay pinned private evidence: one bounded R2 read, zero provider requests."""
import argparse
from datetime import date
import json
from pathlib import Path
import pandas as pd
from common.shared_quotes import COLUMNS,Quotes,digest
from common.provider_impact import impact

SHA='4694e93fbd24ec51dc18ddcdb876019289f6b0a50385b1cfd702a53cd685667d'
KEY='market-data/v1/provider-coverage/objects/'+SHA+'.json'


def replay(raw):
    if len(raw)>2*1024*1024 or digest(raw)!=SHA:raise ValueError('Unexpected provider evidence')
    value=json.loads(raw)
    if (value.get('version')!=1 or value.get('purpose')!='coverage_shadow_only'
            or value.get('production_approved') is not False
            or value.get('start')!='2024-12-25' or value.get('cutoff')!='2026-12-24'
            or set(value.get('records',{}))!={'AAPL','RL'}):
        raise ValueError('Unreviewed provider evidence schema')
    report=dict(version=1,evidence_sha256=SHA,production_enabled=False,
        provider_requests=0,comparison='same_session_walk_forward',tickers={})
    for ticker,record in value['records'].items():
        frames=[]
        for source in ('twelve_data_rows','yahoo_rows'):
            frame=pd.DataFrame(record[source])[COLUMNS]
            frame['Date']=pd.to_datetime(frame.Date,errors='raise')
            if set(frame.Ticker)!={ticker}:raise ValueError('Evidence ticker mismatch')
            if not 400<=len(frame)<=600:raise ValueError('Evidence row bound')
            frames.append(frame)
        report['tickers'][ticker]=impact(*frames,ticker,date.fromisoformat(value['cutoff']))
    return report


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    from common.backtest_storage import store
    value=store();objects=Quotes(value.client,value.bucket)
    raw,_=objects.get(KEY,2*1024*1024)
    report=replay(raw);report['storage']=objects.metrics
    target=Path('provider-impact');target.mkdir(exist_ok=True)
    (target/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps(report,allow_nan=False))


if __name__=='__main__':main()
