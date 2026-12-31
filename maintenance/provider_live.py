"""Prepare/reuse the daily reviewed US shared package before normal bot jobs."""
import argparse
from datetime import datetime,timedelta,timezone
import json
import os
from pathlib import Path
import re
from botocore.exceptions import ClientError
from common.shared_quotes import canonical,digest,moment,policy,verification_scope,QuoteSnapshotExpired
from maintenance.shared_quote_pilot import storage,calculate,calculate_prepared,DIRECT_DAILY_CONSUMERS
from common.provider_universe import live_symbols

# Keep old two-symbol deployments isolated while their queued runs finish.
POINTER='market-data/v1/provider-bulk/latest-'+digest(canonical(live_symbols()))+'.json'
PATTERN=r'market-data/v1/manifests/[a-f0-9]{64}\.json'


def read_pointer(objects):
    try:raw,etag=objects.get(POINTER,1024)
    except ClientError as error:
        if error.response.get('ResponseMetadata',{}).get('HTTPStatusCode')!=404:raise
        return None,None
    value=json.loads(raw)
    if (value.get('version')!=1 or not re.fullmatch(PATTERN,value.get('manifest_key',''))):
        raise ValueError('Invalid shared provider pointer')
    moment(value['available_at'])
    return value,etag


def materialize(objects,key,folder,now,*,require_current=True):
    try:
        frame,value,_=objects.fetch(key,folder,now=now)
    except QuoteSnapshotExpired as error:
        reviewed_package(error.manifest,require_current=require_current)
        raise
    reviewed_package(value,require_current=require_current)
    return frame,value


def reviewed_package(value,*,require_current=True):
    if (value.get('version')!=2 or not set(value['requested'])<=set(live_symbols())
            or (require_current and set(value['requested'])!=set(live_symbols()))):
        raise ValueError('Unreviewed daily shared package')


def fetch_for_consumer(objects,key,folder,*,now=None):
    """Admit the exact package or explicitly disable the expired overlay.

    No provider requests happen here. If queueing expired the package, bots use
    current central history and their existing native provider route. Invalid
    manifests, future data and storage/integrity errors still abort the job.
    """
    now=now or datetime.now(timezone.utc)
    subset=str(folder)
    try:
        _,value=materialize(objects,key,folder,now)
        status='shared_package_ready'
    except QuoteSnapshotExpired as error:
        value=error.manifest
        subset=''
        (Path(folder)/'manifest.json').unlink(missing_ok=True)
        status='expired_shared_package_native_route'
        print('::warning::Gedeeld koerspakket verlopen tijdens wachten; '
              'oude rijen geweigerd. Gebruik actuele centrale historie en de bestaande providerroute.',flush=True)
    # Only this materialization step receives object-storage credentials.
    from common.central_quote_reader import materialize as central_materialize,consumer_tickers
    central_folder=Path(folder)/'central'
    central=central_materialize(central_folder,now=now,
        tickers=consumer_tickers(os.getenv('SHARED_QUOTES_CONSUMER','')))
    report=dict(status=status,manifest_key=key,checked_at=now.isoformat(),
        prepared_cutoff=value['cutoff'],prepared_available_at=value['available_at'],
        shared_package_enabled=bool(subset),central=central,provider_requests_in_admission=0)
    path=Path('results/shared_quote_admission.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,indent=2)+'\n')
    if os.getenv('GITHUB_ENV'):
        with open(os.environ['GITHUB_ENV'],'a') as output:
            output.write('SHARED_QUOTES_SUBSET_PATH='+subset+'\n')
            output.write('CENTRAL_QUOTES_PATH='+str(central_folder.resolve())+'\n')
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as output:
            output.write('\nGedeelde koersinvoer: **'+status+'**; pakketpeildatum '+value['cutoff']+
                         '. Verlopen rijen worden niet gebruikt.\n')
    print(json.dumps(report),flush=True)
    return report


def ensure(objects,folder,*,now=None,collector=None):
    explicit_now=now is not None
    now=now or datetime.now(timezone.utc)
    pointer,etag=read_pointer(objects)
    if pointer:
        available=moment(pointer['available_at'])
        if available>now:raise ValueError('Future shared provider pointer')
        if available.date()==now.date() and now-available<=timedelta(hours=policy()['max_age_hours']):
            frame,value=materialize(objects,pointer['manifest_key'],folder,now,require_current=False)
            if value['available_at']!=pointer['available_at']:raise ValueError('Shared pointer time mismatch')
            if set(value['requested'])==set(live_symbols()):
                return dict(manifest_key=pointer['manifest_key'],reused=True,sources=value['provider_sources'],
                    missing=value['missing'],rows=len(frame),provider_calls=0)
    if collector is None:
        from maintenance.provider_bulk import main
        collector=lambda:main(parse_args=False,allow_empty=True)
    result=collector()
    frame,value=materialize(objects,result['manifest_key'],folder,now=now if explicit_now else datetime.now(timezone.utc))
    pointer=dict(version=1,manifest_key=result['manifest_key'],available_at=value['available_at'])
    objects.reserve(digest(canonical({'purpose':'provider_daily_pointer_v1','pointer':POINTER})),1024)
    # Preparation jobs share refactor-yahoo-daily; CAS also rejects outside writers.
    objects.put(POINTER,canonical(pointer),**({'IfMatch':etag} if etag else {'IfNoneMatch':'*'}))
    return dict(manifest_key=result['manifest_key'],reused=False,sources=value['provider_sources'],
        missing=value['missing'],rows=len(frame),provider_calls=result['calls'],
        free_freshness_guard_triggered=result.get('free_freshness_guard_triggered',False))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['prepare','fetch'])
    parser.add_argument('--manifest-key');parser.add_argument('--folder',default='shared-provider-quotes')
    parser.add_argument('--verify-reuse',action='store_true');args=parser.parse_args()
    objects=storage()
    if args.mode=='fetch':
        if not args.manifest_key:raise ValueError('Missing prepared manifest key')
        fetch_for_consumer(objects,args.manifest_key,args.folder)
        return
    if os.getenv('GITHUB_REF')!='refs/heads/main':raise ValueError('Main branch required')
    report=ensure(objects,args.folder)
    if args.verify_reuse:
        reused=ensure(objects,args.folder,collector=lambda:(_ for _ in ()).throw(AssertionError('Cache must be reused')))
        if reused['manifest_key']!=report['manifest_key']:raise ValueError('Daily package changed during verification')
        report['second_prepare_reused']=reused['reused']
        from common.io import download_history
        frame,value=materialize(objects,report['manifest_key'],args.folder,datetime.now(timezone.utc))
        accepted=sorted(set(value['requested'])-set(value['missing']))
        old={key:os.environ.get(key) for key in ('SHARED_QUOTES_SUBSET_PATH','SHARED_QUOTES_CONSUMER')}
        try:
            os.environ['SHARED_QUOTES_SUBSET_PATH']=args.folder
            report['overlay_verified']={}
            report['adapter_verified']={}
            report['verification_scope']={c:verification_scope(c)
                for c in policy()['enabled_consumers']}
            for consumer in policy()['enabled_consumers']:
                os.environ['SHARED_QUOTES_CONSUMER']=consumer
                actual=download_history(accepted)
                baseline=calculate(frame,consumer)
                report['overlay_verified'][consumer]=calculate(actual,consumer)==baseline
                if consumer in DIRECT_DAILY_CONSUMERS:
                    report['adapter_verified'][consumer]=calculate_prepared(accepted,consumer)==baseline
            if not all(report['overlay_verified'].values()):raise ValueError('Live shared overlay differs')
            if not all(report['adapter_verified'].values()):raise ValueError('Native daily adapter differs')
        finally:
            for key,val in old.items():
                if val is None:os.environ.pop(key,None)
                else:os.environ[key]=val
    target=Path('provider-live');target.mkdir(exist_ok=True)
    (target/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'],'a') as output:output.write('manifest_key='+report['manifest_key']+'\n')
    print(json.dumps(report))


if __name__=='__main__':main()
