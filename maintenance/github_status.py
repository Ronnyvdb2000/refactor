"""Bounded retries for read-only GitHub status requests, including body reads."""
from http.client import IncompleteRead, RemoteDisconnected
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


class StatusReadUnavailable(RuntimeError):
    """No complete status response was obtained; no command is implied."""


def read_json(request, *, opener=None, pause=None):
    if request.get_method() != 'GET' or request.data is not None:
        raise ValueError('Status retries are restricted to bodyless GET requests')
    opener = opener or urlopen
    pause = pause or time.sleep
    for attempt in range(3):
        try:
            # Reading and decoding belong to the same attempt as opening the URL.
            # Never keep partial bytes or append a partially received page.
            with opener(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            error.close()
            if error.code not in (429, 500, 502, 503, 504):
                raise
        except (IncompleteRead, RemoteDisconnected, URLError, TimeoutError,
                ConnectionError, json.JSONDecodeError):
            pass
        if attempt == 2:
            # Arbitrary exceptions/URLs can contain credentials. Keep this generic.
            raise StatusReadUnavailable('GitHub-status niet volledig ontvangen na drie pogingen') from None
        delay = 2 ** attempt
        print(f'GitHub-status tijdelijk onbereikbaar; nieuwe leespoging over {delay}s', flush=True)
        pause(delay)
