"""Bounded free-tier readers. No paid endpoints, key rotation or automatic retries."""
import time
from datetime import datetime,timezone
import requests
from common.provider_router import ProviderUnavailable

US_SYMBOLS={'AAPL':'NASDAQ','RL':'NYSE'}


class FreeClient:
    def __init__(self,provider,key,*,session=None,clock=time.monotonic,pause=time.sleep,limit=4,symbols=None,request_day=None):
        if provider not in ('finnhub','twelve_data'):raise ValueError('Unknown free provider')
        if symbols is None:
            if not 1<=limit<=4:raise ValueError('Pilot call budget exceeds four')
            self.symbols=US_SYMBOLS
        else:
            from common.provider_universe import live_symbols
            if (provider!='twelve_data' or not isinstance(symbols,dict) or not symbols or not set(symbols.items())<=set(live_symbols().items())
                    or not 1<=limit<=len(symbols)<=128):raise ValueError('Unreviewed live request budget')
            self.symbols=dict(symbols)
        self.request_day=request_day
        self.provider,self.key=provider,key
        self.session=session or requests.Session();self.clock,self.pause=clock,pause
        self.limit=limit;self.calls=0;self.last=None;self.stopped=False;self.last_status=None;self.quote_coverage={};self.fundamental_context={}

    def get(self,path,params):
        if not self.key or self.stopped or self.calls>=self.limit:
            raise ProviderUnavailable('Provider missing, stopped or pilot budget exhausted')
        interval=8.1 if self.provider=='twelve_data' else 1.1
        if self.last is not None:self.pause(max(0,interval-(self.clock()-self.last)))
        if self.request_day is not None and datetime.now(timezone.utc).date()!=self.request_day:
            self.stopped=True
            raise ProviderUnavailable('Live credit day changed')
        base='https://api.twelvedata.com' if self.provider=='twelve_data' else 'https://finnhub.io/api/v1'
        headers=({'Authorization':'apikey '+self.key} if self.provider=='twelve_data'
                 else {'X-Finnhub-Token':self.key})
        self.calls+=1;self.last=self.clock()
        try:response=self.session.get(base+path,params=params,headers=headers,timeout=20)
        except requests.RequestException:
            self.stopped=True;raise ProviderUnavailable('Provider transport unavailable') from None
        self.last_status=response.status_code
        if response.status_code in (401,403,429) or response.status_code>=500:
            self.stopped=True;raise ProviderUnavailable('Provider access/quota/service unavailable')
        if response.status_code==400:return None
        if response.status_code!=200:
            self.stopped=True;raise ProviderUnavailable('Unexpected provider HTTP status')
        try:body=response.json()
        except ValueError:raise ValueError('Invalid provider JSON') from None
        if not isinstance(body,dict):raise ValueError('Invalid provider envelope')
        if body.get('status')=='error' or body.get('error'):
            if body.get('code') in (401,403,429):
                self.last_status=body['code']
                self.stopped=True;raise ProviderUnavailable('Provider API access/quota unavailable')
            return None
        return body

    def fundamentals(self,ticker):
        if self.provider!='finnhub':raise ValueError('Not a fundamentals provider')
        if ticker not in self.symbols:return None
        body=self.get('/stock/metric',{'symbol':ticker,'metric':'all'})
        if body is None:return None
        if body.get('symbol')!=ticker or not isinstance(body.get('metric'),dict):
            raise ValueError('Fundamentals identity/schema mismatch')
        periods={}
        series=body.get('series',{})
        if isinstance(series,dict):
            for frequency in ('annual','quarterly'):
                group=series.get(frequency,{})
                if not isinstance(group,dict):continue
                for field,values in group.items():
                    if not str(field).lower().startswith(('roe','eps','bookvalue')) or not isinstance(values,list):continue
                    dates=[v.get('period') for v in values if isinstance(v,dict)
                           and isinstance(v.get('period'),str) and len(v['period'])==10]
                    if dates:periods[frequency+':'+field]=max(dates)
        self.fundamental_context[ticker]=dict(series_latest_periods=periods)
        # Return raw metrics only. They are NOT a normalized complete Hoogland package.
        return body['metric']

    def profile(self,ticker):
        if self.provider!='finnhub':raise ValueError('Not a fundamentals provider')
        if ticker not in self.symbols:return None
        body=self.get('/stock/profile2',{'symbol':ticker})
        if not body:return None
        if body.get('ticker')!=ticker:raise ValueError('Company profile identity mismatch')
        return body

    def history(self,ticker,cutoff,*,start=None):
        if self.provider!='twelve_data':raise ValueError('Not a history provider')
        if ticker not in self.symbols:return None
        params=dict(symbol=ticker,exchange=self.symbols[ticker],interval='1day',
            outputsize=600 if start is not None else 10,end_date=str(cutoff),order='asc',adjust='all')
        if start is not None:
            if start>cutoff:raise ValueError('Invalid history window')
            params['start_date']=str(start)
        body=self.get('/time_series',params)
        if body is None:return None
        meta=body.get('meta',{})
        self.quote_coverage[ticker]=dict(
            symbol_matches=meta.get('symbol')==ticker,
            exchange_matches=meta.get('exchange')==self.symbols[ticker],
            currency_matches=meta.get('currency')=='USD',
            interval_matches=meta.get('interval')=='1day')
        if (meta.get('symbol')!=ticker or meta.get('currency')!='USD'
                or meta.get('interval')!='1day' or meta.get('exchange')!=self.symbols[ticker]):
            raise ValueError('Quote identity/exchange/currency mismatch')
        import pandas as pd
        rows=[]
        for row in body.get('values',[]):
            try:
                rows.append(dict(Date=pd.Timestamp(row['datetime']),Ticker=ticker,
                    **{target:float(row[source]) for source,target in
                       [('open','Open'),('high','High'),('low','Low'),('close','Close'),('volume','Volume')]}))
            except (KeyError,TypeError,ValueError):raise ValueError('Invalid quote record') from None
        if not rows:return None
        frame=pd.DataFrame(rows).sort_values('Date').reset_index(drop=True)
        from common.shared_quotes import COLUMNS,validate_frame
        frame=frame[COLUMNS]
        self.quote_coverage[ticker].update(rows=len(frame),
            first=str(frame.Date.min().date()),last=str(frame.Date.max().date()))
        validate_frame(frame,[ticker],cutoff)
        return frame
