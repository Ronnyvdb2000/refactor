"""Read-only comparisons; numerical agreement is not a production approval."""
import math
from datetime import datetime,timezone
import numpy as np
from common.shared_quotes import validate_frame


def compare_history(left,right,ticker,cutoff,*,start=None):
    validate_frame(left,[ticker],cutoff);validate_frame(right,[ticker],cutoff)
    a=left.set_index('Date');b=right.set_index('Date');common=a.index.intersection(b.index)
    result=dict(left_rows=len(a),right_rows=len(b),overlap_rows=len(common),
        missing_from_left=[str(d.date()) for d in b.index.difference(a.index)],
        missing_from_right=[str(d.date()) for d in a.index.difference(b.index)],
        left_latest=str(a.index.max().date()),right_latest=str(b.index.max().date()),
        production_approved=False,fields={})
    if start is not None:
        from common.provider_sessions import coverage
        result['session_coverage']={
            'left':coverage(ticker,a.index,start,cutoff),
            'right':coverage(ticker,b.index,start,cutoff)}
    for field in ('Open','High','Low','Close','Volume'):
        x=a.loc[common,field].to_numpy(dtype=float);y=b.loc[common,field].to_numpy(dtype=float)
        tolerance=0 if field=='Volume' else 1e-6
        close=np.isclose(x,y,rtol=tolerance,atol=tolerance)
        result['fields'][field]=dict(compared=len(x),different=int((~close).sum()),
            max_abs_difference=float(np.max(np.abs(x-y))) if len(x) else None,
            rtol=tolerance,atol=tolerance)
    result['calculator_outputs_exact']={}
    if len(common)>=400:
        from maintenance.shared_quote_pilot import calculate
        for consumer in ('bot_00vcp','bot_00mr-eod'):
            first=left[left.Date.isin(common)].copy();second=right[right.Date.isin(common)].copy()
            result['calculator_outputs_exact'][consumer]=calculate(first,consumer)==calculate(second,consumer)
    return result


def company_coverage(metrics,profile,context,yahoo_info):
    def finite(value):return type(value) in (int,float) and math.isfinite(value)
    # Candidate labels are observations, not substitutions into the live model.
    candidates={
        'returnOnEquity':['roeTTM'],
        'bookValue':['bookValuePerShareQuarterly','bookValuePerShareAnnual'],
        'trailingEps':['epsTTM','epsInclExtraItemsTTM','epsExclExtraItemsTTM'],
        'forwardEps':['forwardEps'], 'forwardPE':['forwardPE'],
        'numberOfAnalystOpinions':['numberOfAnalystOpinions']}
    quarter=yahoo_info.get('mostRecentQuarter')
    try:quarter=datetime.fromtimestamp(quarter,timezone.utc).date().isoformat() if finite(quarter) else None
    except (ValueError,OverflowError,OSError):quarter=None
    return dict(candidate_fields={target:[name for name in names if finite(metrics.get(name))]
        for target,names in candidates.items()},
        yahoo_fields_available={target:finite(yahoo_info.get(target)) for target in candidates},
        finnhub_quote_currency=profile.get('currency'),
        yahoo_quote_currency=yahoo_info.get('currency'),
        yahoo_financial_currency=yahoo_info.get('financialCurrency'),
        finnhub_financial_currency_verified=False,
        finnhub_series_latest_periods=context.get('series_latest_periods',{}),
        yahoo_most_recent_quarter=quarter,
        missing_or_unreviewed=[target for target,names in candidates.items()
            if not any(finite(metrics.get(name)) for name in names)],
        production_approved=False)
