"""Telegram warnings for the central controller; cached receipts prevent repeats."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

LEDGER=Path('.pipeline-alerts/receipts.json')
REPORT=Path('results/pipeline_control.json')


def alerts(report, outcome):
    found=[]
    feature=report.get('feature_recovery',{})
    state=feature.get('state')
    # Allow the normal overnight collection window, then expose a blocked
    # feature chain even when the controller itself finished successfully.
    if state in ('exhausted','stopped') or (state=='blocked_sources' and datetime.now(timezone.utc).hour>=3):
        sources=feature.get('sources',{})
        detail=(f" Ontbrekende bronstarts: {len(sources.get('missing',[]))}; "
                f"mislukt: {len(sources.get('failed_sources',[]))}; actief: {len(sources.get('active',[]))}.")
        found.append(('feature:'+feature['selection_cutoff']+':'+state,
                      'FEATUREKETEN GEBLOKKEERD voor '+feature['selection_cutoff']+': '
                      +feature['reason']+'. Modellen wachten op passende invoer.'+detail))
    active={str(x['id']):x for x in report.get('source_status',{}).get('active',[])}
    for ident in report.get('queue_warning',[]):
        item=active.get(str(ident),{})
        found.append(('long:'+str(ident), f"Lang actief/wachtend: {item.get('workflow','bronbot')} (run {ident}). Volgende bronstart wacht."))
    for item in report.get('skipped',[]):
        ident=item['run_id'];attempts=item['attempts']
        explanation='na drie pogingen' if attempts>=3 else 'zonder automatische herstart van deze run'
        found.append(('skipped:'+str(ident),f"Overgeslagen {explanation}: {item['workflow']} (run {ident}). Onafhankelijke bots gaan verder; broncontroles blijven vereist."))
    for item in report.get('expired_slots',[]):
        key='expired:'+item['workflow']+':'+item['slot']
        found.append((key, f"Brondeadline verlopen: {item['workflow']} @ {item['slot']} "
                      f"({item['status']}). Historische brondekking blijft onvolledig; gericht herstel vereist."))
    recovery=report.get('source_recovery')
    if recovery:
        origin=str(recovery['origin_run_id'])
        workflow=recovery['workflow']
        state=recovery['status']
        if state=='ready' and workflow in report.get('submitted',[]):
            attempt=recovery['attempt']
            found.append((f'recovery-start:{origin}:{attempt}',
                          f'Bronherstel gestart: {workflow}, poging {attempt}/2 op actuele main. Oorspronkelijke run {origin}.'))
        elif state=='recovered':
            ident=str(recovery['recovery_run_id'])
            found.append(('recovery-success:'+ident,
                          f'Bronherstel geslaagd: {workflow} (run {ident}). Featurebouw volgt de gesloten datadag en broncontroles; historische brondekking is niet hersteld.'))
        elif state in ('exhausted','stopped'):
            found.append(('recovery-stop:'+origin,
                          f'Bronherstel geblokkeerd: {workflow}, '+('herstelpogingen uitgeput.' if state=='exhausted' else 'herstelrun geannuleerd; geen automatische nieuwe start.')))
    if report.get('blocked') or outcome=='failure':
        reason=report.get('reason') if report.get('blocked') else 'Stuurcontrole mislukt of dispatch onzeker; automatische starts vereisen controle.'
        # One controller warning per reason/day, including failures before report creation.
        day=datetime.now(timezone.utc).date().isoformat()
        key='controller:'+day+':'+hashlib.sha256(reason.encode()).hexdigest()[:16]
        found.append((key,'STURING GEBLOKKEERD: '+reason))
    return found


def send(message):
    token=os.getenv('TELEGRAM_TOKEN','');chat=os.getenv('TELEGRAM_CHAT_ID','')
    if not token or not chat:return False,'missing_credentials'
    request=Request('https://api.telegram.org/bot'+token+'/sendMessage',
        data=json.dumps(dict(chat_id=chat,text=message,disable_web_page_preview=True)).encode(),
        headers={'Content-Type':'application/json'},method='POST')
    try:
        with urlopen(request,timeout=20) as response:
            ok=response.status==200 and json.load(response).get('ok') is True
        return ok,'delivered' if ok else 'rejected'
    except Exception as error:
        # Never log exception strings: Telegram URLs contain the bot token.
        return False,type(error).__name__


def notify(report,outcome,ledger,sender=send):
    pending=[(key,text) for key,text in alerts(report,outcome) if key not in ledger]
    result=dict(pending=len(pending),sent=0,status='no_new_alerts')
    if not pending:return result
    repository=os.environ['GITHUB_REPOSITORY'];run_id=os.environ['GITHUB_RUN_ID']
    lines=['Pipelinewaarschuwing — '+str(len(pending))+' melding(en)','']
    for _,text in pending[:10]:lines.append('• '+text)
    if len(pending)>10:lines.append('En '+str(len(pending)-10)+' andere meldingen; zie het volledige overzicht.')
    lines+=['','Overzicht: https://github.com/'+repository+'/actions/runs/'+run_id]
    ok,status=sender('\n'.join(lines))
    result['status']=status
    if ok:
        stamp=datetime.now(timezone.utc).isoformat()
        for key,_ in pending:ledger[key]=stamp
        if len(ledger)>2000:
            keep=sorted(ledger,key=ledger.get)[-2000:]
            for key in list(ledger):
                if key not in keep:del ledger[key]
        result['sent']=len(pending)
    return result


def main():
    report=json.loads(REPORT.read_text()) if REPORT.exists() else {}
    ledger=json.loads(LEDGER.read_text()) if LEDGER.exists() else {}
    result=notify(report,os.getenv('PIPELINE_OUTCOME','success'),ledger)
    LEDGER.parent.mkdir(parents=True,exist_ok=True)
    LEDGER.write_text(json.dumps(ledger,indent=2)+'\n')
    output=Path('results/pipeline_alerts.json');output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(result,indent=2)+'\n')
    print('Telegram-status: '+result['status']+'; nieuwe meldingen bevestigd: '+str(result['sent']))
    if result['pending'] and not result['sent']:
        print('::warning::Telegram-waarschuwing niet bevestigd: '+result['status'])
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as summary:
            summary.write('\nTelegram: **'+result['status']+'**, '+str(result['sent'])+' nieuwe meldingen bevestigd.\n')


if __name__=='__main__':main()
