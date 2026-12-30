"""Offline measurement of live bot history demand; never contacts a provider."""
import contextlib
from datetime import datetime, timezone
import hashlib
import importlib
import io
import json
import os
import tempfile
from pathlib import Path
import sys
from unittest.mock import patch

import pandas as pd

ROUTES = [
    ('run_00cs.yml','bot_00cs','run_live_engine'),
    ('run_00db.yml','bot_00db','run_live_engine'),
    ('run_00dm.yml','bot_00dm','run_live_engine'),
    ('run_00ms.yml','bot_00ms','run_live_engine'),
    ('run_00vcp.yml','bot_00vcp','run_live_engine'),
    ('run_00mrEOD.yml','bot_00mr','run_eod'),
    ('run_00ultxxxV2.yml','bot_00xxxV2','run_live_engine'),
    ('run_01cointr.yml','bot_01cointegr','run_live_engine'),
    ('run_01marktsent.yml','bot_01marktsent','run_live_engine'),
    ('run_01repititief.yml','bot_01repititief','run_live_engine'),
]


class ExternalAccessBlocked(BaseException):
    pass


def main():
    # Installed before strategy imports. Catching Exception cannot bypass this.
    def deny(event,args):
        if event in ('socket.connect','socket.getaddrinfo'):
            raise ExternalAccessBlocked(event)
    sys.addaudithook(deny)
    import yfinance as yf
    def no_provider(*a,**k):raise ExternalAccessBlocked('Uninstrumented Yahoo access')
    results=[]
    root=Path.cwd()
    with patch.object(yf,'Ticker',no_provider),patch.object(yf,'download',no_provider):
        for workflow,module,entry in ROUTES:
            module=importlib.import_module('strats.'+module)
            calls=[]
            def capture(tickers,period='2y',start=None,end=None,auto_adjust=True,**kw):
                values=[tickers] if isinstance(tickers,str) else list(tickers)
                calls.append(dict(tickers=values,period=period if not(start and end) else None,
                    start=start,end=end,interval='1d',auto_adjust=auto_adjust,
                    repair=False,timeout=kw.get('request_timeout')))
                return pd.DataFrame()
            output=io.StringIO();ended='completed_on_empty_data'
            with contextlib.ExitStack() as stack,contextlib.redirect_stdout(output):
                original_lists=module.bouw_bestandslijst
                stack.enter_context(patch.object(module,'bouw_bestandslijst',
                    lambda *a,_original=original_lists,**k:[str(root/p) for p in _original(*a,**k)]))
                temp=stack.enter_context(tempfile.TemporaryDirectory())
                os.chdir(temp)
                stack.callback(os.chdir,root)
                stack.enter_context(patch.object(module,'download_history',capture))
                for name in ('send_email','send_telegram_report','log_selectie'):
                    if hasattr(module,name):
                        stack.enter_context(patch.object(module,name,lambda *a,**k:True))
                try:getattr(module,entry)()
                except RuntimeError as error:ended='stopped_on_empty_data: '+str(error)[:150]
                except ExternalAccessBlocked as error:
                    raise RuntimeError(f'{workflow}: measurement attempted external access: {error}')
            keys={(ticker,call['period'],call['start'],call['end'],call['interval'],call['auto_adjust'],call['repair'])
                  for call in calls for ticker in call['tickers']}
            results.append(dict(workflow=workflow,module=module.__name__,entry=entry,
                captured_calls=len(calls),ticker_history_demands=sum(len(c['tickers']) for c in calls),
                unique_demands=len(keys),end_state=ended,requests=calls))
    exact={};totals=0
    for bot in results:
        for call in bot['requests']:
            for ticker in call['tickers']:
                key=json.dumps([ticker,call['period'],call['start'],call['end'],call['interval'],call['auto_adjust'],call['repair']])
                exact.setdefault(key,set()).add(bot['workflow']);totals+=1
    union={t for b in results for c in b['requests'] for t in c['tickers']}
    files=sorted(set(Path('data').glob('tickers_*x.txt'))|{Path(b['module'].replace('.','/')+'.py') for b in results}|{Path('common/io.py'),Path('config/corporate_events.json')})
    report=dict(measured_at=datetime.now(timezone.utc).isoformat(),kind='offline_live_entrypoint_demand',
        scope='Ten explicitly listed daily history consumers; not the entire repository',
        no_network=True,not_measured=['actual HTTP requests','bytes','provider cache hits','download time','429 frequency','secondary fundamentals/insider requests','conditional downstream downloads','other source bots'],
        method='Run actual live universe/batch construction; replace history download with capture returning empty frames; disable provider access, socket access, database selection callbacks and notifications.',
        files_sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},bots=results,
        summary=dict(bot_runs=len(results),ticker_history_demands=totals,unique_exact_demands=len(exact),
            exact_repeated_demands=totals-len(exact),potential_exact_reuse_pct=round(100*(totals-len(exact))/totals,3),
            unique_tickers=len(union)),
        caveats=['Demand counts are not HTTP counts: one yfinance batch can issue multiple provider requests.',
            'Reuse percentages describe identical data specifications, not measured production savings. Sharing requires compatible collection time, completed session cutoff, adjustment and repair policy.',
            'Empty-data interception measures scheduled history demand before downstream filtering; it does not benchmark strategy calculations.',
            'Fundamental and FX-only bots such as Hoogland are outside this price-history subtotal.'])
    # Keep every requested ticker reproducible without storing the same list ten times.
    ticker_sets={}
    for bot in report['bots']:
        for call in bot['requests']:
            tickers=call.pop('tickers')
            key=hashlib.sha256(json.dumps(tickers,separators=(',',':')).encode()).hexdigest()
            ticker_sets[key]=tickers
            call['ticker_set']=key
            call['ticker_count']=len(tickers)
    report['ticker_sets']=ticker_sets
    target=Path('docs/measurements/yahoo_overlap_20261223.json');target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(dict(path=str(target),summary=report['summary'],bots=[{k:v for k,v in b.items() if k!='requests'} for b in results]),indent=2))


if __name__=='__main__':main()
