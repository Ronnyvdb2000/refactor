"""Whole-package routing: a rejected package never fills part of another one."""
from datetime import datetime, timezone
import math


class ProviderUnavailable(Exception):
    """Quota, unsupported symbol, missing key or temporary unavailability."""


def route(tickers, providers, validate):
    """Providers are ordered (name, fetch). Fetch must enforce its own free quota."""
    names=[name for name,_ in providers]
    if len(set(names))!=len(names):raise ValueError('Duplicate provider')
    remaining=list(dict.fromkeys(tickers));accepted={};attempts=[];disabled=set()
    for name,fetch in providers:
        for ticker in list(remaining):
            if name in disabled:break
            try:
                package=fetch(ticker)
                if package is None:
                    attempts.append(dict(ticker=ticker,provider=name,status='missing'));continue
                validate(ticker,package)
            except ProviderUnavailable:
                # Stop this provider for the entire batch; never rotate keys or retry quota failures.
                disabled.add(name)
                attempts.append(dict(ticker=ticker,provider=name,status='unavailable'));break
            except ValueError as error:
                safe_reasons={'Quote identity/exchange/currency mismatch','Invalid quote record',
                    'Cutoff coverage unavailable','Quote session coverage unavailable','Invalid quote columns/row limit','Unexpected quote schema',
                    'Invalid quote sessions/tickers/duplicates','Missing/nonfinite quote values',
                    'Invalid OHLC/volume','Quote history exceeds requested window'}
                reason=str(error) if str(error) in safe_reasons else 'invalid_package'
                attempts.append(dict(ticker=ticker,provider=name,status='rejected',reason=reason));continue
            accepted[ticker]=dict(provider=name,package=package)
            remaining.remove(ticker)
            attempts.append(dict(ticker=ticker,provider=name,status='accepted'))
    return dict(accepted=accepted,missing=remaining,attempts=attempts,
                complete=not remaining,disabled_providers=sorted(disabled))


def validate_company(ticker,package,*,now=None):
    """Strict complete Hoogland package; no invented estimates or currency conversion."""
    now=now or datetime.now(timezone.utc)
    if not isinstance(package,dict) or package.get('ticker')!=ticker:
        raise ValueError('Company identity mismatch')
    if not isinstance(package.get('retrieved_at'),str) or not isinstance(package.get('info'),dict):
        raise ValueError('Missing company envelope')
    observed=datetime.fromisoformat(package['retrieved_at'].replace('Z','+00:00'))
    if observed.tzinfo is None or not 0<=(now-observed).total_seconds()<=3600:
        raise ValueError('Company package outside freshness window')
    if package.get('definition_policy')!='hoogland_v1_reviewed':
        raise ValueError('Unreviewed provider definitions')
    info=package['info']
    for key in ('currentPrice','regularMarketTime','bookValue','trailingEps','forwardEps',
                'returnOnEquity','forwardPE','marketCap','numberOfAnalystOpinions'):
        value=info.get(key)
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
            raise ValueError('Incomplete company package')
    if (info['currentPrice']<=0 or info['marketCap']<=0
            or not 0<=now.timestamp()-info['regularMarketTime']<=7*86400
            or not isinstance(info.get('currency'),str) or not info['currency']
            or info.get('financialCurrency')!=info['currency']
            or info['currency'] in ('GBp','GBX','ZAc','ILA')
            or info['numberOfAnalystOpinions']<0
            or int(info['numberOfAnalystOpinions'])!=info['numberOfAnalystOpinions']):
        raise ValueError('Incompatible company units or values')
