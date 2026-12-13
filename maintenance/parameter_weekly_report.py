"""Weekly Parameter cards from saved picks, archived before Telegram delivery."""
import argparse
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from common.backtest_storage import R2Store, store
from common.notify import send_telegram_report
from maintenance.parameter_report import build_cards, render_cards


def scheduled_slot(cron, now=None):
    """Two UTC schedules provide one 08:00 Brussels slot across DST."""
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo('Europe/Brussels'))
    utc_hour = 8 - int(now.utcoffset().total_seconds() // 3600)
    return now.weekday() == 0 and cron == f'0 {utc_hour} * * 1'


def build_weekly(directory, source, *, today=None):
    directory = Path(directory)
    today = today or datetime.now(ZoneInfo('Europe/Brussels')).date()
    cards = build_cards(directory)
    for card in cards:
        age = (today - date.fromisoformat(card['selection_date'])).days
        if not 0 <= age <= 7:
            raise ValueError('Saved Parameter picks are future dated or older than seven days')
    manifest_path = directory / 'parameter_feature_build.json'
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
    text = render_cards(cards).replace('A Parameter-model — proefkaarten',
                                      'A Parameter-model — weekoverzicht', 1)
    if manifest and manifest.get('readiness', {}).get('source_coverage', {}).get('status') == 'partial':
        text = 'Brondekking gedeeltelijk: uitsluitend beschikbare geldige selecties.\n\n' + text
    text += f"\nBronrun: https://github.com/{source['repository']}/actions/runs/{source['run_id']}\n"
    payload = dict(schema_version=1, report_type='parameter_weekly',
                   report_week=today.strftime('%G-W%V'), source=source, cards=cards,
                   feature_manifest=manifest,
                   publication_receipt=json.loads((directory / 'project_r2_daily_parameter.json').read_text()),
                   telegram_text=text)
    return payload


def deliver(payload, archive, directory):
    """Claim the week before sending; uncertain delivery requires manual review."""
    directory = Path(directory)
    reference = archive.write(payload)  # Includes immutable readback verification.
    (directory / 'parameter_weekly_r2.json').write_text(json.dumps(reference, indent=2)+'\n')
    claim_key = f"reports/parameter-cards/v1/weeks/{payload['report_week']}/claim.json"
    claim = dict(status='claimed_before_delivery', report=reference,
                 delivery_run_id=os.getenv('GITHUB_RUN_ID'))
    # Conditional claim prevents a rerun or second workflow from blindly resending.
    archive.client.put_object(Bucket=archive.bucket, Key=claim_key,
        Body=json.dumps(claim).encode(), ContentType='application/json', IfNoneMatch='*')
    if not send_telegram_report(payload['telegram_text']):
        raise RuntimeError('Weekly Telegram delivery incomplete or uncertain; inspect Telegram before manual recovery')
    receipt = dict(status='telegram_confirmed', report=reference,
                   delivery_run_id=os.getenv('GITHUB_RUN_ID'))
    archive.client.put_object(Bucket=archive.bucket,
        Key=claim_key.replace('claim.json', 'delivery.json'),
        Body=json.dumps(receipt).encode(), ContentType='application/json', IfNoneMatch='*')
    (directory / 'parameter_weekly_delivery.json').write_text(json.dumps(receipt, indent=2)+'\n')
    print('Weekly Parameter cards: R2 archive and Telegram delivery confirmed', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', default='parameter-results')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    root = Path(args.directory)
    source = json.loads((root / 'parameter_source.json').read_text())
    payload = build_weekly(root, source)
    (root / 'parameter_weekly_cards.json').write_text(json.dumps(payload, ensure_ascii=False,
        allow_nan=False, indent=2)+'\n')
    (root / 'parameter_weekly_cards.md').write_text(payload['telegram_text'])
    if args.dry_run:
        print('Weekly Parameter cards generated; dry run, no delivery or R2 writes')
        return
    base = store()
    deliver(payload, R2Store(base.client, base.bucket, 'reports/parameter-cards/v1/objects'), root)


if __name__ == '__main__':
    main()
