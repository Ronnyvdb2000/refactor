"""One-shot production cutover. No source deletion and no implicit data rollback."""
import base64
import json
import os
from pathlib import Path
import re
import time

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
import requests
import yaml
from botocore.exceptions import ClientError

from common.backtest_storage import MARKER,R2Store,canonical,store
from common.project_checkpoint import export_and_verify,snapshot_connection,validate_local
from common.project_configuration import backend
from common.project_journal import Journal
from common.project_maintenance import coordinated
from common.project_privileges import capture,recover
from common.project_runtime import prepared
from common.project_source_freeze import freeze,unfreeze
from common.project_storage_usage import inventory,usage,require_capacity

REQUEST=Path('config/project_r2_activation_request.json')
REPORT=Path('results/project_r2_activation.json')
CONFIG='config/project_runtime.json'
STATE='project/v1/cutover/state.json'


class GitHub:
    def __init__(self):
        repo=os.environ['GITHUB_REPOSITORY']
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo):raise ValueError('Invalid repository')
        self.root='https://api.github.com/repos/'+repo
        self.session=requests.Session()
        self.last_mutation=0
        self.session.headers.update(Authorization='Bearer '+os.environ['GH_TOKEN'],
            Accept='application/vnd.github+json',**{'X-GitHub-Api-Version':'2022-11-28'})

    def call(self,method,path,**kwargs):
        if method=='GET':
            kwargs['params']={**kwargs.get('params',{}),'_cutover_read':str(time.time_ns())}
            kwargs['headers']={**kwargs.get('headers',{}),'Cache-Control':'no-cache'}
        if method not in ('GET','HEAD'):
            delay=self.last_mutation+1.05-time.monotonic()
            if delay>0:time.sleep(delay)
            self.last_mutation=time.monotonic()
        response=self.session.request(method,self.root+path,timeout=45,allow_redirects=False,**kwargs)
        if response.status_code not in (200,201,204):
            raise RuntimeError('GitHub '+method+' failed: HTTP '+str(response.status_code))
        return response.json() if response.content else None

    def pages(self,path,key,*,dynamic=False):
        rows=[]
        for page in range(1,101):
            value=self.call('GET',path,params={'per_page':100,'page':page})
            batch=value[key];rows.extend(batch)
            if len(batch)<100:
                if not dynamic and value.get('total_count',len(rows))!=len(rows):
                    raise ValueError('Incomplete GitHub inventory: '+path)
                return rows
        raise ValueError('GitHub inventory exceeds bounded pagination')

    def config(self):
        blob=self.call('GET','/contents/'+CONFIG,params={'ref':'main'})
        return json.loads(base64.b64decode(blob['content'])),blob['sha']

    def current_main(self):return self.call('GET','/git/ref/heads/main')['object']['sha']

    def switch(self,old_blob,value):
        self.call('PUT','/contents/'+CONFIG,json=dict(branch='main',sha=old_blob,
            content=base64.b64encode((json.dumps(value,indent=2)+'\n').encode()).decode(),
            message='Activate verified R2 production checkpoint'))

    def workflow(self,identity,action):
        self.call('PUT','/actions/workflows/'+str(identity)+'/'+action)
        expected='disabled_manually' if action=='disable' else 'active'
        for attempt in range(10):
            actual=self.call('GET','/actions/workflows/'+str(identity),
                             params={'_cutover_verify':str(time.time_ns())},headers={'Cache-Control':'no-cache'})
            if actual['state']==expected:return
            time.sleep(2)
        raise ValueError('Workflow state change not confirmed: '+str(identity)+'='+actual['state'])


class State:
    def __init__(self,objects):self.objects=objects;self.value=None;self.etag=None

    def save(self,**changes):
        value={**(self.value or {}),**changes};raw=canonical(value)
        if len(raw)>65536:raise ValueError('Cutover state exceeds bound')
        condition={'IfMatch':self.etag} if self.etag else {'IfNoneMatch':'*'}
        error=None
        try:self.objects.client.put_object(Bucket=self.objects.bucket,Key=STATE,Body=raw,**condition)
        except Exception as exc:error=exc
        response=self.objects.client.get_object(Bucket=self.objects.bucket,Key=STATE)
        body=response['Body']
        try:actual=body.read(65537)
        finally:body.close()
        if actual!=raw:
            if error:raise error
            raise ValueError('Cutover state publication differs')
        self.value=value;self.etag=response['ETag']

    def resume_aborted(self,previous_run,catalog):
        response=self.objects.client.get_object(Bucket=self.objects.bucket,Key=STATE)
        body=response['Body']
        try:raw=body.read(65537)
        finally:body.close()
        if len(raw)>65536:raise ValueError('Cutover state exceeds bound')
        old=json.loads(raw)
        if (str(old.get('run_id'))!=str(previous_run)
                or old.get('status') not in ('aborted_source_resumed','requires_reconciliation')
                or old.get('activation_started') is not False or old.get('r2_activated') is not False):
            raise ValueError('Previous cutover cannot be resumed automatically')
        states={row['id']:row['state'] for row in catalog}
        for row in old.get('workflows',[]):
            if Path(row['path']).exists() and states.get(row['id'])!='active':
                raise ValueError('Previous source workflows have not been restored')
        # execute has independently checked native configuration, absent R2
        # head, absent source guard and restored workflow states before this CAS.
        history=R2Store(self.objects.client,self.objects.bucket,'project/v1/cutover/history').write(old)
        self.value=old;self.etag=response['ETag']
        self.save(previous_attempt=history,receipt=None,activation_started=False,r2_activated=False)


def workflow_plan(root,workflows):
    result=[]
    for row in workflows:
        if row['state']!='active':continue
        path=Path(row['path'])
        if path.parent!=Path('.github/workflows'):raise ValueError('Unexpected workflow path')
        if path.name=='project_r2_activate.yml':continue
        file=root/path
        if not file.exists():
            # GitHub retains active historical entries after a workflow file is
            # removed/renamed. Pause and drain their old runs as legacy work;
            # never reactivate a missing workflow on the R2 backend.
            result.append(dict(id=row['id'],path=str(path),resume_on_r2=False,removed_file=True))
            continue
        text=file.read_text()
        if not re.search(r'SUPABASE_(?:DB_URL|URL|KEY|SERVICE_ROLE_KEY)',text):continue
        value=yaml.load(text,Loader=yaml.BaseLoader)
        jobs=value.get('jobs',{})
        paired='backend' in jobs and any("needs.backend.outputs.backend == 'r2'" in
                                       job.get('if','') for job in jobs.values())
        triggers=value.get('on',{})
        automatic=isinstance(triggers,dict) and bool({'schedule','workflow_run'}&set(triggers))
        if automatic and not paired:raise ValueError('Automatic database workflow lacks R2 route: '+path.name)
        result.append(dict(id=row['id'],path=str(path),resume_on_r2=paired))
    if not result:raise ValueError('No source workflows found')
    return result


def drain(api,workflows,*,deadline_seconds=1800):
    identities={w['id'] for w in workflows};own=int(os.environ['GITHUB_RUN_ID'])
    deadline=time.monotonic()+deadline_seconds
    previous_empty=False
    while True:
        # All incomplete runs, including queued jobs, across all branches.
        runs=[]
        for status in ('queued','in_progress','waiting','pending','requested'):
            runs.extend(api.pages('/actions/runs?status='+status+'&exclude_pull_requests=true',
                                  'workflow_runs',dynamic=True))
        active=[r['id'] for r in runs if r['workflow_id'] in identities and r['id']!=own
                and r['status']!='completed']
        if not active:
            if previous_empty:return
            previous_empty=True
            time.sleep(2)
            continue
        previous_empty=False
        for identity in sorted(set(active)):
            jobs=api.pages('/actions/runs/'+str(identity)+'/jobs','jobs',dynamic=True)
            if jobs and not any(j['status']=='in_progress' for j in jobs):
                # Old queued jobs must not start later with a pre-cutover checkout.
                # Running jobs always finish; only unstarted work is cancelled.
                api.call('POST','/actions/runs/'+str(identity)+'/cancel')
        print('Waiting for source runs: '+','.join(map(str,active)),flush=True)
        if time.monotonic()>=deadline:raise TimeoutError('Source jobs have not drained')
        time.sleep(10)


def discard(local):
    validate_local(local)
    conn=psycopg2.connect(local,connect_timeout=30)
    try:
        with conn,conn.cursor() as cur:
            cur.execute('DROP SCHEMA public CASCADE; CREATE SCHEMA public')
            cur.execute('DROP SCHEMA IF EXISTS project_r2_internal CASCADE')
    finally:conn.close()


def absent(journal):
    try:journal.read()
    except ClientError as error:
        if error.response['Error']['Code'] in ('NoSuchKey','404','NotFound'):return
        raise
    raise ValueError('Production head already exists; explicit reconciliation required')


def resume(api,workflows,*,r2):
    failures=[]
    for row in workflows:
        if row.get('removed_file'):continue
        if r2 and not row['resume_on_r2']:continue
        try:api.workflow(row['id'],'enable')
        except Exception:failures.append(row['id'])
    if failures:raise RuntimeError('Could not resume workflow IDs: '+','.join(map(str,failures)))


def execute(api,objects,local,source,request):
    validate_local(local)
    if parse_dsn(local)['dbname']!='project_r2_verify':raise ValueError('Primary disposable runtime required')
    if parse_dsn(source).get('dbname')!='postgres':raise ValueError('Expected original Supabase database identity')
    if request.get('mode')!='execute' or request.get('production_activation') is not True:
        raise ValueError('Explicit production cutover request required')
    if os.environ.get('GITHUB_REF')!='refs/heads/main' or api.current_main()!=os.environ['GITHUB_SHA']:
        raise ValueError('Cutover must run the current main commit')
    config,blob=api.config()
    if backend(config,production=True)!='supabase' or config.get('checkpoint_reference') is not None:
        raise ValueError('Expected unactivated Supabase configuration')
    require_capacity(usage(inventory(objects),max_bytes=config['max_project_bytes']))
    journal=Journal(R2Store(objects.client,objects.bucket,'project/v1/transactions'))
    absent(journal)
    catalog=api.pages('/actions/workflows','workflows')
    workflows=workflow_plan(Path('.'),catalog)
    state=State(objects)
    if request.get('retry_previous_run'):
        with snapshot_connection(source) as conn,conn.cursor() as cur:
            cur.execute("SELECT to_regprocedure('public.project_r2_cutover_source_guard()')")
            if cur.fetchone()[0] is not None:raise ValueError('Previous source guard requires reconciliation')
        state.resume_aborted(request['retry_previous_run'],catalog)
    state.save(version=1,status='pausing',run_id=os.environ['GITHUB_RUN_ID'],
               source_sha=os.environ['GITHUB_SHA'],workflows=workflows)
    receipt=None;activation_started=False;activated=False
    try:
        for row in workflows:
            if not row.get('removed_file'):api.workflow(row['id'],'disable')
        drain(api,workflows)
        if api.current_main()!=os.environ['GITHUB_SHA']:
            raise ValueError('Main changed while source jobs drained; no source fence applied')
        state.save(status='drained')
        print('Source workflows drained; capturing recovery rights',flush=True)
        # The rights archive is captured before adding the temporary source guard.
        privileges=capture(source,local)
        rights=recover(privileges,local)
        state.save(privileges=rights['manifest'])
        discard(local)
        conn=psycopg2.connect(source,connect_timeout=30)
        try:
            receipt=freeze(conn,source_database='postgres',authorized=True)
            # Receipt is durable before the source transaction may commit.
            state.save(status='freeze_prepared',receipt=receipt)
            conn.commit()
        finally:conn.close()
        state.save(status='source_frozen')
        print('Source frozen; exporting final production checkpoint',flush=True)
        checkpoints=R2Store(objects.client,objects.bucket,'project/v1/manifests')
        with coordinated(checkpoints):
            proof=export_and_verify(source,local,objects=checkpoints)
            reference=proof['manifest']
            state.save(status='checkpoint_verified',checkpoint_reference=reference)
            require_capacity(usage(inventory(objects),max_bytes=config['max_project_bytes']))
            journal.initialize(reference[MARKER]['sha256'],reference)
            state.save(status='head_initialized')
        discard(local)
        with prepared(local,journal,reference,checkpoints) as runtime:
            conn=runtime.connect()
            try:
                with conn.cursor() as cur:
                    for table,expected in proof['tables'].items():
                        cur.execute(sql.SQL('SELECT count(*) FROM public.{}').format(sql.Identifier(table)))
                        if cur.fetchone()[0]!=expected['rows']:raise ValueError('Prepared production rows differ')
            finally:conn.close()
        state.save(status='production_runtime_verified')
        actual,actual_blob=api.config()
        if actual!=config or actual_blob!=blob or api.current_main()!=os.environ['GITHUB_SHA']:
            raise ValueError('Main/configuration changed during cutover')
        selected={**config,'backend':'r2','namespace':'project/v1',
                  'checkpoint_reference':reference,'production_activation':'approved',
                  'cutover_run_id':os.environ['GITHUB_RUN_ID']}
        backend(selected,production=True)
        activation_started=True;state.save(status='activating')
        try:api.switch(blob,selected)
        except Exception:
            # A timed out successful PUT must be confirmed, never silently undone.
            if api.config()[0]!=selected:raise
        if api.config()[0]!=selected:raise ValueError('Production backend update not confirmed')
        activated=True;state.save(status='r2_active')
        resume(api,workflows,r2=True)
        for path in ('paper_trial.yml','a__parameter_model_production.yml'):
            api.call('POST','/actions/workflows/'+path+'/dispatches',json={'ref':'main'})
        state.save(status='completed')
        return dict(status='r2_production_activated',production_backend='r2',
                    source_frozen=True,source_deleted=False,source_rows_deleted=0,
                    tables=len(proof['tables']),rows=sum(t['rows'] for t in proof['tables'].values()),
                    legacy_manual_workflows_left_paused=[w['path'] for w in workflows if not w['resume_on_r2']],
                    checkpoint_reference=reference,privileges=rights['manifest'])
    except BaseException as error:
        # Once configuration publication starts, keep the source frozen and
        # record the failure. Never permit split-brain writers after ambiguity.
        recovered=not activation_started
        if recovered and receipt is not None:
            conn=psycopg2.connect(source,connect_timeout=30)
            try:
                with conn,conn.cursor() as cur:
                    cur.execute("SELECT to_regprocedure('public.project_r2_cutover_source_guard()')")
                    if cur.fetchone()[0] is not None:unfreeze(conn,receipt,authorized=True)
            except BaseException:recovered=False
            finally:conn.close()
        if recovered:
            try:resume(api,workflows,r2=False)
            except BaseException:recovered=False
        state.save(status='aborted_source_resumed' if recovered else 'requires_reconciliation',
                   failure_type=type(error).__name__,activation_started=activation_started,r2_activated=activated)
        raise


def main():
    REPORT.parent.mkdir(exist_ok=True)
    try:
        request=json.loads(REQUEST.read_text())
        result=execute(GitHub(),store(),os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],
                       os.environ['SUPABASE_DB_URL'],request)
    except BaseException as error:
        REPORT.write_text(json.dumps(dict(status='cutover_failed',error_type=type(error).__name__,
                                         reason=str(error) if isinstance(error,(ValueError,TimeoutError))
                                         or str(error).startswith('GitHub ') else None,
                                         source_deleted=False))+'\n')
        raise RuntimeError('Production cutover failed; inspect durable cutover state') from None
    REPORT.write_text(json.dumps(result,indent=2)+'\n')
    print('R2 production backend activated and source preserved',flush=True)


if __name__=='__main__':main()
