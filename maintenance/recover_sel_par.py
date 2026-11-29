"""Stage explicitly requested historical selections; never release live scoring."""
from datetime import date, datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys


REQUEST = Path('config/sel_par_recovery_request.json')


def requested_days(request, today):
    if request.get('mode') != 'historical_stage_only':
        raise ValueError('Alleen afgeschermd historisch herstel toegestaan')
    days = [date.fromisoformat(value) for value in request['cutoffs']]
    if not days or len(days) > 7 or len(set(days)) != len(days) or any(day >= today for day in days):
        raise ValueError('Geef één tot zeven unieke, afgesloten selectiedagen op')
    return sorted(days)


def recover(request, today, runner=subprocess.run):
    days = requested_days(request,today)
    output = Path('results/sel_par_recovery')
    output.mkdir(parents=True,exist_ok=True)
    report = dict(request_id=request['request_id'],mode=request['mode'],seeded=[],
                  status='running',live_release_requested=False)
    def save():
        (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    save()
    try:
        # Seed all dates before provider work. A provider stop must not prevent
        # the next historical day's existing selections from being preserved.
        for day in days:
            command=[sys.executable,'-m','maintenance.refresh_sel_par','--cutoff',str(day),
                     '--stage-only','--seed-only','--wait-minutes','0']
            runner(command,check=True)
            shutil.copyfile('results/sel_par_refresh.json',output/f'seed_{day}.json')
            report['seeded'].append(str(day));save()
        runner([sys.executable,'-m','maintenance.refresh_sel_par','--cutoff',str(days[-1]),
                '--stage-only','--wait-minutes','0'],check=True)
        report['status']='historical_staged_not_released'
    except Exception:
        report['status']='partial_or_blocked'
        raise
    finally:
        current=Path('results/sel_par_refresh.json')
        if current.exists():
            shutil.copyfile(current,output/'latest_attempt.json')
        save()


def main():
    recover(json.loads(REQUEST.read_text()),datetime.now(timezone.utc).date())


if __name__=='__main__':
    main()
