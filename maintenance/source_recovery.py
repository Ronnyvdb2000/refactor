"""Bounded fresh starts for explicitly reviewed source scanners.

Recovery is current data collection, never retrospective source coverage.
The central controller serializes and rechecks every command before dispatch.
"""
from datetime import datetime, timedelta
import re

PREFIX = 'Pipeline recovery | '


def moment(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def identity(run):
    title = run.get('display_title', '')
    match = re.match(r'^Pipeline recovery \| ([1-9][0-9]*):([12]) \| ', title)
    return (int(match[1]), int(match[2])) if match else None


def plan(config, runs, now, rules, repository):
    policy = rules.get('source_recovery', {})
    allowed = [name for name in policy.get('workflows', []) if name in config]
    if not allowed:
        return None
    if (policy['max_restarts'] != 2
            or not 1 <= policy['retry_delay_minutes'] <= 120
            or not 1 <= policy['window_hours'] <= 48):
        raise ValueError('Invalid reviewed source recovery policy')
    for workflow in allowed:
        rows = [r for r in runs if r.get('head_branch') == 'main'
                and r.get('head_repository', {}).get('full_name') == repository
                and r.get('path', '').split('/')[-1] == workflow]
        originals = [r for r in rows if not r.get('display_title', '').startswith(PREFIX)]
        if not originals:
            continue
        origin = max(originals, key=lambda r:(r['created_at'], r['id']))
        if (origin['status'] != 'completed' or origin.get('conclusion') == 'success'
                or not timedelta(0) <= now-moment(origin['created_at']) <= timedelta(hours=policy['window_hours'])):
            continue
        # A user cancellation is a stop, unless this particular original run was
        # explicitly authorized for recovery in the reviewed policy.
        if origin.get('conclusion') not in ('failure', 'timed_out'):
            if origin.get('conclusion') != 'cancelled' or origin['id'] not in policy.get('authorized_cancelled_runs', []):
                continue
        children = [r for r in rows if identity(r) and identity(r)[0] == origin['id']]
        item = dict(workflow=workflow, origin_run_id=origin['id'], status='waiting',
                    release_verified=False, historical_coverage_repaired=False)
        last = max(children, key=lambda r:(r['created_at'], r['id'])) if children else origin
        if children and last.get('conclusion') == 'success':
            return dict(item, status='recovered', recovery_run_id=last['id'])
        if any(r['status'] != 'completed' for r in rows):
            return dict(item, status='active')
        if children and last.get('conclusion') == 'cancelled':
            return dict(item, status='stopped', recovery_run_id=last['id'])
        spent = max(0, int(origin.get('run_attempt', 1))-1) + sum(int(r.get('run_attempt', 1)) for r in children)
        if spent >= policy['max_restarts']:
            return dict(item, status='exhausted', attempts=spent)
        if now < moment(last.get('updated_at', last['created_at'])) + timedelta(minutes=policy['retry_delay_minutes']):
            return item
        from common.source_calendar import closed_source_slot
        if closed_source_slot(workflow, now) is not None:
            continue  # Fresh price collection must not restart on a closed day.
        return dict(item, status='ready', attempt=spent+1)
    return None
