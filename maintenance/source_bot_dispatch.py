"""Resume due paused cycles; this controller never declares a cycle completed."""
import argparse
import json
import time
from pathlib import Path
import os
from urllib.request import Request, urlopen

from maintenance.source_bot import BOTS
from common.source_policy import load_source_suspensions


def enabled_bots():
    suspended = {row['workflow'] for row in load_source_suspensions()}
    return [bot for bot, value in BOTS.items() if value[1] not in suspended]


def dispatch(conn, repository, token, sha, opener=urlopen):
    enabled = enabled_bots()
    if not enabled:
        return False
    with conn.cursor() as cur:
        # Reserve a dispatch window transactionally before contacting GitHub.
        cur.execute("SELECT cycle_id,bot,source_sha FROM public.source_bot_cycles WHERE status='paused' AND bot=ANY(%s) AND next_allowed_at<=now() AND (source_sha=%s OR bot='hoogl') AND NOT EXISTS (SELECT 1 FROM public.source_bot_cycles b WHERE b.detail LIKE 'Yahoo-limiet%%' AND b.next_allowed_at>now()) AND NOT (detail='Hervatting aangevraagd' AND updated_at > now()-interval '30 minutes') ORDER BY updated_at FOR UPDATE SKIP LOCKED LIMIT 1", (enabled, sha))
        row = cur.fetchone()
        if not row:
            return False
        cycle, bot, source_sha = row
        cur.execute("UPDATE public.source_bot_cycles SET detail='Hervatting aangevraagd',updated_at=now() WHERE cycle_id=%s", (cycle,))
    conn.commit()
    inputs = {'cycle_id': cycle}
    if bot == 'hoogl':
        inputs['source_sha'] = source_sha
    request = Request(f'https://api.github.com/repos/{repository}/actions/workflows/{BOTS[bot][1]}/dispatches',
                      data=json.dumps({'ref': 'main', 'inputs': inputs}).encode(),
                      headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                               'Content-Type': 'application/json'}, method='POST')
    with opener(request, timeout=30) as response:
        if response.status != 204:
            raise RuntimeError('GitHub heeft hervatting niet bevestigd')
    print(f'Hervatting aangevraagd: {cycle}')
    return True


def report(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT bot,status,processed,total,next_allowed_at,detail FROM public.source_bot_cycles ORDER BY bot,updated_at DESC")
        rows = cur.fetchall()
    lines = ['| Bot | Status | Verwerkt | Mag hervatten vanaf | Reden |',
             '|---|---|---:|---|---|']
    for bot, status, processed, total, due, detail in rows:
        # All values are operational metadata, never credentials or raw market data.
        reason = detail.replace('|', '/').replace('\n', ' ')
        lines.append(f'| {bot} | {status} | {processed}/{total} | {due.isoformat()} | {reason} |')
    summary = '\n'.join(lines) + '\n'
    print(summary, flush=True)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as stream:
            stream.write(summary)


def controller(conn, repository, token, sha, *, watch_seconds=180,
               opener=urlopen, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + watch_seconds
    total = 0
    while True:
        # At most one open cycle per bot; dispatch both eligible bots in one pass.
        for _ in BOTS:
            if dispatch(conn, repository, token, sha, opener):
                total += 1
            else:
                break
        if total or clock() >= deadline:
            break
        with conn.cursor() as cur:
            cur.execute("SELECT EXISTS(SELECT 1 FROM public.source_bot_cycles WHERE status='paused' AND bot=ANY(%s) AND source_sha=%s AND next_allowed_at>now() AND next_allowed_at<=now()+interval '3 minutes' AND detail<>'Hervatting aangevraagd') AND NOT EXISTS(SELECT 1 FROM public.source_bot_cycles WHERE detail LIKE 'Yahoo-limiet%%' AND next_allowed_at>now())", (enabled_bots(), sha))
            wait = cur.fetchone()[0]
        conn.commit()
        if not wait:
            break
        sleep(min(30, max(0, deadline-clock())))
    report(conn)
    return total


def wake(repository, token, opener=urlopen):
    """Use the explicit dispatch event supported for workflow-created runs."""
    request = Request(f'https://api.github.com/repos/{repository}/actions/workflows/source_bot_controller.yml/dispatches',
                      data=json.dumps({'ref': 'main'}).encode(),
                      headers={'Authorization': 'Bearer ' + token,
                               'Accept': 'application/vnd.github+json',
                               'Content-Type': 'application/json'}, method='POST')
    with opener(request, timeout=30) as response:
        if response.status != 204:
            raise RuntimeError('GitHub heeft de regelcontrole niet bevestigd')
    print('Volgende regelcontrole aangevraagd', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wake', action='store_true')
    args = parser.parse_args()
    if args.wake:
        wake(os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'])
        return
    from common.project_db import connect
    with connect(connect_timeout=30) as conn:
        controller(conn, os.environ['GITHUB_REPOSITORY'], os.environ['GH_TOKEN'], os.environ['GITHUB_SHA'])


if __name__ == '__main__':
    main()
