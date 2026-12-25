"""Replay source differences without rounding, merging or approving production data."""
import json
from collections import Counter
from common.shared_quotes import validate_frame
from maintenance.shared_quote_pilot import calculate

CONSUMERS=('bot_00vcp','bot_00mr-eod')


def projection(output,consumer,*,rules=False):
    if consumer not in CONSUMERS:raise ValueError('Unsupported impact consumer')
    if consumer=='bot_00mr-eod':
        return {ticker:{kind:sorted((s['ticker'],s['signal_date']) for s in value[kind])
            for kind in ('entries','exits')} for ticker,value in output.items()}
    result={}
    for ticker,value in output.items():
        result[ticker]=dict(selected=value is not None)
        if rules and value is not None:
            result[ticker].update({k:value[k] for k in ('score','total_score','stage2')})
            result[ticker]['vcp']={k:value['vcp'][k] for k in ('n_contracties',
                'pct_krimpt','tijd_krimpt','vol_krimpt','breakout','near_pivot')}
    return result


def changed_paths(left,right,path=''):
    if isinstance(left,dict) and isinstance(right,dict):
        for key in sorted(left.keys()|right.keys()):
            next_path=path+'.'+key if path else key
            if key not in left or key not in right:yield next_path
            else:yield from changed_paths(left[key],right[key],next_path)
    elif isinstance(left,list) and isinstance(right,list):
        if len(left)!=len(right):yield path+'.length'
        for i,(a,b) in enumerate(zip(left,right)):
            yield from changed_paths(a,b,f'{path}[{i}]')
    elif left!=right:yield path


def impact(left,right,ticker,cutoff,*,calculator=calculate):
    validate_frame(left,[ticker],cutoff);validate_frame(right,[ticker],cutoff)
    dates=left.Date.sort_values().to_list()
    common=sorted(set(dates)&set(right.Date))
    if len(common)<400:raise ValueError('Insufficient overlapping history for impact replay')
    a=left.set_index('Date').loc[common].reset_index()
    b=right.set_index('Date').loc[common].reset_index()
    price_only=b.copy();volume_only=b.copy()
    for field in ('Open','High','Low','Close'):price_only[field]=a[field]
    volume_only['Volume']=a.Volume
    variants={'provider':a,'price_only':price_only,'volume_only':volume_only}
    report=dict(overlap_rows=len(common),warmup_rows=399,tested_sessions=len(common)-399,
        first_tested=str(common[399].date()),last_tested=str(common[-1].date()),
        unmatched_left=[str(d.date()) for d in sorted(set(left.Date)-set(common))],
        unmatched_right=[str(d.date()) for d in sorted(set(right.Date)-set(common))],
        production_approved=False,consumers={})
    for consumer in CONSUMERS:
        stats={name:dict(output_changed_sessions=[],selection_changed_sessions=[],
            rule_changed_sessions=[],changed_fields=Counter()) for name in variants}
        for count in range(400,len(common)+1):
            baseline=json.loads(calculator(b.iloc[:count].copy(),consumer))
            day=str(common[count-1].date())
            for name,frame in variants.items():
                candidate=json.loads(calculator(frame.iloc[:count].copy(),consumer))
                paths=list(changed_paths(candidate,baseline))
                if paths:stats[name]['output_changed_sessions'].append(day)
                if projection(candidate,consumer)!=projection(baseline,consumer):
                    stats[name]['selection_changed_sessions'].append(day)
                if projection(candidate,consumer,rules=True)!=projection(baseline,consumer,rules=True):
                    stats[name]['rule_changed_sessions'].append(day)
                stats[name]['changed_fields'].update(paths)
        report['consumers'][consumer]={name:dict(value,changed_fields=dict(value['changed_fields']))
            for name,value in stats.items()}
    return report
