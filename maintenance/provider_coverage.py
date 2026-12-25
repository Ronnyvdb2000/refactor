"""Bounded two-year and company-definition comparison; no model publication."""
import argparse
from datetime import datetime,timedelta,timezone
import json
import math
import os
from pathlib import Path
import pandas as pd
from common.free_provider_clients import FreeClient,US_SYMBOLS
from common.provider_router import ProviderUnavailable
from common.provider_comparison import compare_history,company_coverage
from common.provider_sessions import pilot_cutoff
from common.shared_quotes import COLUMNS,Quotes,canonical,digest
from common.yahoo import stop_on_throttle,YahooRateLimited


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    started=datetime.now(timezone.utc);cutoff=pilot_cutoff(started)
    start=(pd.Timestamp(cutoff)+pd.Timedelta(days=1)-pd.DateOffset(years=2)).date()
    twelve=FreeClient('twelve_data',os.getenv('TWELVE_DATA_API_KEY',''))
    finnhub=FreeClient('finnhub',os.getenv('FINNHUB_API_KEY',''))
    report=dict(version=1,start=str(start),cutoff=str(cutoff),production_enabled=False,
        quotes={},companies={},keys_present=dict(twelve_data=bool(twelve.key),finnhub=bool(finnhub.key)))
    target=Path('provider-coverage');target.mkdir(exist_ok=True)
    raw_records={};yahoo_stopped=False;yahoo_calls=0
    try:
        for ticker in US_SYMBOLS:
            raw_records[ticker]={}
            left=None;metrics={};profile={}
            try:left=twelve.history(ticker,cutoff,start=start)
            except (ProviderUnavailable,ValueError) as error:
                report['quotes'][ticker]=dict(status=type(error).__name__)
            try:
                metrics=finnhub.fundamentals(ticker) or {}
                profile=finnhub.profile(ticker) or {}
            except (ProviderUnavailable,ValueError) as error:
                report['companies'][ticker]=dict(provider_status=type(error).__name__)
            raw_records[ticker]['finnhub_metrics']=metrics
            if left is not None:
                raw_records[ticker]['twelve_data_rows']=[dict(row,Date=str(row['Date'].date()))
                    for row in left.to_dict('records')]
            info={};right=None
            if not yahoo_stopped:
                from common.io import download_history
                import yfinance as yf
                try:
                    yahoo_calls+=1
                    right=download_history([ticker],start=str(start),end=str(cutoff+timedelta(days=1)),auto_adjust=True)
                    if not right.empty:right=right[COLUMNS].copy()
                    yahoo_calls+=1
                    with stop_on_throttle():info=yf.Ticker(ticker).info or {}
                except YahooRateLimited:yahoo_stopped=True
            if left is not None and right is not None and not right.empty:
                report['quotes'][ticker]=compare_history(left,right,ticker,cutoff,start=start)
            else:report['quotes'].setdefault(ticker,dict(status='comparison_unavailable'))
            raw_records[ticker]['finnhub_profile_currency']=profile.get('currency')
            raw_records[ticker]['finnhub_periods']=finnhub.fundamental_context.get(ticker,{})
            info_fields=('currency','financialCurrency','mostRecentQuarter','currentPrice',
                'bookValue','trailingEps','forwardEps','returnOnEquity','forwardPE',
                'marketCap','numberOfAnalystOpinions')
            raw_records[ticker]['yahoo_info']={key:(None if isinstance(info[key],float)
                and not math.isfinite(info[key]) else info[key]) for key in info_fields if key in info}
            company_status=report['companies'].get(ticker,{})
            report['companies'][ticker]=dict(company_status,**company_coverage(metrics,profile,
                finnhub.fundamental_context.get(ticker,{}),info))
            if right is not None and not right.empty:
                raw_records[ticker]['yahoo_rows']=[dict(row,Date=str(row['Date'].date()))
                    for row in right.to_dict('records')]
        from common.backtest_storage import store
        value=store();objects=Quotes(value.client,value.bucket)
        raw=canonical(dict(version=1,purpose='coverage_shadow_only',production_approved=False,
            start=str(start),cutoff=str(cutoff),retrieved_at=datetime.now(timezone.utc).isoformat(),records=raw_records))
        if len(raw)>2*1024*1024:raise ValueError('Coverage bulk exceeds budget')
        sha=digest(raw);key='market-data/v1/provider-coverage/objects/'+sha+'.json'
        objects.reserve(sha,len(raw));objects.immutable(key,raw)
        report['r2_bulk']=dict(key=key,bytes=len(raw),sha256=sha)
    finally:
        report['calls']=dict(twelve_data=twelve.calls,finnhub=finnhub.calls,yahoo_functions=yahoo_calls)
        report['http_status']=dict(twelve_data=twelve.last_status,finnhub=finnhub.last_status)
        report['yahoo_stopped']=yahoo_stopped
        (target/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
        print(json.dumps(report,allow_nan=False))


if __name__=='__main__':main()
