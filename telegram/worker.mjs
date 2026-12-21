// A private, read-only Telegram command endpoint. No database or bot token here.
const KEY = 'telegram/model-selections/latest.json';
const stamp = value => {
  const date = new Date(value);
  return value && Number.isFinite(date.getTime()) ? new Intl.DateTimeFormat('nl-BE', {timeZone:'Europe/Brussels',dateStyle:'short',timeStyle:'short'}).format(date) : 'onbekend';
};
const score = value => typeof value === 'number' && Number.isFinite(value) ? new Intl.NumberFormat('nl-BE', {maximumFractionDigits:4}).format(value) : 'onbekend';
const state = value => ({success:'voltooid', failure:'mislukt', cancelled:'geannuleerd', skipped:'overgeslagen', in_progress:'actief', queued:'in wachtrij', timed_out:'tijdslimiet'}[value] || value || 'onbekend');
const button = m => `📈 ${m.label}${m.horizon ? ` · ${m.horizon}d` : ''}${m.target ? ` · ${{forward_return_rank:'rendementsrang',model_score:'modelscores'}[m.target] || m.target}` : ''}`;
const clean = value => String(value ?? 'onbekend').replace(/[\r\n]/g, ' ');
export function render(snapshot, index = null) {
  const models = snapshot.models;
  if (!Array.isArray(models)) throw new Error('Invalid snapshot');
  if (index === null) {
    const lines = ['📊 Modelselecties', `Rapport ververst: ${stamp(snapshot.generated_at)} (Belgische tijd)`];
    const groups = new Map();
    for (const m of models) {
      const key = m.model || m.label;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(m);
    }
    for (const variants of groups.values()) {
      const m = variants[0];
      lines.push(`\n${clean(m.label)}`,
        `Laatste workflowpoging: ${stamp(m.last_run?.at)} · ${clean(state(m.last_run?.status))}`,
        ...(m.last_run?.reason ? [clean(m.last_run.reason)] : []),
        ...(m.last_run?.model_job_started_at ? [`Modeljob gestart: ${stamp(m.last_run.model_job_started_at)}`] : []));
      for (const variant of variants) {
        const target = variants.filter(v=>v.horizon === variant.horizon).length > 1 ? `${clean(variant.target)} · ` : '';
        lines.push(`${variant.horizon ? `${variant.horizon}d · ` : ''}${target}Selectiedatum: ${clean(variant.selection_date)}`,
          variant.status === 'stored_selection' ? `Selectie: ${variant.picks.map(p=>clean(p.ticker)+(p.strategy ? ` (${clean(p.strategy)})` : '')).join(', ') || 'leeg'}` : variant.status === 'research_only' ? 'Onderzoeksmodel; geen bevestigde live selectie.' : 'Nog geen bevestigde live selectie opgeslagen.');
      }
    }
    return lines.join('\n');
  }
  const m = models[index];
  if (!m) return 'Dit model staat niet in het huidige overzicht. Vraag /modellen opnieuw op.';
  return [`📈 ${clean(m.label)}${m.horizon ? ` · ${clean(m.horizon)}d` : ''}`,
    ...(m.version ? [`Modelversie: ${clean(m.version)}`] : []),
    `Laatste workflowpoging: ${stamp(m.last_run?.at)} · ${clean(state(m.last_run?.status))}`,
    ...(m.last_run?.reason ? [clean(m.last_run.reason)] : []),
    ...(m.last_run?.model_job_started_at ? [`Modeljob gestart: ${stamp(m.last_run.model_job_started_at)}`] : []),
    ...(m.selection_date ? [`Selectiedatum: ${clean(m.selection_date)}`] : []),
    ...(m.selection_recorded_at ? [`Selectie opgeslagen: ${stamp(m.selection_recorded_at)}`] : []),
    ...(m.picks.length ? ['Scores zijn modelspecifiek; onderling niet rechtstreeks vergelijkbaar.'] : []),
    ...m.picks.map(p=>`${p.rank}. ${clean(p.ticker)} · score ${score(p.score)}${p.strategy ? ` · strat ${clean(p.strategy)}` : ''}`),
    m.status !== 'stored_selection' ? 'Geen bevestigde live selectie beschikbaar.' : '',
    `Rapport ververst: ${stamp(snapshot.generated_at)} (Belgische tijd)`].join('\n');
}
export default {
  async fetch(request, env) {
    if (request.method !== 'POST') return new Response('Not found', {status:404});
    if (!env.WEBHOOK_SECRET || !env.TELEGRAM_CHAT_ID ||
        request.headers.get('X-Telegram-Bot-Api-Secret-Token') !== env.WEBHOOK_SECRET)
      return new Response('Forbidden',{status:403});
    if (Number(request.headers.get('content-length') || 0)>16384) return new Response('Too large',{status:413});
    const raw = await request.text();
    if (raw.length>16384) return new Response('Too large',{status:413});
    let update;
    try { update = JSON.parse(raw); } catch { return new Response('Bad request',{status:400}); }
    const message = update.message;
    if (!message || message.chat?.type !== 'private' || String(message.chat.id) !== String(env.TELEGRAM_CHAT_ID))
      return new Response('OK');
    const modelButton = String(message.text || '').startsWith('📈 ');
    const command = message.text === 'Overzicht modellen' ? '/modellen' : String(message.text || '').trim().split(/\s+/)[0].split('@')[0];
    if (!modelButton && !['/start','/overzicht','/modellen','/model'].includes(command)) return new Response('OK');
    let text;
    let keyboard = [[{text:'Overzicht modellen'}]];
    try {
      const object = await env.REPORTS.get(KEY);
      if (!object) text = 'Er is nog geen modelselectie-overzicht gepubliceerd. De modellen worden niet opnieuw berekend door dit verzoek.';
      else {
        if (object.size>1024*1024) throw new Error('Snapshot too large');
        const snapshot = await object.json();
        const at = Date.parse(snapshot.generated_at);
        if (!Number.isFinite(at) || at>Date.now()) throw new Error('Invalid timestamp');
        const arg = String(message.text).trim().split(/\s+/)[1];
        let index = null;
        if (modelButton) index = snapshot.models.findIndex(m=>button(m) === message.text);
        else if (command === '/model') index = snapshot.models.findIndex(m=>m.key === arg);
        for (const m of snapshot.models.slice(0,80)) keyboard.push([{text:button(m)}]);
        text = `Opgevraagd: ${stamp(new Date().toISOString())}\n\n`+render(snapshot,index);
        if (Date.now()-at>2*3600000) text = '⚠️ Dit rapport is meer dan 2 uur niet ververst. Hieronder staat het opgeslagen overzicht.\n\n'+text;
      }
    } catch { text = 'Het modelselectie-overzicht is tijdelijk niet leesbaar. Er is geen nieuwe selectie berekend.'; }
    if (text.length>3800) text = text.slice(0,3500)+'\n… Overzicht ingekort. Kies hieronder een modelknop voor de modeldetails.';
    return Response.json({method:'sendMessage',chat_id:message.chat.id,text,
      reply_markup:{keyboard,resize_keyboard:true},disable_web_page_preview:true});
  }
};
