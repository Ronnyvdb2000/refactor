"""Collect complete two-year free-first US packages into the shared quote layer."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import pandas as pd
from common.free_provider_clients import FreeClient
from common.provider_sessions import pilot_cutoff
from common.provider_universe import live_symbols,reserve_credits
from common.provider_quotes import collect
from common.shared_quotes import canonical,digest,local_history,empty_frame,policy,QUOTE_ONLY_CONSUMERS
from maintenance.shared_quote_pilot import storage,calculate


def main(*,parse_args=True,allow_empty=False):
    if parse_args:argparse.ArgumentParser(description=__doc__).parse_args()
    if os.getenv('GITHUB_REF')!='refs/heads/main':raise ValueError('Main branch required')
    started=datetime.now(timezone.utc);cutoff=pilot_cutoff(started)
    symbols=live_symbols();objects=storage()
    credit_reserved=reserve_credits(objects,len(symbols),started.date())
    client=FreeClient('twelve_data',os.getenv('TWELVE_DATA_API_KEY','') if credit_reserved else '',
        limit=len(symbols),symbols=symbols,request_day=started.date())
    result,yahoo_calls=collect(list(symbols),cutoff,client)
    target=Path('provider-bulk');target.mkdir(exist_ok=True)
    report=dict(version=1,free_freshness_guard_triggered=result.get('free_freshness_guard_triggered',False),credit_reserved=credit_reserved,requested=len(symbols),cutoff=str(cutoff),daily_bots_enabled=False,complete=result['complete'],
        missing=result['missing'],attempts=result['attempts'],disabled_providers=result['disabled_providers'],
        calls=dict(twelve_data=client.calls,yahoo_functions=len(yahoo_calls)),
        sources={ticker:item['provider'] for ticker,item in result['accepted'].items()})
    try:
        if not result['accepted'] and not allow_empty:
            report['publication']='no_valid_tickers'
            raise ValueError('No valid provider histories; nothing published')
        frame=(pd.concat([item['package'] for item in result['accepted'].values()],ignore_index=True) if result['accepted'] else empty_frame())
        from maintenance.project_r2_combi import identity
        key,metrics=objects.publish(frame,list(symbols),cutoff=cutoff,
            started_at=started.isoformat(),completed_at=datetime.now(timezone.utc).isoformat(),
            identity=identity(),universe_hash=digest(canonical(dict(tickers=sorted(symbols),routing_policy='free_first_us_v1'))),
            provider_sources=report['sources'],rejected={t:'all_sources_missing_or_rejected' for t in result['missing']})
        report.update(manifest_key=key,publication='complete' if result['complete'] else 'explicit_partial',write=metrics)
        fetched,manifest,reads=objects.fetch(key,target/'materialized')
        pd.testing.assert_frame_equal(frame.sort_values(['Ticker','Date']).reset_index(drop=True),fetched,check_exact=True)
        verified={}
        for consumer in policy()['enabled_consumers']:
            shared=local_history(target/'materialized',list(result['accepted']),period='2y',start=None,end=None,
                auto_adjust=True,consumer=consumer)
            verified[consumer]=calculate(shared,consumer)==calculate(fetched,consumer)
        if not all(verified.values()):raise ValueError('Shared provider bulk changed calculator input')
        report.update(verified=verified,read=reads,rows=len(fetched),verification_scope={
            c:('quote_input_only' if c in QUOTE_ONLY_CONSUMERS else 'calculator') for c in verified})
        # Raw prices stay in R2; the workflow artifact contains derived metadata only.
        for path in (target/'materialized').glob('*'):path.unlink()
        (target/'materialized').rmdir()
    finally:
        (target/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
        print(json.dumps(report,allow_nan=False))
    return report


if __name__=='__main__':main()
