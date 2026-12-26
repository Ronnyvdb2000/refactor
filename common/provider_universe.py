"""Reviewed live symbols and conservative Twelve Data credit reservations."""
from pathlib import Path
import json
import re
from botocore.exceptions import ClientError


def configuration():
    value=json.loads((Path(__file__).resolve().parents[1]/'config/provider_universe.json').read_text())
    symbols=value.get('symbols',{})
    if (value.get('version')!=1 or value.get('max_symbols')!=128 or value.get('daily_credits')!=128
            or not isinstance(symbols,dict) or not 2<=len(symbols)<=128
            or any(not re.fullmatch('[A-Z]{1,5}',t) or e not in ('NYSE','NASDAQ') for t,e in symbols.items())
            or symbols.get('AAPL')!='NASDAQ' or symbols.get('RL')!='NYSE'):
        raise ValueError('Unreviewed provider universe')
    return value


def live_symbols():return configuration()['symbols']


def reserve_credits(objects,count,day):
    from common.shared_quotes import canonical,digest
    if not 1<=count<=128:raise ValueError('Invalid free-credit reservation')
    key=f'market-data/v1/provider-bulk/credits/{day.isoformat()}.json'
    # Account for one bounded ledger per UTC day in the existing R2 byte budget.
    objects.reserve(digest(canonical({'purpose':'provider_credits','day':str(day)})),1024)
    for _ in range(5):
        try:raw,etag=objects.get(key,1024);value=json.loads(raw)
        except ClientError as error:
            if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode')!=404:raise
            value={'version':1,'day':str(day),'reserved':0};etag=None
        if (value.get('version')!=1 or value.get('day')!=str(day)
                or type(value.get('reserved')) is not int or not 0<=value['reserved']<=128):
            raise ValueError('Invalid provider credit ledger')
        if value['reserved']+count>configuration()['daily_credits']:return False
        value['reserved']+=count
        try:
            objects.put(key,canonical(value),**({'IfMatch':etag} if etag else {'IfNoneMatch':'*'}))
            return True
        except ClientError as error:
            if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode') not in (409,412):raise
    raise RuntimeError('Free credit budget concurrently changed')
