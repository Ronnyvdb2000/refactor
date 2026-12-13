"""Report immutable parameter artifacts without opening the project database."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import quote

from common.notify import send_telegram_report


def build_cards(directory):
    """Preview saved selections, grouped by ticker/date; never infer confidence."""
    directory = Path(directory)
    # Apply the same publication and empty-input checks as the delivery route.
    build_report(directory)
    cards = {}
    for horizon in ('5d', '10d', '20d', '30d', '60d'):
        path = directory / f'a_par_model_{horizon}_picks.json'
        if not path.exists():
            continue
        for rank, row in enumerate(json.loads(path.read_text())[:10], 1):
            ticker, day = str(row['ticker']), str(row['datum'])[:10]
            card = cards.setdefault((ticker, day), dict(
                ticker=ticker, selection_date=day, model='A Parameter-model',
                horizons=[], validity='not_assessed',
                evidence=[], risks=[],
                limitations=['Geen vastgelegde argumenten of risicoanalyse in picks.',
                             'Koersdatum en actuele geldigheid niet bevestigd.']))
            card['horizons'].append(dict(horizon=horizon, rank=rank,
                score=row['score'], selection_price=row.get('koers'), source_file=path.name))
    return list(cards.values())


def render_cards(cards):
    lines = ['A Parameter-model — proefkaarten',
             'Scores zijn geen winstkansen; horizons worden afzonderlijk weergegeven.',
             'Koersen zijn in de lokale beursnotering; geen USD-conversie.', '']
    for card in cards:
        lines.append(f"{card['ticker']} | selectiedatum {card['selection_date']}")
        for item in card['horizons']:
            lines.append(f"  {item['horizon']}: rang {item['rank']} | score {float(item['score']):+.3f} | koers {item['selection_price']}")
        lines.extend(card['limitations'])
        lines.extend([f'https://finance.yahoo.com/quote/{quote(card["ticker"], safe="")}/', ''])
    return '\n'.join(lines)


def save_card_preview(directory):
    """Write a local preview alongside its source artifacts, without delivery."""
    directory = Path(directory)
    cards = build_cards(directory)
    receipt = json.loads((directory / 'project_r2_daily_parameter.json').read_text())
    manifest_path = directory / 'parameter_feature_build.json'
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
    payload = dict(schema_version=1, preview_only=True, cards=cards,
                   publication_receipt=receipt, feature_manifest=manifest,
                   source_run_id=os.getenv('GITHUB_RUN_ID'), source_sha=os.getenv('GITHUB_SHA'))
    (directory / 'parameter_cards_preview.json').write_text(
        json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2)+'\n')
    text = render_cards(cards)
    if manifest and manifest.get('readiness', {}).get('source_coverage', {}).get('status') == 'partial':
        text = 'Brondekking gedeeltelijk: uitsluitend beschikbare geldige selecties.\n\n'+text
    (directory / 'parameter_cards_preview.md').write_text(text+'\n')
    return text


def build_report(directory, *, dry_run=False):
    directory = Path(directory)
    receipt = json.loads((directory / 'project_r2_daily_parameter.json').read_text())
    if receipt.get('step') != 'parameter' or receipt.get('status') != 'completed':
        raise ValueError('Parameter publication did not complete')
    title = 'berekende picks (zonder databaseopslag)' if dry_run else 'opgeslagen picks'
    lines = [f'A Parameter-model — {title}',
             'Koersen zijn in de lokale beursnotering; geen USD-conversie.', '']
    manifest_path = directory / 'parameter_feature_build.json'
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        if manifest.get('readiness', {}).get('source_coverage', {}).get('status') == 'partial':
            lines.extend(['Brondekking gedeeltelijk: uitsluitend beschikbare geldige selecties.', ''])
    found = False
    for horizon in ('5d', '10d', '20d', '30d', '60d'):
        path = directory / f'a_par_model_{horizon}_picks.json'
        if not path.exists():
            continue
        rows = json.loads(path.read_text())
        if not rows:
            continue
        found = True
        lines.append(f'Horizon {horizon} — {str(rows[0]["datum"])[:10]}')
        for rank, row in enumerate(rows[:10], 1):
            ticker = str(row['ticker'])
            lines.append(f'{rank}. {ticker} | score {float(row["score"]):+.3f} | '
                         f'koers {row.get("koers")} | https://finance.yahoo.com/quote/{quote(ticker, safe="")}/')
        lines.append('')
    if not found:
        raise ValueError('No saved parameter picks to report; scoring is not repeated')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', default='results')
    parser.add_argument('--preview-cards', action='store_true',
                        help='Save JSON/Markdown trial cards without sending messages')
    parser.add_argument('--send-preview', action='store_true',
                        help='Also send the trial cards to the configured Telegram chat')
    args = parser.parse_args()
    if args.send_preview and not args.preview_cards:
        parser.error('--send-preview requires --preview-cards')
    if args.preview_cards:
        report = save_card_preview(args.directory)
        print(report)
        if args.send_preview:
            if not send_telegram_report(report):
                raise RuntimeError('Parameter card preview delivery incomplete; check Telegram before retrying')
            print('Parameter card preview delivery confirmed', flush=True)
        return
    if not send_telegram_report(build_report(args.directory, dry_run=os.getenv('INPUT_GEEN_DB') == 'true')):
        raise RuntimeError('Parameter report delivery incomplete; do not rerun scoring')
    print('Parameter report delivery confirmed', flush=True)


if __name__ == '__main__':
    main()
