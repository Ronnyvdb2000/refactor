import {test} from 'node:test';
import assert from 'node:assert/strict';
import worker,{render} from './worker.mjs';
const snapshot={generated_at:'2026-12-01T10:00:00Z',models:[{model:'a_par',label:'Parametermodel',horizon:10,status:'stored_selection',selection_date:'2026-11-30',last_run:{at:'2026-12-01T09:00:00Z',status:'failure'},picks:[{ticker:'AAA',score:.4,rank:1}]}]};
const env={WEBHOOK_SECRET:'secret',TELEGRAM_CHAT_ID:'42',REPORTS:{get:async()=>({size:100,json:async()=>snapshot})}};
const request=(text='/modellen',id=42,secret='secret',type='private')=>new Request('https://worker.test/',{method:'POST',headers:{'X-Telegram-Bot-Api-Secret-Token':secret},body:JSON.stringify({message:{chat:{id,type},text}})});
test('unauthorized webhook cannot read any reports',async()=>{
 let read=false;
 const response=await worker.fetch(request('/modellen',42,'bad'),{...env,REPORTS:{get:()=>{read=true;}}});
 assert.equal(response.status,403);assert.equal(read,false);
});
test('foreign or group chats do not receive model data',async()=>{
 for(const req of [request('/modellen',99),request('/modellen',42,'secret','group')]){
  const res=await worker.fetch(req,env);assert.equal(await res.text(),'OK');
 }
});
test('overview preserves model selection date and reports blocked run',async()=>{
 const result=await (await worker.fetch(request(),env)).json();
 assert.match(result.text,/AAA/);assert.match(result.text,/2026-11-30/);
 assert.match(result.text,/mislukt/);assert.match(result.text,/2 uur niet ververst/);
 assert.equal(result.method,'sendMessage');assert.equal(result.chat_id,42);
});
test('the visible keyboard button requests the overview',async()=>{
 const value=await(await worker.fetch(request('Overzicht modellen'),env)).json();assert.match(value.text,/AAA/);
});
test('missing snapshot still answers',async()=>{
 const result=await(await worker.fetch(request(),{...env,REPORTS:{get:async()=>null}})).json();
 assert.match(result.text,/nog geen modelselectie/);
});
test('model detail does not aggregate or compare model scores',()=>{
 assert.match(render(snapshot,0),/AAA/);assert.match(render(snapshot,0),/niet rechtstreeks vergelijkbaar/);
});

test('model buttons resolve by name and horizon, never stale list index',async()=>{
 const result=await(await worker.fetch(request('📈 Parametermodel · 10d'),env)).json();
 assert.match(result.text,/Scores zijn modelspecifiek/);assert.match(result.text,/AAA/);
 const missing=await(await worker.fetch(request('📈 Removed model'),env)).json();
 assert.match(missing.text,/niet in het huidige overzicht/);
});
test('blocked input is a workflow attempt, not a model execution',()=>{
 const report=structuredClone(snapshot);
 report.models[0].last_run={at:'2026-12-20T14:36:00Z',status:'failure',model_job_started:false,reason:'Invoercontrole mislukt; model niet gestart.'};
 const text=render(report);
 assert.match(text,/Laatste workflowpoging:/);
 assert.match(text,/Invoercontrole mislukt; model niet gestart/);
 assert.doesNotMatch(text,/Laatste modelrun:|Modeljob gestart:/);
 assert.match(text,/2026-11-30/);
 assert.equal(text.match(/Invoercontrole mislukt/g).length,1);
});
test('research-only models are explicitly labelled',()=>{
 assert.match(render({generated_at:snapshot.generated_at,models:[{label:'Meta-labelclassifier (onderzoek)',status:'research_only',picks:[]}]}),/Onderzoeksmodel/);
});
test('all model horizons retain their picks while sharing one workflow status',()=>{
 const report=structuredClone(snapshot);
 report.models=[5,10,20,30,60].map(h=>({...report.models[0],horizon:h,picks:[{ticker:`PICK${h}`}]}));
 report.models[0].last_run.reason='Workflow overgeslagen; model niet gestart.';
 const text=render(report);
 assert.equal(text.match(/Laatste workflowpoging:/g).length,1);
 for(const h of [5,10,20,30,60])assert.match(text,new RegExp(`PICK${h}`));
});

test('unavailable model details do not invent a horizon or score metadata',()=>{
 const report={generated_at:snapshot.generated_at,models:[{label:'CatBoost',status:'no_verified_selection',picks:[]}]};
 const text=render(report,0);
 assert.match(text,/Geen bevestigde live selectie/);
 assert.doesNotMatch(text,/onbekendd|Modelversie: onbekend|Selectiedatum: onbekend|Selectie opgeslagen: onbekend|Scores zijn/);
});
test('score presentation is compact without changing ordering or stored values',()=>{
 const report=structuredClone(snapshot);report.models[0].picks[0].score=0.262909604835376;
 const text=render(report,0);
 assert.match(text,/1\. AAA · score 0,2629/);
 assert.equal(report.models[0].picks[0].score,0.262909604835376);
});
test('a report three hours old warns even though it is less than a day old',async()=>{
 const report=structuredClone(snapshot);report.generated_at=new Date(Date.now()-3*3600000).toISOString();
 const value=await(await worker.fetch(request(),{...env,REPORTS:{get:async()=>({size:100,json:async()=>report})}})).json();
 assert.match(value.text,/meer dan 2 uur niet ververst/);
 report.generated_at=new Date(Date.now()-3600000).toISOString();
 const fresh=await(await worker.fetch(request(),{...env,REPORTS:{get:async()=>({size:100,json:async()=>report})}})).json();
 assert.doesNotMatch(fresh.text,/meer dan 2 uur niet ververst/);
});
