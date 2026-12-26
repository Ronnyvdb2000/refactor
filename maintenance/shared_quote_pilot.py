"""Quote pilot: collect once and verify R2 inputs with explicit per-consumer scope."""
import argparse
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time

import pandas as pd

from common.shared_quotes import Quotes, COLUMNS, canonical, digest, validate_frame, value_issues, CONSUMERS, QUOTE_ONLY_CONSUMERS


def storage():
    from common.backtest_storage import store
    value=store()
    return Quotes(value.client,value.bucket)


def collect(limit):
    from common.io import bouw_bestandslijst,load_active_tickers_from_file,download_history
    from common.corporate_events import policy_hash
    from maintenance.project_r2_combi import identity
    if os.getenv('GITHUB_REF')!='refs/heads/main':raise ValueError('Pilot publication requires main')
    if limit not in (0,50,200):raise ValueError('Invalid pilot universe size')
    started=datetime.now(timezone.utc);timer=time.monotonic()
    universe=sorted({t for p in bouw_bestandslijst() for t in load_active_tickers_from_file(p)})
    requested=universe[:limit] if limit else universe
    if not requested:raise ValueError('No quote universe')
    cutoff=started.date()-timedelta(days=1)
    start=(pd.Timestamp(cutoff)+pd.Timedelta(days=1)-pd.DateOffset(years=2)).date().isoformat()
    end=(cutoff+timedelta(days=1)).isoformat()
    raw=download_history(requested,start=start,end=end,auto_adjust=True,request_timeout=20)
    if raw.empty:raise ValueError('Empty provider collection')
    # Quarantine the whole ticker: never replace a bad last observation by an older row.
    raw=raw[COLUMNS].copy().sort_values(['Ticker','Date']).reset_index(drop=True)
    valid=[];rejected={}
    for ticker,group in raw.groupby('Ticker'):
        try:validate_frame(group,[ticker],cutoff)
        except ValueError as error:
            bad,_=value_issues(group)
            samples=group.loc[bad].head(5)
            if samples.empty:samples=group.head(5)
            rejected[ticker]=dict(reason=str(error),removed_rows=len(group),
                samples=[{k:str(v) for k,v in row.items()} for row in samples.to_dict('records')])
        else:valid.append(group)
    target=Path('quote-pilot');target.mkdir(exist_ok=True)
    diagnostics=dict(requested=requested,rejected=rejected,
        rule='whole_ticker_quarantine_no_older_row_fallback',cutoff=str(cutoff),
        rounding_rows=int(value_issues(raw)[1].sum()),value_policy='float64_8ulp_v1')
    (target/'collection_diagnostics.json').write_bytes(canonical(diagnostics))
    if not valid:raise ValueError('All collected tickers failed quote quality; see diagnostics')
    frame=pd.concat(valid,ignore_index=True)
    completed=datetime.now(timezone.utc)
    objects=storage()
    key,metrics=objects.publish(frame,requested,cutoff=cutoff,
        started_at=started.isoformat(),completed_at=completed.isoformat(),identity=identity(),
        universe_hash=digest(canonical(dict(tickers=requested,corporate_policy=policy_hash()))),
        rejected=rejected)
    target=Path('quote-pilot');target.mkdir(exist_ok=True)
    frame.to_parquet(target/'baseline.parquet',index=False,compression='zstd')
    report=dict(manifest_key=key,mode='shadow_only',provider_ticker_demands=len(requested),
        provider_http_requests=None,rejected=rejected,collection_seconds=round(time.monotonic()-timer,3),r2=metrics)
    (target/'collection.json').write_bytes(canonical(report))
    with open(os.environ['GITHUB_OUTPUT'],'a') as output:output.write('manifest_key='+key+'\n')
    print(json.dumps(report))


def calculate(frame,consumer):
    from maintenance.source_bot import encode
    results={}
    if consumer=='bot_00vcp':
        from strats.bot_00vcp import clean_history,analyse_ticker
        for ticker,group in frame.groupby('Ticker'):
            value=analyse_ticker(ticker,clean_history(group))
            results[ticker]=encode(asdict(value)) if value is not None else None
    elif consumer=='bot_00mr-eod':
        from strats.bot_00mr import clean_prices,add_eod_indicators,generate_mr_signals
        for ticker,group in frame.groupby('Ticker'):
            entries,exits=generate_mr_signals(add_eod_indicators(clean_prices(group)),'')
            results[ticker]=encode(dict(entries=[asdict(x) for x in entries],exits=[asdict(x) for x in exits]))
    elif consumer=='bot_00db':
        from strats.bot_00db import analyse_ticker
        for ticker,group in frame.groupby('Ticker'):
            value=analyse_ticker(ticker,group)
            results[ticker]=encode(asdict(value)) if value is not None else None
    elif consumer=='bot_00supervar-na':
        import numpy as np
        from strats.bot_00supervar import prepare_universe,add_indicators,compute_rs_ratings,analyse_ticker
        data,skipped=prepare_universe(frame,sorted(set(frame.Ticker)))
        results={'skipped':skipped,'signals':{}}
        if not data.empty:
            data=add_indicators(data,compute_rs_ratings(data))
            last=data.sort_values('Date').groupby('Ticker').tail(1)
            volumes=last['VolPct'].replace([np.inf,-np.inf],np.nan).dropna()
            if not volumes.empty:
                threshold=float(volumes.median())
                for ticker,group in data.groupby('Ticker'):
                    value=analyse_ticker(ticker,group,threshold)
                    results['signals'][ticker]=encode(asdict(value)) if value is not None else None
    elif consumer=='bot_00xxxV2':
        from strats.bot_00xxxV2 import clean_history,add_indicators,generate_signals_for_day,today_str
        today=pd.Timestamp(today_str())
        for ticker,group in frame.groupby('Ticker'):
            data=clean_history(group)
            if not data.empty:data=data.loc[data.Date<today]
            results[ticker]=[]
            if len(data)>=200 and (today-data.Date.iloc[-1]).days<=7:
                enriched=add_indicators(data)
                for signal in generate_signals_for_day(enriched,enriched.Date.iloc[-1].date()):
                    row=asdict(signal);row['date']=signal.date.isoformat()
                    results[ticker].append(encode(row))
    elif consumer=='bot_00ms':
        from strats.bot_00ms import add_indicators,compute_rs_ratings,analyse_ticker
        if not frame.empty:
            data=add_indicators(frame,compute_rs_ratings(frame))
            for ticker,group in data.groupby('Ticker'):
                value=analyse_ticker(ticker,group)
                results[ticker]=encode(asdict(value)) if value is not None else None
    elif consumer=='bot_01cointegr':
        from strats.bot_01cointegr import prepare_prices,selecteer_gecointegreerde_paren
        prices,issues=prepare_prices(frame,sorted(set(frame.Ticker)))
        signals=selecteer_gecointegreerde_paren(list(prices.columns),prices)
        results=encode(dict(issues=issues,signals=[asdict(s) for s in signals]))
    elif consumer=='bot_01marktsent':
        from strats.bot_01marktsent import prepare_history,analyse_ticker,DataUnavailable
        results={'scope':'technical_only','issues':{},'signals':{}}
        for ticker,group in frame.groupby('Ticker'):
            try:
                value=analyse_ticker(ticker,prepare_history(group),met_sentiment=False)
            except DataUnavailable as error:results['issues'][ticker]=str(error)
            else:results['signals'][ticker]=encode(asdict(value)) if value is not None else None
    elif consumer=='bot_01beurssign':
        from strats.bot_01beurssign import prepare_history,analyse_prepared_history,MODUS_CFG,today_str,DataUnavailable
        begin=pd.Timestamp(today_str())-pd.DateOffset(months=6)
        results={'scope':'technical_only','signals':{},'issues':{}}
        for ticker,group in frame.groupby('Ticker'):
            raw=group.loc[group.Date>=begin].drop(columns='Ticker').set_index('Date')
            try:value=analyse_prepared_history(ticker,prepare_history(raw),MODUS_CFG['live'],False)
            except DataUnavailable as error:results['issues'][ticker]=str(error)
            else:results['signals'][ticker]=encode(asdict(value))
    elif consumer=='bot_01volhunter':
        from strats.bot_01volhunter import prepare_history,evaluate_history,today_str,DataUnavailable
        begin=pd.Timestamp(today_str())-pd.DateOffset(months=8)
        results={'signals':{},'issues':{}}
        for ticker,group in frame.groupby('Ticker'):
            try:
                high_atr,value=evaluate_history(ticker,prepare_history(group.loc[group.Date>=begin]))
            except DataUnavailable as error:results['issues'][ticker]=str(error)
            else:results['signals'][ticker]=encode(dict(high_atr=bool(high_atr),signal=asdict(value) if value else None))
    elif consumer=='bot_00oshaughnessy':
        from strats.bot_00oshaughnessy import momentum_from_history,OSHAUGHNESSY_CFG
        results={'scope':'momentum_only','values':{}}
        for ticker,group in frame.groupby('Ticker'):
            results['values'][ticker]=encode(momentum_from_history(group.set_index('Date'),OSHAUGHNESSY_CFG['momentum_maanden']))
    elif consumer in QUOTE_ONLY_CONSUMERS:
        # Fundamentals are not present in the shared quote package. Compare the
        # complete price input without manufacturing company or revenue fields.
        values=frame[COLUMNS].copy()
        values['Date']=values.Date.dt.strftime('%Y-%m-%d')
        results=dict(scope='quote_input_only',rows=len(values),
            sha256=digest(canonical(values.to_dict('records'))))
    else:raise ValueError('Unsupported quote pilot consumer')
    return canonical(results)



DIRECT_DAILY_CONSUMERS=('bot_01beurssign','bot_01volhunter','bot_00oshaughnessy')


def calculate_prepared(tickers,consumer):
    """Exercise native live price adapters, with every Yahoo request forbidden."""
    from unittest.mock import patch
    from maintenance.source_bot import encode
    def forbidden(*args,**kwargs):raise AssertionError('Prepared daily proof requested Yahoo')
    with patch('yfinance.download',side_effect=forbidden),patch('yfinance.Ticker',side_effect=forbidden):
        if consumer=='bot_01beurssign':
            from strats.bot_01beurssign import analyse_ticker,MODUS_CFG,DataUnavailable
            result={'scope':'technical_only','signals':{},'issues':{}}
            for ticker in tickers:
                try:value=analyse_ticker(ticker,MODUS_CFG['live'],False)
                except DataUnavailable as error:result['issues'][ticker]=str(error)
                else:result['signals'][ticker]=encode(asdict(value))
        elif consumer=='bot_01volhunter':
            from strats.bot_01volhunter import download_batch,evaluate_history,DataUnavailable
            issues=[];histories=download_batch(tickers,issues=issues)
            result={'signals':{},'issues':{}}
            for issue in issues:
                ticker,separator,reason=issue.partition(': gedeelde koersdata ')
                if not separator or ticker not in tickers:raise ValueError('Unexpected prepared daily issue')
                result['issues'][ticker]=reason
            for ticker,history in histories.items():
                try:high_atr,value=evaluate_history(ticker,history)
                except DataUnavailable as error:result['issues'][ticker]=str(error)
                else:result['signals'][ticker]=encode(dict(high_atr=bool(high_atr),signal=asdict(value) if value else None))
        elif consumer=='bot_00oshaughnessy':
            from strats.bot_00oshaughnessy import bereken_momentum_pct,OSHAUGHNESSY_CFG
            result={'scope':'momentum_only','values':{t:encode(bereken_momentum_pct(t,OSHAUGHNESSY_CFG['momentum_maanden'])) for t in tickers}}
        else:raise ValueError('Unsupported native daily adapter')
    return canonical(result)

def verify(key,consumer):
    timer=time.monotonic();objects=storage()
    fetched,value,metrics=objects.fetch(key,'quote-local')
    baseline=pd.read_parquet('quote-pilot/baseline.parquet')
    baseline=baseline.sort_values(['Ticker','Date']).reset_index(drop=True)
    pd.testing.assert_frame_equal(baseline,fetched,check_exact=True)
    # Exercise the actual common history-reader hook, with Yahoo forbidden.
    from unittest.mock import patch
    from common.io import download_history
    import yfinance as yf
    with patch.dict(os.environ,SHARED_QUOTES_PATH='quote-local',SHARED_QUOTES_CONSUMER=consumer):
        with patch.object(yf,'download',side_effect=AssertionError('No provider access in quote reader')):
            shared=download_history(value['requested'],period='2y',auto_adjust=True)
    direct=calculate(baseline,consumer);cached=calculate(shared,consumer)
    if direct!=cached:raise ValueError('Quote pilot calculation results differ')
    report=dict(mode='shadow_only',consumer=consumer,manifest_key=key,
        frame_equal=True,calculations_equal=True,calculation_digest=digest(cached),
        snapshot_quality=value['quality'],missing=value['missing'],stale=value['stale'],
        rejected=value.get('rejected',{}),rounding_rows=value.get('rounding_rows',0),
        r2=metrics,verify_seconds=round(time.monotonic()-timer,3),
        limitations='Roundtrip equivalence on one collection, not an independent provider comparison or live selection release')
    Path('quote-pilot').mkdir(exist_ok=True)
    Path('quote-pilot/verification-'+consumer+'.json').write_bytes(canonical(report))
    print(json.dumps(report))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('collect');p.add_argument('--limit',type=int,default=50)
    p=sub.add_parser('verify');p.add_argument('--manifest-key',required=True)
    p.add_argument('--consumer',choices=CONSUMERS,required=True)
    args=parser.parse_args()
    if args.command=='collect':collect(args.limit)
    else:verify(args.manifest_key,args.consumer)


if __name__=='__main__':main()
