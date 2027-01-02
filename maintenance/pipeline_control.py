"""Central scheduled source dispatch and pipeline status; no database access."""
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from maintenance.refresh_sel_par import expected_starts, get_runs, partial_ok, readiness, sources
from maintenance.github_status import read_json, StatusReadUnavailable
from maintenance.feature_attempts import producer_attempts
from common.pipeline_cycle import ready_at, matches, EVENING_CYCLE_START
from maintenance.closed_feature_days import closure as day_closure

FEATURE='refresh_sel_par.yml'
READ_FAILURE_STEP='Statuslezing mislukt vóór startopdracht'
CONTROL_STEP='Controleer fasen en bedien volgende batch'
SOURCE_FENCE_STEP='Wacht op volledige vertrouwde bronafronding'
# Failed-jobs retries reuse successful preparation/publication jobs from an old
# attempt. They cannot safely replay attempt-bound artifacts or notifications.
PREPARED_SOURCE_WORKFLOWS=frozenset(('run_01hoogl.yml','run_01beurssign.yml','run_00mrORB.yml','run_00cs.yml'))
# These prepared engines reject cross-day slots before provider IO.
SAME_DAY_SOURCE_WORKFLOWS=frozenset(('run_01hoogl.yml','run_01beurssign.yml'))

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
    return now.date() if now.time().replace(tzinfo=None)>=EVENING_CYCLE_START else now.date()-timedelta(days=1)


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
    result['feature_recovery']=feature_recovery_status(config,runs,now)
    result['queue_warning']=[r['id'] for r in runs if r['id'] in {a['id'] for a in report['active']} and now-datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))>timedelta(minutes=30)]
    closed_day = day_closure(cutoff,runs,now)
    if closed_day:
        result.update(closed_partial=closed_day, reason='Selectiedag expliciet gedeeltelijk afgesloten; ontbrekende bronnen blijven vastgelegd')
        return result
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
    # Include two closed days so a bounded 48h recovery keeps its original run.
    rows=get_runs(repository,token,cutoff-timedelta(days=1))
    if not include_old_active:return rows
    # Queue entries can predate the normal date window. Count those too.
    found={r['id']:r for r in rows}
    for status in ('queued','in_progress','waiting','pending','requested'):
        for page in range(1,31):
            url=('https://api.github.com/repos/'+quote(repository,safe='/')+
                 '/actions/runs?branch=main&status='+status+'&per_page=100&page='+str(page))
            request=Request(url,headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
            batch=read_json(request,opener=urlopen)['workflow_runs']
            found.update({r['id']:r for r in batch})
            if len(batch)<100:break
        else:raise RuntimeError('Actieve queue niet volledig opgehaald; geen dispatch')
    return list(found.values())


def policy():
    return json.loads((Path(__file__).resolve().parents[1]/'config/pipeline_policy.json').read_text())


def reviewed_controller_failures():
    path = Path(__file__).resolve().parents[1]/'config/pipeline_controller_recovery.json'
    value = json.loads(path.read_text())
    if value.get('version') != 1:
        raise ValueError('Unknown controller recovery review')
    return value['read_only_failures']


def read_only_controller_failure(run):
    """Require exact job evidence before treating a failure as a pre-command stop."""
    repository,token=os.getenv('GITHUB_REPOSITORY'),os.getenv('GH_TOKEN')
    if (not repository or not token or run.get('conclusion')!='failure'
            or run.get('head_repository',{}).get('full_name')!=repository
            or run.get('path')!='.github/workflows/pipeline_control.yml'
            or run.get('head_branch')!='main' or run.get('status')!='completed'):
        return False
    ident,attempt=run.get('id'),run.get('run_attempt')
    if type(ident) is not int or ident<=0 or type(attempt) is not int or attempt<=0:
        return False
    request=Request('https://api.github.com/repos/'+quote(repository,safe='/')+
                    f'/actions/runs/{ident}/attempts/{attempt}/jobs?per_page=100',
                    headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
    data=read_json(request,opener=urlopen)
    jobs=data.get('jobs',[])
    if data.get('total_count')!=1 or len(jobs)!=1:
        return False
    job=jobs[0]
    if (job.get('name')!='control' or job.get('run_id')!=ident
            or job.get('run_attempt')!=attempt or job.get('head_sha')!=run.get('head_sha')
            or job.get('status')!='completed' or job.get('conclusion')!='failure'):
        return False
    failed=[step.get('name') for step in job.get('steps',[]) if step.get('conclusion')=='failure']
    if any(sorted(failed)==sorted([step,READ_FAILURE_STEP])
           for step in (CONTROL_STEP,SOURCE_FENCE_STEP)):
        return True
    # Exact historical jobs were reviewed before this recovery was authorized.
    # Unknown failures, including unmarked fence failures, remain blocked.
    planning = [s for s in job.get('steps',[]) if s.get('name') == CONTROL_STEP]
    for item in reviewed_controller_failures():
        identity = dict(run_id=ident, run_attempt=attempt, head_sha=run['head_sha'],
                        job_id=job.get('id'))
        if item == dict(identity, reason='reviewed_blocked_before_dispatch'):
            return failed == [CONTROL_STEP]
        if item == dict(identity, reason='reviewed_fence_before_planning'):
            return (failed == [SOURCE_FENCE_STEP] and len(planning) == 1
                    and planning[0].get('conclusion') == 'skipped')
    return False


def controller_barrier(runs,now,not_before=None):
    history=[r for r in runs if r.get('head_branch')=='main'
             and r.get('path')=='.github/workflows/pipeline_control.yml' and r['status']=='completed'
             and datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))>=now-timedelta(days=2)
             and (not_before is None or r['created_at']>=not_before)]
    recovered=[]
    for previous in sorted(history,key=lambda r:r['created_at'],reverse=True):
        if previous.get('conclusion') in ('success','skipped'):break
        if not read_only_controller_failure(previous):return True,recovered
        recovered.append(previous['id'])
    return False,recovered


def feature_handoff(config, runs, cutoff, now):
    """Submit a closed, complete source cycle once, with bounded recovery.

    GitHub readiness is advisory: refresh still verifies durable manifests.
    Never submit behind an active feature run or retry a manually stopped run.
    """
    # Live refresh always publishes UTC yesterday. A late restart must never
    # dispatch today's producer as if it repaired a different historical day.
    if cutoff != now.date()-timedelta(days=1):return None
    closed=datetime.combine(cutoff+timedelta(days=1),datetime.min.time(),timezone.utc)
    if now<closed:return None
    if day_closure(cutoff,runs,now):return None
    report=readiness(config,runs,cutoff)
    if any(report[key] for key in ('missing','active','failed_sources')) and not partial_ok(report,config,cutoff,now):return None
    if any(r.get('head_branch')=='main' and r.get('path','').split('/')[-1] in config
           and r['status']!='completed' for r in runs):return None
    if any(r.get('head_branch')=='main' and r.get('path','').split('/')[-1]==FEATURE
           and r['status']!='completed' for r in runs):return None
    rows=[r for r in runs if r.get('head_branch')=='main'
          and r.get('path','').split('/')[-1]==FEATURE
          and datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))>=closed]
    if any(r['status']!='completed' or r.get('conclusion')=='success' for r in rows):return None
    previous=max(rows,key=lambda r:r['created_at']) if rows else None
    rules=policy()
    if previous:
        if previous.get('conclusion') not in ('failure','timed_out'):return None
        if producer_attempts(rows,os.getenv('GITHUB_REPOSITORY'),os.getenv('GH_TOKEN'))>=rules['max_attempts']:return None
        ended=datetime.fromisoformat(previous.get('updated_at',previous['created_at']).replace('Z','+00:00'))
        # Completion events must not burn all feature attempts immediately on
        # the same provider outage; source retry settings may intentionally be 0.
        if now<ended+timedelta(minutes=max(15,rules['retry_delay_minutes'])):return None
    return dict(dispatch=[FEATURE],retry=None,
                reason='Afgesloten broncyclus gereed; featurebouw met duurzame broncontrole starten')


def feature_recovery_status(config, runs, now):
    """Explain why closed-day feature recovery can or cannot proceed.

    A successful workflow is deliberately not called a verified release: only
    the consumers validate its manifest and database provenance.
    """
    cutoff=now.date()-timedelta(days=1)
    result=dict(selection_cutoff=str(cutoff),release_verified=False)
    report=readiness(config,runs,cutoff)
    result['sources']=report
    closed_day=day_closure(cutoff,runs,now)
    if closed_day:
        return dict(result,state='closed_partial',closure=closed_day,
                    reason='Gedeeltelijk herstel expliciet afgesloten; geen nieuwe featurebouw voor deze dag')
    feature_rows=[r for r in runs if r.get('head_branch')=='main'
                  and r.get('path','').split('/')[-1]==FEATURE]
    active=[r for r in feature_rows if r['status']!='completed']
    if active:
        row=max(active,key=lambda r:r['created_at'])
        return dict(result,state='running',run_id=row['id'],reason='Featurebouw actief of in wachtrij')
    closed=datetime.combine(now.date(),datetime.min.time(),timezone.utc)
    row=latest(feature_rows,FEATURE,closed)
    if row and row.get('conclusion')=='success':
        return dict(result,state='completed_unverified',run_id=row['id'],
                    reason='Featureworkflow voltooid; passend manifest en modeluitvoering nog afzonderlijk vereist')
    if any(report[k] for k in ('missing','active','failed_sources')) and not partial_ok(report,config,cutoff,now):
        return dict(result,state='blocked_sources',
                    reason='Featurebouw wacht op volledige broncyclus; geen vrijgave van onvolledige data')
    if row:
        rows=[r for r in feature_rows if datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))>=closed]
        if row.get('conclusion') not in ('failure','timed_out'):
            return dict(result,state='stopped',run_id=row['id'],reason='Featurebouw gestopt; geen automatische nieuwe start')
        if producer_attempts(rows,os.getenv('GITHUB_REPOSITORY'),os.getenv('GH_TOKEN'))>=policy()['max_attempts']:
            return dict(result,state='exhausted',run_id=row['id'],reason='Featureherstelpogingen uitgeput; gericht herstel vereist')
    return dict(result,state='ready' if feature_handoff(config,runs,cutoff,now) else 'retry_wait',
                reason='Featureherstel gereed' if not row else 'Featureherstel volgt begrensde herpogingen')


def source_slot_deadline(name, slot, rules):
    # Sources at the end of the order need longer: the sequential evening chain
    # can exceed the general deadline before it reaches them.
    hours=rules.get('slot_deadline_overrides',{}).get(name,rules['slot_deadline_hours'])
    deadline=slot+timedelta(hours=hours)
    if name in SAME_DAY_SOURCE_WORKFLOWS:
        closed=datetime.combine(slot.date()+timedelta(days=1),datetime.min.time(),timezone.utc)
        deadline=min(deadline,closed)
    return deadline


def expired_source_slots(config, runs, now, rules):
    """Keep missed deadlines visible without starting or backdating old scans."""
    expired=[]
    for name,crons in config.items():
        slots=expected_starts(crons,now.date()-timedelta(days=1),workflow=name)+expected_starts(crons,now.date(),workflow=name)
        for slot in slots:
            deadline=source_slot_deadline(name,slot,rules)
            if now<deadline or (now==deadline and name not in SAME_DAY_SOURCE_WORKFLOWS):continue
            until=min((t for t in slots if t>slot),default=slot+timedelta(days=1))
            candidates=[r for r in runs if r.get('head_branch')=='main'
                and r.get('path','').split('/')[-1]==name and matches(r,slot,until)]
            row=max(candidates,key=lambda r:r['created_at']) if candidates else None
            if row and (row['status']!='completed' or row.get('conclusion')=='success'):
                continue
            item=dict(workflow=name,slot=slot.isoformat(),deadline=deadline.isoformat(),
                      status='failed' if row else 'not_started',release_verified=False)
            if row:item.update(run_id=row['id'],conclusion=row.get('conclusion'))
            expired.append(item)
    return sorted(expired,key=lambda item:(item['slot'],item['workflow']))


def automatic_plan(config, runs, now):
    rules=policy()
    result=plan(config,runs,now.date(),now)
    result.update(dispatch=[],retry=None,skipped=[],waiting_for=None,dispatch_slot=None,
                  recovery_command=None,source_recovery=None,resume_command=None,checkpoint_recovery=None)
    result['expired_slots']=expired_source_slots(config,runs,now,rules)
    closed_day=now.date()-timedelta(days=1)
    result['closed_cycle_status']=dict(selection_cutoff=str(closed_day),
        **readiness(config,runs,closed_day))
    active=result['source_status']['active']
    blocked,recovered=controller_barrier(runs,now)
    if recovered:result['recovered_status_reads']=recovered
    if blocked:
        result.update(blocked=True,reason='Stuurcontrole mislukt of onzeker; controleer dispatch en voer status uit')
        return result
    if active:
        result['reason']='Bron loopt of wacht; geen nieuwe start'
        result['queue_warning']=[r['id'] for r in runs if r['id'] in {a['id'] for a in active}
            and now-datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))>timedelta(minutes=rules['queue_warning_minutes'])]
        return result
    # A user-requested BeursSignalen scan can pause before the evening slot.
    # Resume its exact observations on the same UTC day, without a backdated slot.
    manual = [r for r in runs if 'run_01beurssign.yml' in config and r.get('head_branch') == 'main'
              and r.get('path') == '.github/workflows/run_01beurssign.yml'
              and datetime.fromisoformat(r['created_at'].replace('Z','+00:00')).date() == now.date()]
    if manual:
        row = max(manual, key=lambda r:(r['created_at'],r['id']))
        if (not row.get('display_title','').startswith('Pipeline ')
                or row.get('display_title','').startswith('Pipeline resume | ')):
            from maintenance.hoogland_resume_plan import plan as resume_plan
            resume = resume_plan(runs,row,now.replace(hour=0,minute=0,second=0,microsecond=0),
                now.replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1),
                now,rules,os.getenv('GITHUB_REPOSITORY'),os.getenv('GH_TOKEN'),os.getenv('GITHUB_SHA'),
                bot='beurssign',manual=True)
            result['checkpoint_recovery'] = resume
            if resume['status'] == 'ready':
                result.update(dispatch=['run_01beurssign.yml'], resume_command=resume['resume_run_id'],
                              reason='BeursSignalen hervatten uit gecontroleerd checkpoint na providerpauze')
                return result
    from maintenance.source_recovery import plan as recovery_plan
    recovery=recovery_plan(config,runs,now,rules,os.getenv('GITHUB_REPOSITORY'))
    if recovery:
        result['source_recovery']=recovery
        if recovery['status']=='ready':
            result.update(dispatch=[recovery['workflow']],
                          recovery_command=dict(origin_run_id=recovery['origin_run_id'],attempt=recovery['attempt']),
                          reason='Nieuwe bronherstelrun op main: '+recovery['workflow'])
            return result
    # Morning: finish the closed cycle first. Evening: urgent same-day sources
    # keep priority, but closed-day recovery is still considered below.
    handoff=feature_handoff(config,runs,closed_day,now) if cycle_date(now)==closed_day else None
    if handoff:
        result.update(handoff)
        return result
    rank={name:i for i,name in enumerate(rules['order'])}
    tasks=[]
    for name,crons in config.items():
        slots=expected_starts(crons,now.date()-timedelta(days=1),workflow=name)+expected_starts(crons,now.date(),workflow=name)
        # Morning sources retain data moments; evening sources follow pipeline order.
        for slot in slots:
            deadline=source_slot_deadline(name,slot,rules)
            if now>deadline or (now==deadline and name in SAME_DAY_SOURCE_WORKFLOWS):
                continue
            until=min((t for t in slots if t>slot),default=slot+timedelta(days=1))
            if now>=until:continue
            candidates=[r for r in runs if r.get('head_branch')=='main'
                        and r.get('path','').split('/')[-1]==name and matches(r,slot,until)]
            row=max(candidates,key=lambda r:r['created_at']) if candidates else None
            if row and row.get('conclusion')=='success':continue
            phase=0 if slot.hour<19 else 1
            key=(slot.date(),phase,slot if phase==0 else rank.get(name,999),name)
            tasks.append((key,slot,name,row))
    for _,slot,name,row in sorted(tasks):
        if ready_at(slot)>now:
            result.update(waiting_for=name,reason='Broncyclus wacht op beschikbare datatijd '+ready_at(slot).isoformat())
            return result
        if row:
            if name in ('run_01hoogl.yml','run_01beurssign.yml'):
                from maintenance.hoogland_resume_plan import plan as resume_plan
                resume=resume_plan(runs,row,slot,
                    min((t for t in expected_starts(config[name],slot.date(),workflow=name) if t>slot),
                        default=slot+timedelta(days=1)),
                    now,rules,os.getenv('GITHUB_REPOSITORY'),os.getenv('GH_TOKEN'),os.getenv('GITHUB_SHA'),
                    **({'bot':'beurssign'} if name == 'run_01beurssign.yml' else {}))
                result['checkpoint_recovery']=resume
                if resume['status']=='ready':
                    result.update(dispatch=[name],dispatch_slot=slot.isoformat(),
                                  resume_command=resume['resume_run_id'],
                                  reason=name+' hervatten uit gecontroleerd checkpoint na providerpauze')
                    return result
                if resume['status']=='cooldown':
                    continue  # Independent sources can advance; this is not a permanent skip.
            attempts=int(row.get('run_attempt',1))
            if name in ('run_01hoogl.yml','run_01beurssign.yml') and resume['status']=='exhausted':
                attempts=resume['attempts']
            # Old pinned code must not be retried after a deployment.
            eligible=name not in rules.get('source_recovery',{}).get('workflows',[]) and name not in PREPARED_SOURCE_WORKFLOWS and row.get('conclusion') in ('failure','timed_out') and bool(os.getenv('GITHUB_SHA')) and row.get('head_sha')==os.getenv('GITHUB_SHA')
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
        result.update(dispatch=[name],dispatch_slot=slot.isoformat(),reason='Volgende bron in pipeline: '+name)
        return result
    handoff=feature_handoff(config,runs,closed_day,now)
    if handoff:
        result.update(handoff)
        return result
    result['reason']='Geen bronstap gereed; mislukte stappen blijven zichtbaar voor vrijgavecontrole'
    return result


def restart_intent(runs, now):
    marker='Pipeline control | restart_day | '
    candidates=[r for r in runs if r.get('head_branch')=='main'
        and r.get('path','').split('/')[-1]=='pipeline_control.yml'
        and r.get('display_title','').startswith(marker)
        and r.get('event')=='workflow_dispatch']
    if not candidates:return None
    row=max(candidates,key=lambda r:r['created_at'])
    try:day=date.fromisoformat(row['display_title'][len(marker):].strip())
    except ValueError:return None
    if not now.date()-timedelta(days=2)<=day<=now.date():return None
    return dict(day=day,started=row['created_at'],request_id=row['id'])


def restart_plan(config,runs,now,intent):
    """Use explicit slot tags, never timestamps of new runs as historical proof."""
    day=intent['day'];rules=policy()
    result=plan(config,runs,day,now)
    result.update(dispatch=[],retry=None,skipped=[],restart_day=str(day),restart_request=intent['request_id'],dispatch_slot=None)
    if result.get('closed_partial'):
        result['restart_complete']=True
        return result
    if result['source_status']['active']:
        result['reason']='Herstart wacht op afronding van alle actieve/wachtende bronnen'
        return result
    blocked,recovered=controller_barrier(runs,now,intent['started'])
    if recovered:result['recovered_status_reads']=recovered
    if blocked:
        result.update(blocked=True,reason='Herstartdispatch onzeker; controleer de sturing vóór hervatten')
        return result
    rank={name:i for i,name in enumerate(rules['order'])}
    tasks=[]
    for name,crons in config.items():
        slots=expected_starts(crons,day,workflow=name)
        for slot in slots:
            phase=0 if slot.hour<19 else 1
            tasks.append(((phase,slot if phase==0 else rank.get(name,999),name),name,slot))
    for _,name,slot in sorted(tasks):
        if name in SAME_DAY_SOURCE_WORKFLOWS and slot.date()!=now.date():
            result.setdefault('unrecoverable_slots',[]).append(dict(workflow=name,slot=slot.isoformat(),
                reason='Hoogland vereist dezelfde UTC-dag; oude brondekking niet achteraf herstellen'))
            continue
        tag='Pipeline source | '+slot.isoformat()+' | '
        tagged=[r for r in runs if r.get('head_branch')=='main' and r.get('path','').split('/')[-1]==name
            and r.get('display_title','').startswith(tag)]
        originals=[r for r in runs if r.get('head_branch')=='main' and r.get('path','').split('/')[-1]==name
            and not r.get('display_title','').startswith('Pipeline source | ')
            and slot<=datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))
            and r['created_at']<intent['started']
            and datetime.fromisoformat(r['created_at'].replace('Z','+00:00'))<min((t for t in slots if t>slot),default=slot+timedelta(days=1))]
        if any(r.get('conclusion')=='success' for r in originals+tagged):continue
        row=max(tagged,key=lambda r:r['created_at']) if tagged else None
        if ready_at(slot)>now:
            result['reason']='Herstart wacht op beschikbare datatijd '+ready_at(slot).isoformat();return result
        if row and row.get('conclusion')=='cancelled' and row['created_at']<intent['started']:
            row=None  # explicit later restart may re-arm an earlier cancelled slot
        if row:
            attempt=int(row.get('run_attempt',1))
            if name not in PREPARED_SOURCE_WORKFLOWS and row.get('conclusion') in ('failure','timed_out') and attempt<rules['max_attempts'] and row.get('head_sha')==os.getenv('GITHUB_SHA'):
                result['retry']=dict(workflow=name,run_id=row['id'],attempt=attempt+1)
                result['reason']='Herstart: herpoging '+str(attempt+1)+' van 3';return result
            result['skipped'].append(dict(workflow=name,run_id=row['id'],attempts=attempt,reason='Herstartpogingen uitgeput of handmatig gestopt'))
            continue
        # Keep failed old jobs for diagnosis; restart cancelled/missing slots only.
        if any(r.get('conclusion') not in ('cancelled','success') for r in originals):
            row=max(originals,key=lambda r:r['created_at'])
            result['skipped'].append(dict(workflow=name,run_id=row['id'],attempts=int(row.get('run_attempt',1)),reason='Oude mislukte run vereist gericht herstel'));continue
        result.update(dispatch=[name],dispatch_slot=slot.isoformat(),reason='Herstart geannuleerd/ontbrekend tijdslot: '+name)
        return result
    handoff=feature_handoff(config,runs,day,now)
    if handoff:
        result.update(handoff)
        return result
    result.update(restart_complete=True,reason='Herstart afgerond; ontbrekende geldige brondata blijft onder de bestaande vrijgavecontrole')
    return result


def retry_failed(repository,token,command):
    request=Request('https://api.github.com/repos/'+quote(repository,safe='/')+'/actions/runs/'+str(int(command['run_id']))+'/rerun-failed-jobs',
        data=b'{}',method='POST',headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
    with urlopen(request,timeout=30) as response:
        if response.status!=201:raise RuntimeError('Herpoging niet bevestigd')


def dispatch(repository, token, filename, allowed, slot=None, recovery=None, resume=None):
    if filename not in allowed:raise ValueError('Workflow is not in the reviewed pipeline allowlist')
    url='https://api.github.com/repos/'+quote(repository,safe='/')+'/actions/workflows/'+quote(filename,safe='')+'/dispatches'
    body=dict(ref='main')
    if slot is not None:body['inputs']=dict(pipeline_slot=slot)
    if resume is not None:
        import re
        if (filename not in ('run_01hoogl.yml','run_01beurssign.yml')
                or (filename=='run_01hoogl.yml' and slot is None) or recovery is not None
                or not re.fullmatch(r'[1-9][0-9]{0,19}',str(resume))):
            raise ValueError('Invalid source checkpoint resume command')
        body.setdefault('inputs',{})['resume_run_id']=str(resume)
    if recovery is not None:
        if (slot is not None or filename not in policy().get('source_recovery',{}).get('workflows',[])
                or type(recovery['origin_run_id']) is not int or recovery['origin_run_id']<=0
                or type(recovery['attempt']) is not int or recovery['attempt'] not in (1,2)):
            raise ValueError('Invalid fresh source recovery command')
        body['inputs']=dict(pipeline_recovery=f"{recovery['origin_run_id']}:{recovery['attempt']}")
    if filename=='run_00supervar.yml':
        now=datetime.now(timezone.utc)
        slots=expected_starts(sources()[filename],now.date()-timedelta(days=1),workflow=filename)+expected_starts(sources()[filename],now.date(),workflow=filename)
        region_slot=datetime.fromisoformat(slot) if slot else max(t for t in slots if t<=now)
        body.setdefault('inputs',{})['region']='europa' if region_slot.hour==6 else 'namerika'
    # workflow_dispatch number inputs are serialized as text; JSON 120 is rejected.
    if filename==FEATURE:body['inputs']=dict(force=False,source_wait_minutes='120')
    request=Request(url,data=json.dumps(body).encode(),method='POST',headers={
        'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'})
    try:
        with urlopen(request,timeout=30) as response:
            if response.status!=204:raise RuntimeError('Workflowdispatch niet bevestigd')
    except HTTPError as error:
        # A rejected request must remain blocked, but expose GitHub's validation
        # reason instead of losing it behind a generic HTTP 422 traceback.
        try:
            details=json.loads(error.read(4096)).get('message','Geen foutdetail')
        except (ValueError, AttributeError):
            details='Onleesbaar GitHub-foutdetail'
        raise RuntimeError(f'Dispatch {filename} geweigerd (HTTP {error.code}): {details}') from error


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
        label='GARP/Hoogland dagelijks (`'+filename+'`)' if filename=='run_01hoogl.yml' else filename
        text.append('| '+label+' | '+value+' |')
    text+=['','## Bronblokkades','']
    for row in report.get('suspended_sources', []):
        text.append(f'- Tijdelijk gepauzeerd: {row["workflow"]} — {row["reason"]} '
                    f'(beleid {row["policy_id"]}; featuredekking blijft gedeeltelijk).')
    for row in report.get('market_closed_sources', []):
        text.append(f'- Niet gepland wegens gesloten beurzen: {row["workflow"]} @ {row["slot"]} '
                    f'(beleid {row["policy"]}; geen gemiste bronstart).')
    for row in report['active']:text.append(f'- {row["workflow"]}: {row["status"]}, run {row["id"]}')
    for row in report['failed_sources']:text.append(f'- {row["workflow"]}: {row["conclusion"]}, run {row["id"]}')
    if result.get('closed_cycle_status'):
        closed_report=result['closed_cycle_status']
        text+=['', 'Gesloten cyclus '+closed_report['selection_cutoff']+': '
               +str(len(closed_report['missing']))+' ontbrekend, '
               +str(len(closed_report['failed_sources']))+' mislukt. Geen vrijgavebewijs.']
    if result.get('feature_recovery'):
        feature=result['feature_recovery']
        text+=['', 'Featureherstel voor '+feature['selection_cutoff']+': **'+feature['state']+'** — '+feature['reason']+'.']
    if result.get('expired_slots'):
        text+=['','## Verlopen bronstarts','',
               'Deze tijdslots worden niet automatisch gestart. Latere waarnemingen herstellen hun historische brondekking niet.','']
        for item in result['expired_slots']:
            text.append('- '+item['workflow']+' @ '+item['slot']+': '+item['status']
                        +' (deadline '+item['deadline']+').')
    if result.get('unrecoverable_slots'):
        text+=['','Niet herstelbare historische starts: '+json.dumps(result['unrecoverable_slots'],ensure_ascii=False)]
    if result.get('source_recovery'):
        text+=['','Bronherstel: '+json.dumps(result['source_recovery'],ensure_ascii=False)]
    if result.get('checkpoint_recovery'):
        text+=['','Broncheckpoint: '+json.dumps(result['checkpoint_recovery'],ensure_ascii=False)]
    text+=['','Herpoging: '+str(result.get('retry') or 'geen'), 'Langdurige blokkade (run IDs): '+str(result.get('queue_warning',[])), 'Overgeslagen na blokkade: '+str(result.get('skipped',[])), 'Wacht op: '+str(result.get('waiting_for') or 'geen'), 'Herstartdag: '+str(result.get('restart_day') or 'geen'), '', 'Voorgestelde volgende starts: '+(', '.join(result['dispatch']) or 'geen')+'.',
           'De 29 beheerde bronbots hebben geen eigen cron meer; één bronrun tegelijk. Featurebouw en vervolgfasen behouden hun eigen triggers.','']
    return '\n'.join(text)


def _main():
    action=os.getenv('PIPELINE_ACTION') or 'status'
    if action not in ('status','next','auto','restart_day'):raise ValueError('Unknown pipeline action')
    if os.getenv('GITHUB_REF')!='refs/heads/main':raise RuntimeError('Pipelinebediening vereist main')
    now=datetime.now(timezone.utc);cutoff=now.date() if action=='auto' else cycle_date(now)
    requested=os.getenv('PIPELINE_DATE','').strip()
    if requested:
        cutoff=date.fromisoformat(requested)
        if not now.date()-timedelta(days=2)<=cutoff<=now.date():raise ValueError('Selectiedag buiten bedieningsvenster')
    if action=='next' and cutoff!=cycle_date(now):
        raise ValueError('Startbediening alleen voor de actuele cyclus; historisch herstel blijft apart')
    if action=='restart_day' and not requested:raise ValueError('Herstart vereist een expliciete selection_date (UTC)')
    repository=os.environ['GITHUB_REPOSITORY'];token=os.environ['GH_TOKEN']
    config=sources();runs=snapshot(repository,token,cutoff,action!='status')
    intent=restart_intent(runs,now)
    if action=='restart_day':intent=dict(day=cutoff,started=now.isoformat(),request_id=os.environ['GITHUB_RUN_ID'])
    if intent and action!='status':
        cutoff=intent['day']
        runs=snapshot(repository,token,cutoff,True)
    def choose(rows):
        manual_features=[r for r in rows if r.get('head_branch')=='main'
            and r.get('path','').split('/')[-1]==FEATURE
            and r.get('event')=='workflow_dispatch' and r['status']!='completed']
        from maintenance.pipeline_liveness import may_hold_sources
        manual_features=[r for r in manual_features if may_hold_sources(r,
            readiness(config,rows,cycle_date(datetime.fromisoformat(r['created_at'].replace('Z','+00:00')))),now)]
        if action!='status' and manual_features:
            # Let active sources finish, then give an explicitly requested
            # feature repair a bounded chance before starting another source.
            result=plan(config,rows,cutoff,now)
            result.update(dispatch=[],retry=None,waiting_for=manual_features[0]['id'],
                          reason='Handmatige featurehercontrole heeft voorrang; geen nieuwe bronstart')
            if intent:
                result.update(restart_day=str(intent['day']),restart_request=intent['request_id'])
            return result
        if intent and action!='status':
            recovery=restart_plan(config,rows,now,intent)
            if not recovery.get('restart_complete') or action=='restart_day':return recovery
        return automatic_plan(config,rows,now) if action in ('auto','next') else plan(config,rows,cutoff,now)
    result=choose(runs)
    result.update(action=action,selection_cutoff=str(cutoff),submitted=[])
    closed=result.get('feature_recovery',{}).get('closure')
    if closed:
        print(json.dumps(dict(status='closed_partial', selection_cutoff=closed['selection_cutoff'],
                              source_run_id=closed['source_run_id'], release_verified=False)),flush=True)
    path=Path('results/pipeline_control.json');path.parent.mkdir(exist_ok=True)
    result['status']='status_report'
    try:
        if result.get('blocked'):raise RuntimeError(result['reason'])
        if action in ('next','auto','restart_day'):
            # Recheck just before acting; a cron can have queued new work.
            runs=snapshot(repository,token,cutoff,action!='status')
            result.update(choose(runs))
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
                extra=dict(recovery=result['recovery_command']) if result.get('recovery_command') else {}
                if result.get('resume_command'):extra['resume']=result['resume_command']
                dispatch(repository,token,filename,set(config)|{FEATURE},slot=result.get('dispatch_slot'),**extra)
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


def main():
    path=Path('results/pipeline_control.json')
    path.unlink(missing_ok=True)
    try:
        return _main()
    except StatusReadUnavailable:
        result=json.loads(path.read_text()) if path.exists() else {}
        # A pending or submitted command is never classified as a read-only stop.
        if not result.get('pending_dispatch') and not result.get('submitted'):
            result.update(status='status_read_failed',submitted=[],pending_dispatch=None,
                          reason='GitHub-status onvolledig; geen startopdracht uitgevoerd',
                          release_verified=False,error_type='StatusReadUnavailable')
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps(result,indent=2)+'\n')
            if os.getenv('GITHUB_OUTPUT'):
                with open(os.environ['GITHUB_OUTPUT'],'a') as output:
                    output.write('read_only_failure=true\n')
            if os.getenv('GITHUB_STEP_SUMMARY'):
                with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as output:
                    output.write('\nGitHub-status onvolledig; geen startopdracht uitgevoerd. Volgende controle mag opnieuw lezen.\n')
        raise


if __name__=='__main__':main()
