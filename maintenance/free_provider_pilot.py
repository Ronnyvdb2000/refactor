"""Free key/coverage proof and shadow route; never publish model inputs."""
from datetime import datetime,timedelta,timezone
import argparse
import json
import os
from pathlib import Path
from common.free_provider_clients import FreeClient,US_SYMBOLS
from common.provider_router import route,ProviderUnavailable
from common.provider_sessions import pilot_cutoff


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    now=datetime.now(timezone.utc);cutoff=pilot_cutoff(now)
    symbols=list(US_SYMBOLS)
    twelve=FreeClient('twelve_data',os.getenv('TWELVE_DATA_API_KEY',''))
    finnhub=FreeClient('finnhub',os.getenv('FINNHUB_API_KEY',''))
    diagnostics={'version':1,'cutoff':str(cutoff),'keys_present':{
        'twelve_data':bool(twelve.key),'finnhub':bool(finnhub.key)},'fundamentals':[],
        'production_enabled':False,'mode':'read_only_shadow'}
    raw_fundamentals={}
    yahoo_coverage={}
    target=Path('provider-pilot');target.mkdir(exist_ok=True)
    try:
        for ticker in symbols:
            try:metrics=finnhub.fundamentals(ticker)
            except ProviderUnavailable:
                diagnostics['fundamentals'].append(dict(ticker=ticker,status='unavailable'));break
            except ValueError:
                diagnostics['fundamentals'].append(dict(ticker=ticker,status='rejected'));continue
            if metrics:raw_fundamentals[ticker]=metrics
            diagnostics['fundamentals'].append(dict(ticker=ticker,
                status='available' if metrics else 'missing',metric_count=len(metrics or {}),
                hoogland_package_approved=False))
        def yahoo(ticker):
            from common.io import download_history
            from common.yahoo import YahooRateLimited
            try:
                frame=download_history([ticker],start=str(cutoff-timedelta(days=20)),
                    end=str(cutoff+timedelta(days=1)),auto_adjust=True)
            except YahooRateLimited:
                raise ProviderUnavailable('Yahoo throttle') from None
            if frame.empty:return None
            from common.shared_quotes import COLUMNS
            frame=frame[COLUMNS].copy()
            yahoo_coverage[ticker]=dict(rows=len(frame),first=str(frame.Date.min().date()),
                last=str(frame.Date.max().date()))
            return frame
        def no_free_history(ticker):
            # Finnhub free historical OHLC is not approved; do not call a paid endpoint.
            return None
        def validate(ticker,frame):
            from common.shared_quotes import validate_frame
            validate_frame(frame,[ticker],cutoff)
            if frame.empty or frame.Date.max().date()!=cutoff:
                raise ValueError('Cutoff coverage unavailable')
        result=route(symbols,[('twelve_data_free',lambda t:twelve.history(t,cutoff)),
            ('yahoo',yahoo),('finnhub_free_history_unavailable',no_free_history)],validate)
        diagnostics.update(complete=result['complete'],missing=result['missing'],
            attempts=result['attempts'],disabled_providers=result['disabled_providers'],
            accepted={ticker:dict(provider=value['provider'],rows=len(value['package']),
                latest=str(value['package'].Date.max().date())) for ticker,value in result['accepted'].items()})
        # Private shadow bulk only: never a consumer-ready two-year manifest.
        from common.backtest_storage import store
        from common.shared_quotes import Quotes,canonical,digest
        value=store();objects=Quotes(value.client,value.bucket)
        records={ticker:dict(provider=item['provider'],
            rows=[{**row,'Date':str(row['Date'].date())} for row in item['package'].to_dict('records')])
            for ticker,item in result['accepted'].items()}
        raw=canonical(dict(version=1,purpose='shadow_only',production_approved=False,
            started_at=now.isoformat(),retrieved_at=datetime.now(timezone.utc).isoformat(),
            cutoff=str(cutoff),quotes=records,
            finnhub_unreviewed_fundamentals=raw_fundamentals))
        if len(raw)>2*1024*1024:raise ValueError('Provider pilot bulk exceeds storage bound')
        sha=digest(raw);key='market-data/v1/provider-pilot/objects/'+sha+'.json'
        objects.reserve(sha,len(raw));objects.immutable(key,raw)
        diagnostics['r2_shadow_bulk']=dict(key=key,sha256=sha,bytes=len(raw),
            storage=objects.metrics,production_approved=False)
        # This small route demonstrates control flow, not two-year history equivalence.
    finally:
        diagnostics['quote_coverage']={'twelve_data':getattr(twelve,'quote_coverage',{}),'yahoo':yahoo_coverage}
        diagnostics['calls']={'twelve_data':twelve.calls,'finnhub':finnhub.calls}
        diagnostics['last_http_status']={'twelve_data':twelve.last_status,'finnhub':finnhub.last_status}
        (target/'report.json').write_text(json.dumps(diagnostics,indent=2)+'\n')
        print(json.dumps(diagnostics))


if __name__=='__main__':main()
