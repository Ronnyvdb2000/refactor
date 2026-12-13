"""Present stored backtests without training, price fetching or project DB reads."""
import argparse
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re

LABELS = {'a_par:a_par_model_v1': 'Parameter',
          'xgboostV3:walk_forward_abs': 'XGBoost V3',
          'lightgbmV2:walk_forward_abs': 'LightGBM V2',
          'catboostV1:walk_forward_abs': 'CatBoost V1',
          'elastic_net:walk_forward_return_v1': 'Elastic Net',
          'extra_trees:walk_forward_return_v1': 'Extra Trees',
          'equal_universe': 'Gelijkgewogen kandidaten'}
FIELDS = 'run_key,status,config,result,source_sha,updated_at'


def numeric(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        value = Decimal(str(value))
        return value if value.is_finite() else None
    except InvalidOperation:
        return None


def excess(books, name):
    own, index = books.get(name, {}), books.get('benchmark', {})
    if not own.get('valued_through') or own.get('valued_through') != index.get('valued_through'):
        return None
    a, b = numeric(own.get('net_return_pct')), numeric(index.get('net_return_pct'))
    return a-b if a is not None and b is not None else None


def display(value, suffix='', signed=False):
    value = numeric(value)
    return '—' if value is None else format(value, '+.2f' if signed else '.2f') + suffix


def currency(row):
    return row['result'].get('currency') or row['config'].get('currency') or 'USD'


def benchmark(row):
    return row['result'].get('benchmark') or row['config'].get('benchmark') or 'SPY'


def label(row, name):
    return ('Indexproxy '+benchmark(row)) if name == 'benchmark' else LABELS.get(name, name)


def escape(text):
    return str(text).replace('|', '\\|').replace('\n', ' ').replace('\r', ' ')


def markdown(row):
    r, c = row.get('result') or {}, row['config']
    books = r.get('books') or {}
    complete = row['status'] == 'complete'
    lines = [f"## {escape(row['run_key'])}", '',
             f"Status: **{escape(row['status'])}** — " + ('afgeronde berekening.' if complete else '**tussentijdse of ontbrekende uitkomst**.'), '',
             f"Horizon: {escape(c.get('horizon', '?'))} handelsdagen; valuta: {currency(row)}; "
             f"startkapitaal: {display(c.get('initial_cash'))} per portefeuille.",
             f"Beleggingsperiode: {escape(r.get('valuation_start') or 'onbekend')} t/m {escape(r.get('valuation_end') or 'onbekend')}.",
             f"Afgesloten perioden: {r.get('closed_batches', 0)}/{r.get('planned_batches', '?')}; "
             f"vereist voor de bestaande historiecontrole: {r.get('required_batches', 'niet vastgelegd')}.", '',
             '| Model / portefeuille | Netto rendement | Verschil index (pp) | Max. terugval | Eindwaarde | Gewaardeerd t/m |',
             '| --- | ---: | ---: | ---: | ---: | --- |']
    for name in sorted(books, key=lambda n: (n in ('equal_universe', 'benchmark'), n)):
        b = books[name]
        delta = None if name == 'benchmark' else excess(books, name)
        lines.append('| '+ ' | '.join([escape(label(row, name)),
            display(b.get('net_return_pct'), '%', True), display(delta, signed=True),
            display(b.get('max_drawdown_pct'), '%'), display(b.get('ending_equity')),
            escape(b.get('valued_through') or 'onbekend')]) + ' |')
    if not books:
        lines += ['', '**Geen geldige rendementsberekening beschikbaar; ontbrekende cijfers zijn geen 0%.**']
    if not books.get('benchmark'):
        lines += ['', 'Indexresultaat ontbreekt; geen verschil met een index berekend.']
    elif any(excess(books, n) is None for n in books if n != 'benchmark'):
        lines += ['', 'Een indexverschil ontbreekt bij ontbrekende cijfers of afwijkende waarderingsdatums.']
    costs = {k:v for k,v in c.items() if any(t in k.lower() for t in ('commission','slippage','cost_bps','fx_bps'))}
    lines += ['', 'Kosten: netto volgens de opgeslagen proef; '+(json.dumps(costs, ensure_ascii=False) if costs else 'kostendetails staan in de opgeslagen configuratie.'),
              f"Overgeslagen instapmomenten: {len(r.get('skipped_cohorts') or [])}.",
              'Historische reconstructie; korte historie, later gereconstrueerde kenmerken en koersuitsluiting kunnen vertekenen. Geen bewezen toekomstige meerwaarde.',
              'Vergelijk uitsluitend modellen binnen dezelfde proef, valuta, horizon en meetperiode; afzonderlijke proeven vormen geen gezamenlijke ranglijst.',
              f"Broncommit: {escape(row.get('source_sha') or 'niet vastgelegd')}; bijgewerkt: {escape(row.get('updated_at') or 'onbekend')}."]
    if r.get('parent_run'):
        lines.append('Bronproef: '+escape(r['parent_run'])+'.')
    if r.get('reason'):
        lines.append('Toelichting: '+escape(r['reason']))
    return '\n'.join(lines)+'\n'


def telegram(row):
    r, c = row.get('result') or {}, row['config']
    books = r.get('books') or {}
    lines = ['📊 Opgeslagen backtestvergelijking', row['run_key'],
             f"Status: {row['status']}; {c.get('horizon', '?')} handelsdagen; {currency(row)}.",
             f"Periode: {r.get('valuation_start') or '?'} t/m {r.get('valuation_end') or '?'}. "
             f"Afgesloten: {r.get('closed_batches', 0)}/{r.get('planned_batches', '?')}.",
             'Netto inclusief kosten; verschil index in procentpunten.']
    for name, b in books.items():
        delta = '' if name == 'benchmark' else '; vs index '+display(excess(books, name), signed=True)+' pp'
        lines.append(f"{label(row, name)}: {display(b.get('net_return_pct'), '%', True)}{delta}; "
                     f"terugval {display(b.get('max_drawdown_pct'), '%')}; eind {display(b.get('ending_equity'))}.")
    if not books:
        lines.append('Geen geldige rendementsberekening; ontbrekende cijfers zijn geen 0%.')
    if row['status'] != 'complete':
        lines.append('Onvolledig: cijfers zijn tussentijds, geen definitieve uitslag.')
    lines += ['Elke proef heeft eigen kandidaten en periode; geen ranglijst tussen losse proeven.',
              'Historisch onderzoek; geen bewezen toekomstige meerwaarde. Detailoverzicht per mail.']
    text = '\n'.join(lines)
    if len(text.encode('utf-16-le'))//2 > 3900:
        raise ValueError('Backtestoverzicht past niet in één Telegrambericht')
    return text


def telegram_summary(rows):
    """One fixed 10-day focus; other horizons and risk details stay in email."""
    lines = ['📊 Modelvergelijking · 10 handelsdagen',
             'Netto rendement | verschil met index in procentpunten', '']
    by_family = {r['run_key'].split(':',1)[0]: r for r in rows}
    for family, region in [('ml_compare_10d','VS · USD'), ('europe_ml_10d','Europa · EUR')]:
        row = by_family.get(family)
        lines.append(region)
        if row is None:
            lines += ['Geen opgeslagen 10-daagse vergelijking.', '']
            continue
        result = row.get('result') or {}
        books = result.get('books') or {}
        index = books.get('benchmark') or {}
        lines.append('Index '+benchmark(row)+': '+display(index.get('net_return_pct'),'%',True).replace('.',','))
        for name in LABELS:
            if name == 'equal_universe' or name not in books:
                continue
            lines.append(LABELS[name]+': '+display(books[name].get('net_return_pct'),'%',True).replace('.',',')
                         +' | '+display(excess(books,name),' pp',True).replace('.',','))
        if not books:
            lines.append('Geen geldige rendementsberekening ('+row['status']+').')
        lines.append('Periode: '+str(result.get('valuation_start') or '?')+' – '+str(result.get('valuation_end') or '?'))
        lines.append('Afgesloten: '+str(result.get('closed_batches',0))+'/'+str(result.get('planned_batches','?'))
                     + (' · tussentijds' if row['status']!='complete' else ''))
        lines.append('')
    lines += ['+ pp = beter dan de index; − pp = slechter.',
              'Korte historische proef; geen bewezen toekomstige meerwaarde.',
              'Mail: alle horizons, terugvallen, eindwaardes en beperkingen.']
    text = '\n'.join(lines)
    if len(text.encode('utf-16-le'))//2 > 3900:
        raise ValueError('Kernoverzicht te lang voor één Telegrambericht')
    return text


def stem(key):
    return re.sub(r'[^a-zA-Z0-9_-]', '_', key)[:100]+'_'+hashlib.sha256(key.encode()).hexdigest()[:10]


def save(row, root=None, summary=True):
    root = Path(root or 'results/backtest-reports')
    root.mkdir(parents=True, exist_ok=True)
    path = root/(stem(row['run_key'])+'.md')
    text = markdown(row)
    path.write_text(text, encoding='utf-8')
    path.with_suffix('.json').write_text(json.dumps(row, indent=2, ensure_ascii=False, default=str, allow_nan=False)+'\n', encoding='utf-8')
    if summary and os.getenv('GITHUB_STEP_SUMMARY'):
        with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as out:
            out.write(text+'\n')
    return path


def export_run(conn, key):
    from psycopg2.extras import RealDictCursor
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f'SELECT {FIELDS} FROM public.research_backtests WHERE run_key=%s', (key,))
        row = cur.fetchone()
    if row:
        return save(row)
    raise ValueError('Geen opgeslagen backtestresultaat om te presenteren')


def latest_rows(conn):
    from psycopg2.extras import RealDictCursor
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f'SELECT {FIELDS} FROM public.research_backtests ORDER BY updated_at DESC,run_key LIMIT 201')
        rows = cur.fetchall()
    seen, latest = set(), []
    for row in rows[:200]:
        family = row['run_key'].split(':', 1)[0]
        if family not in seen:
            seen.add(family)
            latest.append(row)
    return latest, len(rows)>200


def export_stored(conn):
    rows, limited = latest_rows(conn)
    root = Path('results/backtest-reports')
    root.mkdir(parents=True, exist_ok=True)
    lines = ['# Opgeslagen backtests — overzicht', '',
             'Nieuwste opgeslagen poging per proeftype/horizon, ook bij fouten of onvoldoende historie. Geen nieuwe berekeningen.', '',
             '| Proef | Valuta | Horizon | Status | Periode | Afgesloten |',
             '| --- | --- | ---: | --- | --- | ---: |']
    for row in rows:
        path = save(row, root, summary=False)
        r = row.get('result') or {}
        lines.append(f"| [{escape(row['run_key'])}]({path.name}) | {currency(row)} | {row['config'].get('horizon', '?')} | "
                     f"{escape(row['status'])} | {r.get('valuation_start') or '?'} – {r.get('valuation_end') or '?'} | {r.get('closed_batches', 0)} |")
    if limited:
        lines += ['', '**Begrensd: slechts de 200 recentst bijgewerkte runs gecontroleerd; dit overzicht kan oudere proeftypes missen.**']
    if not rows:
        lines += ['', 'Geen opgeslagen backtests gevonden; geen resultaten verzonnen.']
    text = '\n'.join(lines)+'\n'
    (root/'index.md').write_text(text, encoding='utf-8')
    if os.getenv('GITHUB_STEP_SUMMARY'):
        # Artifact-relative links do not resolve from the run Summary; put the full tables there.
        with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as out:
            out.write('# Opgeslagen backtests\n\n'+('Overzicht begrensd tot 200 runs.\n\n' if limited else ''))
            out.write('\n'.join(markdown(row) for row in rows) or 'Geen opgeslagen backtests gevonden.\n')
    return rows, limited


def email_html(rows, limited=False):
    from html import escape as html_escape
    parts = ['<html><body><h2>Backtests: modellen tegenover de index</h2>',
             '<p>Opgeslagen resultaten; geen nieuwe training of koersophaling.</p>']
    if limited:
        parts.append('<p>Begrensd tot de 200 recentst bijgewerkte runs; mogelijk ontbreken oudere proeftypes.</p>')
    for row in rows:
        in_table = False
        for line in markdown(row).splitlines():
            if line.startswith('| ---'):
                continue
            if line.startswith('|'):
                if not in_table:
                    parts.append('<table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse">')
                    in_table = True
                    tag = 'th'
                else:
                    tag = 'td'
                cells = re.split(r'(?<!\\)\|', line[1:-1])
                parts.append('<tr>'+''.join('<'+tag+'>'+html_escape(c.strip().replace('\\|','|'))+'</'+tag+'>' for c in cells)+'</tr>')
                continue
            if in_table:
                parts.append('</table>')
                in_table = False
            if line.startswith('## '):
                parts.append('<h3>'+html_escape(line[3:])+'</h3>')
            elif line:
                parts.append('<p>'+html_escape(line)+'</p>')
        if in_table:
            parts.append('</table>')
    return ''.join(parts)+'</body></html>'


def send(rows, limited=False):
    from analyses.backtest_telegram import notify
    from common.research_r2 import connect
    from common.notify import send_email
    if not rows:
        raise ValueError('Geen resultaten om te versturen')
    # Only research SQL/locks/notice commits: no project/source connection is used.
    with connect('dbname=backtest_research') as conn:
        count = 0
        failures = []
        anchor = rows[0]
        def frozen(current):
            if any(current[k] != anchor[k] for k in ('run_key','status','config','result')):
                raise ValueError('Opgeslagen resultaat veranderde vóór verzending')
            return telegram_summary(rows)
        try:
            count = notify(conn, anchor['run_key'], os.getenv('TELEGRAM_TOKEN'), os.getenv('TELEGRAM_CHAT_ID'), formatter=frozen)
        except (ValueError, RuntimeError) as error:
            failures.append(anchor['run_key'])
            print('Telegram-kernoverzicht niet bevestigd: '+type(error).__name__, flush=True)
        if not all(os.getenv(k) for k in ('EMAIL_USER','EMAIL_PASS','EMAIL_RECEIVER')):
            raise ValueError('Mailinstellingen ontbreken; Telegramstatus blijft bewaard')
        body = 'Opgeslagen backtestresultaten; geen nieuwe training.\n\n'
        if limited:
            body += 'Begrensd tot de 200 recentst bijgewerkte runs; mogelijk ontbreken oudere proeftypes.\n\n'
        body += '\n'.join(markdown(row) for row in rows)
        def mail_sender(text, token, chat):
            # A missing SMTP confirmation is uncertain, not permission to resend blindly.
            return ('sent', None) if send_email('Backtests: modellen tegenover de index', email_html(rows,limited), html_body=True) else ('uncertain', None)
        email_count = notify(conn, rows[0]['run_key'], 'email', 'configured', sender=mail_sender,
                             formatter=lambda _: 'E-mailoverzicht backtests\n\n'+body)
        print(f'Bevestigd: {count} nieuwe Telegramberichten; {email_count} nieuwe e-mails.', flush=True)
        if failures:
            raise RuntimeError(f'{len(failures)} Telegramberichten niet bevestigd; mail is afzonderlijk verwerkt')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stored', action='store_true', required=True)
    parser.add_argument('--notify', action='store_true')
    args = parser.parse_args()
    from common.research_r2 import local_connection, materialize, Head
    with local_connection() as conn:
        materialize(conn, Head())
        conn.commit()
        conn.set_session(readonly=True)
        rows, limited = export_stored(conn)
    if args.notify:
        send(rows, limited)


if __name__ == '__main__':
    main()
