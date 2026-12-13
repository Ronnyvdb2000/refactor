"""Report an early model blockage or execution failure without database access."""
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen


def message(env):
    blocked = env.get('PREFLIGHT_RESULT') == 'failure'
    state = ('Geblokkeerd vóór modeluitvoering: feature-invoer of vroege controle niet geslaagd.'
             if blocked else 'Modelworkflow mislukt; controleer de mislukte stap in GitHub Actions.')
    return (env['GITHUB_WORKFLOW'] + '\n' + state + '\n'
            + env.get('GITHUB_SERVER_URL', 'https://github.com') + '/' + env['GITHUB_REPOSITORY']
            + '/actions/runs/' + env['GITHUB_RUN_ID'])


def main():
    text = message(os.environ)
    token, chat = os.getenv('TELEGRAM_TOKEN'), os.getenv('TELEGRAM_CHAT_ID')
    delivered = False
    if token and chat:
        request = Request(f'https://api.telegram.org/bot{token}/sendMessage',
                          data=json.dumps(dict(chat_id=chat, text=text,
                                               disable_web_page_preview=True)).encode(),
                          headers={'Content-Type': 'application/json'})
        try:
            with urlopen(request, timeout=20) as response:
                delivered = response.status == 200 and json.load(response).get('ok') is True
        except Exception:
            # Never log a credential-bearing URL or raw HTTP exception.
            pass
    status = 'Telegram-foutmelding bevestigd.' if delivered else 'Telegram-foutmelding niet bevestigd; zie Actions.'
    print(status, flush=True)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as summary:
            summary.write(text + '\n\n' + status + '\n')
    if not delivered:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
