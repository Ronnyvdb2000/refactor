"""Run the actual VCP source calculation on an isolated R2 copy, without delivery."""
import argparse
import json
import os
from pathlib import Path
import time
import traceback

from common.backtest_storage import MARKER, R2Store, store
from common.project_checkpoint import fingerprint
from common.project_db import connect, current_runtime
from common.project_journal import Journal
from maintenance.project_r2_paper_probe import discard

REQUEST = Path('config/project_r2_source_probe_request.json')
CONFIG = Path('results/project-r2-source-probe-config.json')
REPORT = Path('results/project_r2_source_probe.json')


def save(report):
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2)+'\n')


def state():
    conn = connect()
    try:
        conn.set_session(readonly=True)
        return {name: fingerprint(conn, name) for name in ('selecties','sel_par')}
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('snapshot','write','discard','verify'))
    mode = parser.parse_args().mode
    request = json.loads(REQUEST.read_text())
    if request['mode'] != 'verify':
        raise ValueError('Explicit isolated source probe request required')
    run = os.environ['GITHUB_RUN_ID']
    if not run.isdigit():
        raise ValueError('A numeric probe run id is required')
    namespace = 'project/v1/probes/'+run
    if mode == 'discard':
        discard()
        return
    if mode == 'snapshot':
        objects = store()
        reference = request['checkpoint_reference']
        reference[MARKER].setdefault('bucket',objects.bucket)
        manifests = R2Store(objects.client,objects.bucket,'project/v1/manifests')
        manifest = manifests.read(reference)
        if manifest.get('phase') != 'shadow_verified':
            raise ValueError('Verified baseline checkpoint required')
        journal = Journal(R2Store(objects.client,objects.bucket,namespace+'/transactions'),namespace)
        journal.initialize(reference[MARKER]['sha256'],reference)
        CONFIG.parent.mkdir(parents=True,exist_ok=True)
        CONFIG.write_text(json.dumps(dict(backend='r2',namespace=namespace,checkpoint_reference=reference)))
        save(dict(status='snapshot_verified',namespace=namespace,source_modified=False,
                  production_head_modified=False,production_input_released=False,
                  external_notifications_sent=0,source_module='strats.bot_00vcp'))
        return
    runtime = current_runtime()
    if (os.getenv('PROJECT_DB_BACKEND') != 'r2' or runtime is None
            or runtime.journal.key != namespace+'/head.json'):
        raise RuntimeError('Source probe requires this run isolated prepared runtime')
    if any(os.getenv(key) for key in ('EMAIL_USER','EMAIL_PASS','EMAIL_RECEIVER',
                                    'TELEGRAM_TOKEN','TELEGRAM_CHAT_ID')):
        raise ValueError('Isolated source probe must not receive delivery credentials')
    report = json.loads(REPORT.read_text())
    started = time.monotonic()
    try:
        if mode == 'write':
            from common.yahoo import download_workers, history_batch_budget
            report.update(before=state(),download_workers=download_workers(),
                          batch_budget=history_batch_budget())
            save(report)
            from strats.bot_00vcp import run_live_engine
            # Use the actual source calculation, storage guards and data limits.
            # Delivery is explicitly disabled, never acknowledged by a fake sender.
            run_live_engine(notify=False)
            payload = json.loads(Path('vcp_signals.json').read_text())
            if payload['notifications_enabled'] is not False:
                raise ValueError('Source probe unexpectedly enabled notifications')
            report.update(status='source_stored_waiting_restart',source_result=payload,after=state())
            if report['before']['sel_par'] != report['after']['sel_par']:
                raise ValueError('Source scan unexpectedly changed model inputs')
        else:
            if report['status'] != 'source_stored_waiting_restart':
                raise ValueError('Stored source execution required before restart comparison')
            if state() != report['after']:
                raise ValueError('Recovered source selections differ from confirmed execution')
            report['status'] = 'verified_isolated_source_execution'
        report[mode+'_seconds'] = round(time.monotonic()-started,3)
        save(report)
    except BaseException as error:
        report.update(status='failed',failed_mode=mode,error_type=type(error).__name__,
                      error_frames=[dict(file=Path(frame.filename).name,function=frame.name,line=frame.lineno)
                                    for frame in traceback.extract_tb(error.__traceback__)[-8:]])
        save(report)
        raise RuntimeError('Isolated source execution failed; inspect redacted report') from None


if __name__ == '__main__':
    main()
