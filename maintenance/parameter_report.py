"""Report immutable parameter artifacts without opening the project database."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import quote

from common.notify import send_telegram_report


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
    args = parser.parse_args()
    if not send_telegram_report(build_report(args.directory, dry_run=os.getenv('INPUT_GEEN_DB') == 'true')):
        raise RuntimeError('Parameter report delivery incomplete; do not rerun scoring')
    print('Parameter report delivery confirmed', flush=True)


if __name__ == '__main__':
    main()
