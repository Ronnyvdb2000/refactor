"""Resume due paused cycles; this controller never declares a cycle completed."""
import json
import os
from urllib.request import Request, urlopen

from maintenance.source_bot import BOTS


def dispatch(conn, repository, token, sha, opener=urlopen):
    with conn.cursor() as cur:
        # Reserve a dispatch window transactionally before contacting GitHub.
        cur.execute("SELECT cycle_id,bot FROM public.source_bot_cycles WHERE status='paused' AND next_allowed_at<=now() AND source_sha=%s AND NOT (detail='Hervatting aangevraagd' AND updated_at > now()-interval '30 minutes') ORDER BY updated_at FOR UPDATE SKIP LOCKED LIMIT 1", (sha,))
        row = cur.fetchone()
        if not row:
            return False
        cycle, bot = row
        cur.execute("UPDATE public.source_bot_cycles SET detail='Hervatting aangevraagd',updated_at=now() WHERE cycle_id=%s", (cycle,))
    conn.commit()
    request = Request(f'https://api.github.com/repos/{repository}/actions/workflows/{BOTS[bot][1]}/dispatches',
                      data=json.dumps({'ref': 'main', 'inputs': {'cycle_id': cycle}}).encode(),
                      headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                               'Content-Type': 'application/json'}, method='POST')
    with opener(request, timeout=30) as response:
        if response.status != 204:
            raise RuntimeError('GitHub heeft hervatting niet bevestigd')
    print(f'Hervatting aangevraagd: {cycle}')
    return True


def main():
    import psycopg2
    with psycopg2.connect(os.environ['SUPABASE_DB_URL'], connect_timeout=30) as conn:
        dispatch(conn, os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'], os.environ['GITHUB_SHA'])


if __name__ == '__main__':
    main()
