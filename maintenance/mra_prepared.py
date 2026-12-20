"""Prepare MRA outside the writer; publish frozen observations without providers."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import time

from common.yahoo import YahooInputCacheInvalid
from research import filter_ab as ab
from scripts import bot_041mV2 as native

MAX_AGE = 24*3600
FILES = {f'tickers_0{n}{suffix}.txt' for n in range(41,61) for suffix in 'amxd'}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, value):
    raw=json.dumps(ab.clean(value),sort_keys=True,allow_nan=False).encode()
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(raw)
    return digest(raw)


class Spool:
    """Data-only recorder: no database, lease, publication or notifications."""
    def __init__(self,progress=None):
        self.cycles={}
        self.progress=progress

    def open(self,venue,expected,seed_a,*,mode='weekly'):
        if venue not in ab.VENUES or venue in self.cycles or mode!='weekly':
            raise ValueError('Invalid MRA preparation cycle')
        record=SpoolRecorder(venue,expected,seed_a,progress=self.progress)
        self.cycles[venue]=record
        return record


class SpoolRecorder:
    def __init__(self,venue,expected,seed_a,progress=None):
        self.progress=progress
        self.value=dict(venue=venue,expected=sorted(set(expected)),seed_a=ab.clean(seed_a),
                        observations=[],errors=0,finished=False)

    def observe_safe(self,ticker,info,hist,**kwargs):
        try:
            if ticker not in self.value['expected']:
                raise ValueError('Unexpected ticker')
            if self.progress is None:
                observation=ab.paired_observation(ticker,info,hist,**kwargs)
            else:
                observation=self.progress.cached('observation',[self.value['venue'],ticker],
                    lambda:ab.paired_observation(ticker,info,hist,**kwargs))
            self.value['observations'].append(observation)
        except YahooInputCacheInvalid:
            raise
        except Exception:
            self.value['errors']+=1
            print('[A/B] Prepared observation unavailable; coverage remains partial',flush=True)

    def finish_safe(self,actual_a=None,blocked=()):
        self.value.update(actual_a=sorted(actual_a or []),blocked=sorted(blocked),finished=True)
        return 'prepared',{}


def validate_observation_identities(cycle):
    tickers = [o['ticker'] for o in cycle['observations']]
    if len(tickers) != len(set(tickers)) or not set(tickers) <= set(cycle['expected']):
        raise ValueError('MRA observation identities differ')


def prepare(root,*,progress=None,workers=2):
    root=Path(root)
    if root.exists():
        raise ValueError('MRA output directory already exists')
    started=time.monotonic()
    # Freeze all source/master/cache files used by this exact checked-out commit.
    before={name:digest(Path('data',name).read_bytes()) if Path('data',name).exists() else None
            for name in sorted(FILES)}
    spool=Spool(progress)
    message=native.scan_alle(recorder_factory=spool.open,fundamental_workers=workers,notify=False)
    if any(not c.value['finished'] for c in spool.cycles.values()):
        raise ValueError('MRA preparation did not finish its observation cycles')
    expected={v for v in ab.VENUES if before[f'tickers_{v}a.txt'] is not None}
    if set(spool.cycles)!=expected:
        raise ValueError('MRA preparation is missing an A/B cycle')
    for recorder in spool.cycles.values():
        validate_observation_identities(recorder.value)
    root.mkdir(parents=True)
    files={}
    for name in sorted(FILES):
        source=Path('data',name)
        if source.exists() and digest(source.read_bytes())!=before[name]:
            target=root/'files'/name
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(source,target)
            files[name]=digest(target.read_bytes())
    cycles={}
    for venue,recorder in spool.cycles.items():
        cycles[venue]=write_json(root/f'{venue}.json',recorder.value)
    manifest=dict(version=1,status='prepared',source_sha=os.environ['GITHUB_SHA'],
        run_id=os.environ['GITHUB_RUN_ID'],attempt=os.environ.get('GITHUB_RUN_ATTEMPT','1'),
        created_at=datetime.now(timezone.utc).isoformat(),protocol=ab.protocol(),
        before=before,files=files,cycles=cycles,message=message,
        prepare_seconds=round(time.monotonic()-started,3))
    write_json(root/'manifest.json',manifest)
    print(json.dumps({k:manifest[k] for k in ('status','prepare_seconds','cycles') }),flush=True)
    return manifest


def read(root):
    root=Path(root)
    manifest=json.loads((root/'manifest.json').read_text())
    if (manifest.get('version')!=1 or manifest.get('status')!='prepared'
            or manifest.get('source_sha')!=os.environ['GITHUB_SHA']
            or manifest.get('run_id')!=os.environ['GITHUB_RUN_ID']
            or manifest.get('attempt')!=os.environ['MRA_PREPARE_ATTEMPT']
            or manifest.get('protocol')!=ab.protocol()):
        raise ValueError('MRA artifact identity/protocol differs')
    age=(datetime.now(timezone.utc)-datetime.fromisoformat(manifest['created_at'])).total_seconds()
    if not 0<=age<=MAX_AGE:
        raise ValueError('MRA artifact expired')
    if set(manifest['before'])!=FILES or not set(manifest['files'])<=FILES:
        raise ValueError('MRA artifact file paths differ')
    for name,expected in manifest['before'].items():
        source=Path('data',name)
        if (digest(source.read_bytes()) if source.exists() else None)!=expected:
            raise ValueError('MRA source/master changed after preparation')
    for name,expected in manifest['files'].items():
        if digest((root/'files'/name).read_bytes())!=expected:
            raise ValueError('MRA output checksum differs')
    venues={v for v in ab.VENUES if manifest['before'][f'tickers_{v}a.txt'] is not None}
    if set(manifest['cycles'])!=venues:
        raise ValueError('MRA artifact observation cycles differ')
    cycles=[]
    for venue,expected in manifest['cycles'].items():
        raw=(root/f'{venue}.json').read_bytes()
        if digest(raw)!=expected:
            raise ValueError('MRA observations checksum differs')
        cycle=json.loads(raw)
        if cycle['venue']!=venue or cycle['finished'] is not True:
            raise ValueError('MRA observation cycle unfinished')
        validate_observation_identities(cycle)
        cycles.append(cycle)
    return manifest,cycles


def publish(root):
    from common.project_db import current_runtime
    if current_runtime() is None:
        raise RuntimeError('MRA publication requires a prepared R2 writer')
    manifest,cycles=read(root)  # Validate every artifact before the first DB write.
    started=time.monotonic()
    results=[]
    for cycle in cycles:
        recorder=None
        try:
            recorder=ab.Recorder.open(cycle['venue'],cycle['expected'],cycle['seed_a'],mode='weekly')
            recorder.errors=cycle['errors']
            recorder.record_prepared(cycle['observations'])
            status,result=recorder.finish_safe(cycle['actual_a'],cycle['blocked'])
            results.append(dict(venue=cycle['venue'],status=status,captured=result.get('captured',0)))
        except ab.PreparedObservationConflict:
            if recorder is not None:
                recorder.conn.close()
            raise
        except Exception as exc:
            # The A/B census is a sidecar, just as on the original native route.
            # Ordinary research failures do not change the active filter files.
            if recorder is not None:
                recorder.conn.close()
            results.append(dict(venue=cycle['venue'],status='partial',error_type=type(exc).__name__))
            print('::warning::MRA A/B cycle not complete: '+cycle['venue'],flush=True)
    report=dict(status='published',provider_io_under_writer=False,cycles=results,
                seconds=round(time.monotonic()-started,3),prepare_seconds=manifest['prepare_seconds'])
    write_json(Path('results/mra_publish.json'),report)
    print(json.dumps(report),flush=True)


def deliver(root):
    manifest,_=read(root)
    for name in manifest['files']:
        shutil.copyfile(Path(root,'files',name),Path('data',name))
    # Same native report, after the publication job, outside the writer lane.
    target=Path('results/mra_message.txt')
    target.parent.mkdir(exist_ok=True)
    target.write_text(manifest['message'])


def notify(root):
    native.send_telegram(Path('results/mra_message.txt').read_text())


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','publish','deliver','notify'])
    parser.add_argument('--root',default='mra-prepared')
    args=parser.parse_args()
    if args.action=='prepare':
        from maintenance.mra_resume import retry_prepare
        retry_prepare(args.root,prepare=prepare,files=FILES,protocol=ab.protocol(),
                      backend=native.yf,provider_session=native.provider_session)
    else:
        globals()[args.action](args.root)


if __name__=='__main__':
    main()
