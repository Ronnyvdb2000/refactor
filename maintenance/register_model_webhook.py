"""Explicit one-time registration; never replace an existing different webhook."""
import json
import os
from urllib.parse import urlparse
from urllib.request import Request, urlopen


def register(*, opener=urlopen):
    url = os.environ['TELEGRAM_MODELS_WEBHOOK_URL']
    if urlparse(url).scheme != 'https' or urlparse(url).username or urlparse(url).password:
        raise ValueError('Expected an HTTPS webhook URL without credentials')
    secret = os.environ['TELEGRAM_WEBHOOK_SECRET']
    import re
    if not re.fullmatch('[A-Za-z0-9_-]{32,256}', secret):
        raise ValueError('Use a webhook secret of 32..256 permitted characters')
    base = 'https://api.telegram.org/bot'+os.environ['TELEGRAM_TOKEN']+'/'
    def call(method, payload):
        request = Request(base+method, data=json.dumps(payload).encode(),
                          headers={'Content-Type':'application/json'},method='POST')
        try:
            with opener(request, timeout=20) as response:
                value = json.load(response)
        except Exception as error:
            raise RuntimeError('Telegram registration failed: '+type(error).__name__) from None
        if value.get('ok') is not True:
            raise RuntimeError('Telegram rejected webhook registration')
        return value.get('result')
    old = call('getWebhookInfo', {})
    if old.get('url') and old['url'] != url:
        raise ValueError('Another webhook is active; explicit review required before replacement')
    if call('setWebhook',dict(url=url,secret_token=secret,allowed_updates=['message'],
                             max_connections=1,drop_pending_updates=False)) is not True:
        raise RuntimeError('Webhook registration not confirmed')
    if call('getWebhookInfo',{}).get('url') != url:
        raise RuntimeError('Webhook URL verification failed')
    print('Telegram model webhook registration confirmed; send /modellen to test delivery.')


if __name__ == '__main__':
    register()
