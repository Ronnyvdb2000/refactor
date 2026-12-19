"""Eén bericht per run naar Telegram én mail. Faalt nooit (exit 0)."""
import os
from pathlib import Path


def main():
    if os.environ.get('INPUT_GEEN_NOTIFY') == 'true':
        print('geen_notify actief: niets verstuurd')
        return
    status = os.environ.get('CHECK_RESULT', 'onbekend')
    url = os.environ.get('RUN_URL', '')
    pad = Path('check-results/historie_check.md')
    inhoud = pad.read_text(encoding='utf-8') if pad.exists() else 'Geen resultaatbestand gevonden.'
    bericht = f'Historie-check: {status}\n{url}\n\n{inhoud}'
    try:
        from common.notify import send_email, send_telegram_report
        print('Telegram:', send_telegram_report(bericht))
        print('Mail:', send_email(f'Historie-check: {status}', bericht))
    except Exception as fout:  # nooit de run laten falen door een melding
        print(f'[WARN] melding mislukt: {fout}')


if __name__ == '__main__':
    main()
