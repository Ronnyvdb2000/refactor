"""Read-only free Finnhub coverage probe; no live strategy fallback."""
import argparse
import json
import os
import time
import requests

FIELDS={'roe':'roeTTM','book_value':'bookValuePerShareQuarterly','trailing_eps':'epsTTM'}


def probe(tickers,token,*,session=None,pause=time.sleep):
    if not token:raise ValueError('FINNHUB_API_KEY is required; no paid or demo substitution')
    if not 1<=len(tickers)<=10:raise ValueError('Free probe is limited to ten US symbols')
    from common.shared_company_info import symbol
    client=session or requests.Session();results=[]
    for index,ticker in enumerate(tickers):
        symbol(ticker)
        if '.' in ticker or '=' in ticker:raise ValueError('Only explicitly mapped US symbols in this probe')
        if index:pause(1.1)
        response=client.get('https://finnhub.io/api/v1/stock/metric',
            params={'symbol':ticker,'metric':'all'},headers={'X-Finnhub-Token':token},timeout=20)
        if response.status_code in (401,403,429):
            results.append(dict(ticker=ticker,status=response.status_code));break
        response.raise_for_status();body=response.json()
        metrics=body.get('metric')
        if not isinstance(metrics,dict):raise ValueError('Unexpected Finnhub response')
        results.append(dict(ticker=ticker,status='available' if metrics else 'missing',
            fields={label:metrics.get(key) is not None for label,key in FIELDS.items()},
            automatic_fallback_approved=False))
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tickers',default='RL,AAPL')
    args=parser.parse_args()
    print(json.dumps(dict(provider='finnhub_free',results=probe(args.tickers.split(','),os.getenv('FINNHUB_API_KEY','')))))


if __name__=='__main__':main()
