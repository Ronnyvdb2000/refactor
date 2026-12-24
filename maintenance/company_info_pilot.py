"""Manual bounded company-cache proof, without selections or notifications."""
import argparse
import json
import os
from common.shared_company_info import CompanyInfo


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tickers',default='AAPL,RL,ASML.AS,ABF.L')
    args=parser.parse_args()
    tickers=sorted(set(args.tickers.split(',')))
    if not 1<=len(tickers)<=10:raise ValueError('Pilot limited to ten symbols')
    if os.getenv('GITHUB_REF')!='refs/heads/main':raise ValueError('Pilot requires main')
    from common.backtest_storage import store
    import yfinance as yf
    value=store();cache=CompanyInfo(value.client,value.bucket)
    try:
        for ticker in tickers:
            cache.get(ticker,lambda t=ticker:yf.Ticker(t).info or {})
    finally:
        cache.flush()
        print(json.dumps(dict(stage='collect',metrics=cache.metrics,storage=cache.storage.metrics)))
    verify=CompanyInfo(value.client,value.bucket)
    for ticker in tickers:
        verify.get(ticker,lambda:(_ for _ in ()).throw(RuntimeError('Cache miss on verification')))
    print(json.dumps(dict(stage='verify',metrics=verify.metrics,storage=verify.storage.metrics)))


if __name__=='__main__':main()
