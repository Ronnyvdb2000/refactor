"""Stage explicitly requested historical selections; never release live scoring."""
from datetime import date, datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys


REQUEST = Path('config/sel_par_recovery_request.json')
MAX_ENRICHMENT_PASSES = 2


def requested_days(request, today):
    if request.get('mode') != 'historical_stage_only':
        raise ValueError('Alleen afgeschermd historisch herstel toegestaan')
    days = [date.fromisoformat(value) for value in request['cutoffs']]
    if not days or len(days) > 7 or len(set(days)) != len(days) or any(day >= today for day in days):
        raise ValueError('Geef één tot zeven unieke, afgesloten selectiedagen op')
    return sorted(days)


def run_refresh(command, *, check):
    from common.project_db import current_runtime, configured_backend
    runtime = current_runtime()
    if runtime is None:
        if configured_backend() == 'r2':
            raise RuntimeError('Historical recovery requires a prepared R2 runtime')
        return subprocess.run(command, check=check)
    if command[:3] != [sys.executable, '-m', 'maintenance.refresh_sel_par']:
        raise ValueError('Historical recovery only executes the reviewed refresh module')
    from maintenance.project_r2_run import execute
    code = 0
    try:
        execute(command[2], command[3:], runtime.dsn)
    except SystemExit as error:
        code = error.code if isinstance(error.code, int) else 1
    if code and check:
        raise subprocess.CalledProcessError(code, command)
    return subprocess.CompletedProcess(command, code)


def recover(request, today, runner=None):
    runner = run_refresh if runner is None else runner
    days = requested_days(request,today)
    output = Path('results/sel_par_recovery')
    output.mkdir(parents=True,exist_ok=True)
    report = dict(request_id=request['request_id'],mode=request['mode'],seeded=[],attempts=[],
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
        for attempt in range(1, MAX_ENRICHMENT_PASSES+1):
            current=Path('results/sel_par_refresh.json')
            current.unlink(missing_ok=True)  # A failed launch cannot reuse a seed report.
            try:
                runner([sys.executable,'-m','maintenance.refresh_sel_par','--cutoff',str(days[-1]),
                        '--stage-only','--wait-minutes','0'],check=True)
            except subprocess.CalledProcessError:
                payload=json.loads(current.read_text()) if current.exists() else {}
                enrichment=payload.get('enrichment',{})
                report['attempts'].append(dict(attempt=attempt,enrichment=enrichment))
                if current.exists():shutil.copyfile(current,output/f'enrich_{attempt}.json')
                save()
                # Only continue a confirmed, error-free ticker-count stop. Never
                # automatically retry provider, time-budget, DB or launch errors.
                can_continue=(payload.get('status')=='failed'
                    and payload.get('error_type')=='SystemExit'
                    and payload.get('selecties_tot')==str(days[-1])
                    and enrichment.get('stop_reason')=='ticker_limit'
                    and enrichment.get('errors')==[]
                    and type(enrichment.get('deferred')) is int and enrichment['deferred']>0
                    and type(enrichment.get('tickers_processed')) is int
                    and enrichment['tickers_processed']>0)
                if not can_continue or attempt==MAX_ENRICHMENT_PASSES:raise
                print(f'Historisch herstel hervat na tickerlimiet; poging {attempt+1}/'
                      f'{MAX_ENRICHMENT_PASSES}, {enrichment["deferred"]} tickers uitgesteld',flush=True)
                continue
            if current.exists():
                payload=json.loads(current.read_text())
                report['attempts'].append(dict(attempt=attempt,enrichment=payload.get('enrichment',{})))
                shutil.copyfile(current,output/f'enrich_{attempt}.json')
            save()
            break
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
