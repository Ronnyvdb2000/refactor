"""Central scheduled source dispatch and pipeline status; no database access."""
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from maintenance.refresh_sel_par import expected_starts, get_runs, readiness, sources

FEATURE='refresh_sel_par.yml'
FOLLOWUPS={
    'Parametermodel':'a__parameter_model_production.yml',
    'Meta-model':'a__meta_model_production.yml',
    'XGBoost':'score_xgboost.yml',
    'Modelbeoordeling':'evaluate_models.yml',
    'Paper':'paper_trial.yml',
}


def cycle_date(now):
    # The evening console prepares today's source cycle. Morning status follows
    # the previous closed day. Cron times are UTC, not a local-time promise.
    return now.date() if (now.hour,now.minute)>=(19,15) else now.date()-timedelta(days=1)


def latest(runs, filename, since):
    candidates=[r for r in runs if r.get('path','').split('/')[-1]==filename
                and r.get('head_branch')=='main'
                and datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))>=since]
    return max(candidates,key=lambda r:r['created_at']) if candidates else None


def plan(config, runs, cutoff, now, limit=1):
    if type(limit) is not int or limit!=1:raise ValueError('Sequential dispatch requires limit=1')
    report=readiness(config,runs,cutoff)
    report['active']=[dict(workflow=r['path'].split('/')[-1],id=r['id'],status=r['status']) for r in runs if r.get('head_branch')=='main' and r.get('path','').split('/')[-1] in config and r['status']!='completed']
    result=dict(source_status=report,source_workflows=sorted(config),dispatch=[],reason='status_only',release_verified=False)
    result['queue_warning']=[r['id'] for r in runs if r['id'] in {a['id'] for a in report['active']} and now-datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))>timedelta(minutes=30)]
    if report['failed_sources']:
        result['reason']='Mislukte bronrun vereist beoordeling; geen automatische retry'
        return result
    capacity=max(0,limit-len(report['active']))
    due=[]
    for item in report['missing']:
        filename,started=item.split('@',1)
        moment=datetime.fromisoformat(started)
        if moment<=now:due.append((moment,filename))
    if due:
        chosen=[]
        for _,name in sorted(due):
            if name not in chosen and not any(r['workflow']==name for r in report['active']):chosen.append(name)
        result['dispatch']=chosen[:capacity]
        result['reason']='Volgende bronbatch' if result['dispatch'] else 'Broncapaciteit bezet'
        return result
    if report['active'] or report['missing']:
        result['reason']='Wachten op bronruns of hun geplande datatijd'
        return result
    closed=datetime.combine(cutoff+timedelta(days=1),datetime.min.time(),timezone.utc)
    if now<closed:
        result['reason']='Selectiedag nog niet afgesloten; geen featurevrijgave'
        return result
    feature=latest(runs,FEATURE,closed)
    if feature:
        result['reason']='Featurebouw bestaat al; vervolgfasen volgen de bestaande triggers'
    else:
        result['dispatch']=[FEATURE]
        result['reason']='Bronruns afgerond; featurebouw moet duurzame manifests nog controleren'
    return result


def snapshot(repository, token, cutoff, include_old_active=False):
    rows=get_runs(repository,token,cutoff)
    if not include_old_active:return rows
    # Queue entries can predate the normal date window. Count those too.
    found={r['id']:r for r in rows}
    for status in ('queued','in_progress','waiting','pending','requested'):
        for page in range(1,31):
            url=('https://api.github.com/repos/'+quote(repository,safe='/')+
                 '/actions/runs?branch=main&status='+status+'&per_page=100&page='+str(page))
            request=Request(url,headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
            with urlopen(request,timeout=30) as response:batch=json.load(response)['workflow_runs']
            found.update({r['id']:r for r in batch})
            if len(batch)<100:break
        else:raise RuntimeError('Actieve queue niet volledig opgehaald; geen dispatch')
    return list(found.values())


def policy():
    return json.loads((Path(__file__).resolve().parents[1]/'config/pipeline_policy.json').read_text())


def automatic_plan(config, runs, now):
    rules=policy()
    result=plan(config,runs,now.date(),now)
    result.update(dispatch=[],retry=None,skipped=[],waiting_for=None)
    active=result['source_status']['active']
    previous=latest([r for r in runs if r['status']=='completed'], 'pipeline_control.yml', now-timedelta(days=2))
    if previous and previous.get('conclusion') not in ('success','skipped'):
        result.update(blocked=True,reason='Stuurcontrole mislukt of onzeker; controleer dispatch en voer status uit')
        return result
    if active:
        result['reason']='Bron loopt of wacht; geen nieuwe start'
        result['queue_warning']=[r['id'] for r in runs if r['id'] in {a['id'] for a in active}
            and now-datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))>timedelta(minutes=rules['queue_warning_minutes'])]
        return result
    rank={name:i for i,name in enumerate(rules['order'])}
    tasks=[]
    for name,crons in config.items():
        slots=expected_starts(crons,now.date()-timedelta(days=1))+expected_starts(crons,now.date())
        # Preserve timed morning slots; use explicit order for the evening batch.
        for slot in slots:
            if now-slot>timedelta(hours=rules['slot_deadline_hours']):
                continue
            until=min((t for t in slots if t>slot),default=slot+timedelta(days=1))
            if now>=until:continue
            row=latest([r for r in runs if datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))<until],name,slot)
            if row and row.get('conclusion')=='success':continue
            phase=0 if slot.hour<19 else 1
            key=(slot.date(),phase,slot if phase==0 else rank.get(name,999),name)
            tasks.append((key,slot,name,row))
    for _,slot,name,row in sorted(tasks):
        if slot>now:
            result.update(waiting_for=name,reason='Volgende vaste stap wacht op datatijd '+slot.isoformat())
            return result
        if row:
            attempts=int(row.get('run_attempt',1))
            # Old pinned code must not be retried after a deployment.
            eligible=row.get('conclusion') in ('failure','timed_out') and bool(os.getenv('GITHUB_SHA')) and row.get('head_sha')==os.getenv('GITHUB_SHA')
            if not eligible or attempts>=rules['max_attempts']:
                result['skipped'].append(dict(workflow=name,run_id=row['id'],attempts=attempts,reason='uitgeput of geen automatische herstart toegestaan'))
                continue
            ended=row.get('updated_at',row['created_at'])
            ready=datetime.fromisoformat(ended.replace('Z','+00:00'))+timedelta(minutes=rules['retry_delay_minutes'])
            if now<ready:
                result.update(waiting_for=name,reason='Herpoging wacht tot '+ready.isoformat())
                return result
            result.update(retry=dict(workflow=name,run_id=row['id'],attempt=attempts+1),reason='Herpoging '+str(attempts+1)+' van 3 voor '+name)
            return result
        result.update(dispatch=[name],reason='Volgende vaste stap: '+name)
        return result
    result['reason']='Geen bronstap gereed; mislukte stappen blijven zichtbaar voor vrijgavecontrole'
    return result


def retry_failed(repository,token,command):
    request=Request('https://api.github.com/repos/'+quote(repository,safe='/')+'/actions/runs/'+str(int(command['run_id']))+'/rerun-failed-jobs',
        data=b'{}',method='POST',headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
    with urlopen(request,timeout=30) as response:
        if response.status!=201:raise RuntimeError('Herpoging niet bevestigd')


def dispatch(repository, token, filename, allowed):
    if filename not in allowed:raise ValueError('Workflow is not in the reviewed pipeline allowlist')
    url='https://api.github.com/repos/'+quote(repository,safe='/')+'/actions/workflows/'+quote(filename,safe='')+'/dispatches'
    body=dict(ref='main')
    if filename=='run_00supervar.yml':
        now=datetime.now(timezone.utc)
        slots=expected_starts(sources()[filename],now.date()-timedelta(days=1))+expected_starts(sources()[filename],now.date())
        slot=max(t for t in slots if t<=now)
        body['inputs']=dict(region='europa' if slot.hour==6 else 'namerika')
    if filename==FEATURE:body['inputs']=dict(force=False,source_wait_minutes=120)
    request=Request(url,data=json.dumps(body).encode(),method='POST',headers={
        'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'})
    with urlopen(request,timeout=30) as response:
        if response.status!=204:raise RuntimeError('Workflowdispatch niet bevestigd')


def summary(cutoff, result, runs):
    report=result['source_status']
    text=['# Pipelinebediening','',f'Selectiedag: **{cutoff}**. {result["reason"]}.','',
          '**Operationele status, geen bewijs van volledige data- of productieacceptatie.**','',
          '| Fase | Status |','| --- | --- |',
          f'| Bronbots | {len(report["active"])} actief/wachtend; {len(report["missing"])} geplande starts ontbreken; {len(report["failed_sources"])} mislukt |']
    closed=datetime.combine(cutoff+timedelta(days=1),datetime.min.time(),timezone.utc)
    for label,filename in {'Featurebouw':FEATURE,**FOLLOWUPS}.items():
        run=latest(runs,filename,closed)
        status='Geen run waargenomen voor deze cyclus'
        if run:
            status=f'[{run.get("conclusion") or run["status"]}](https://github.com/'+os.environ['GITHUB_REPOSITORY']+'/actions/runs/'+str(run['id'])+')'
        text.append(f'| {label} | {status} |')
    text+=['','## Bronbots','', '| Workflow | Laatste waargenomen run |','| --- | --- |']
    since=datetime.combine(cutoff,datetime.min.time(),timezone.utc)
    for filename in result['source_workflows']:
        run=latest(runs,filename,since)
        value='Geen run waargenomen' if run is None else str(run.get('conclusion') or run['status'])+' (run '+str(run['id'])+')'
        text.append('| '+filename+' | '+value+' |')
    text+=['','## Bronblokkades','']
    for row in report['active']:text.append(f'- {row["workflow"]}: {row["status"]}, run {row["id"]}')
    for row in report['failed_sources']:text.append(f'- {row["workflow"]}: {row["conclusion"]}, run {row["id"]}')
    text+=['','Herpoging: '+str(result.get('retry') or 'geen'), 'Langdurige blokkade (run IDs): '+str(result.get('queue_warning',[])), 'Overgeslagen na blokkade: '+str(result.get('skipped',[])), 'Wacht op: '+str(result.get('waiting_for') or 'geen'), '', 'Voorgestelde volgende starts: '+(', '.join(result['dispatch']) or 'geen')+'.',
           'De 29 beheerde bronbots hebben geen eigen cron meer; één bronrun tegelijk. Featurebouw en vervolgfasen behouden hun eigen triggers.','']
    return '\n'.join(text)


def main():
    action=os.getenv('PIPELINE_ACTION') or 'status'
    if action not in ('status','next','auto'):raise ValueError('Unknown pipeline action')
    if os.getenv('GITHUB_REF')!='refs/heads/main':raise RuntimeError('Pipelinebediening vereist main')
    now=datetime.now(timezone.utc);cutoff=now.date() if action=='auto' else cycle_date(now)
    requested=os.getenv('PIPELINE_DATE','').strip()
    if requested:
        cutoff=date.fromisoformat(requested)
        if not now.date()-timedelta(days=2)<=cutoff<=now.date():raise ValueError('Selectiedag buiten bedieningsvenster')
    if action=='next' and cutoff!=cycle_date(now):
        raise ValueError('Startbediening alleen voor de actuele cyclus; historisch herstel blijft apart')
    repository=os.environ['GITHUB_REPOSITORY'];token=os.environ['GH_TOKEN']
    config=sources();runs=snapshot(repository,token,cutoff,action!='status')
    result=automatic_plan(config,runs,now) if action in ('auto','next') else plan(config,runs,cutoff,now)
    result.update(action=action,selection_cutoff=str(cutoff),submitted=[])
    path=Path('results/pipeline_control.json');path.parent.mkdir(exist_ok=True)
    result['status']='status_report'
    try:
        if result.get('blocked'):raise RuntimeError(result['reason'])
        if action in ('next','auto'):
            # Recheck just before acting; a cron can have queued new work.
            runs=snapshot(repository,token,cutoff,action!='status')
            result.update(automatic_plan(config,runs,now) if action in ('auto','next') else plan(config,runs,cutoff,now))
            if result.get('blocked'):raise RuntimeError(result['reason'])
            if result.get('retry'):
                result['pending_dispatch']=result['retry']
                path.write_text(json.dumps(result,indent=2)+'\n')
                retry_failed(repository,token,result['retry'])
                result['submitted'].append(result['retry'])
                result['pending_dispatch']=None
            for filename in result['dispatch']:
                result['pending_dispatch']=filename
                path.write_text(json.dumps(result,indent=2)+'\n')
                dispatch(repository,token,filename,set(config)|{FEATURE})
                result['submitted'].append(filename)
                result['pending_dispatch']=None
            result['status']='commands_submitted' if result['submitted'] else 'no_commands'
    except BaseException as error:
        result.update(status='failed_or_uncertain',error_type=type(error).__name__)
        raise
    finally:
        path.write_text(json.dumps(result,indent=2)+'\n')
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as output:
            output.write('Bediening: **'+result['status']+'**\n\n'+summary(cutoff,result,runs))


if __name__=='__main__':main()
