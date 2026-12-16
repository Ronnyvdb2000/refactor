"""Read-only source privilege archive and separate isolated cold recovery."""
import argparse
import json
import os
from pathlib import Path

from common.project_configuration import backend
from common.project_checkpoint import validate_local
from common.project_privileges import capture,recover

REQUEST=Path('config/project_r2_privilege_probe_request.json')
REFERENCE=Path('results/project_r2_privilege_reference.json')
REPORT=Path('results/project_r2_privilege_probe.json')


def run(mode):
    request=json.loads(REQUEST.read_text())
    if (request.get('mode')!='verify' or request.get('production_activation') is not False
            or request.get('external_notifications') is not False):
        raise ValueError('Explicit isolated privilege probe required')
    if backend(json.loads(Path('config/project_runtime.json').read_text()),production=True)!='supabase':
        raise ValueError('Expected pre-activation backend')
    if any(os.getenv(k) for k in ('TELEGRAM_TOKEN','TELEGRAM_CHAT_ID','EMAIL_USER','EMAIL_PASS','EMAIL_RECEIVER')):
        raise ValueError('Privilege probe must not receive delivery credentials')
    local=os.environ['LOCAL_PROJECT_VERIFY_DB_URL'];validate_local(local)
    if mode=='capture':
        reference=capture(os.environ['SUPABASE_DB_URL'],local)
        REFERENCE.parent.mkdir(exist_ok=True)
        REFERENCE.write_text(json.dumps(reference,indent=2)+'\n')
    elif mode=='recover':
        if os.getenv('SUPABASE_DB_URL'):raise ValueError('Cold recovery must not receive source DSN')
        result=recover(json.loads(REFERENCE.read_text()),local)
        REPORT.write_text(json.dumps(result,indent=2)+'\n')
    else:raise ValueError('Unknown privilege phase')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('mode',choices=('capture','recover'))
    mode=parser.parse_args().mode
    try:run(mode)
    except Exception as error:
        REPORT.parent.mkdir(exist_ok=True)
        REPORT.write_text(json.dumps(dict(status='failed',failed_mode=mode,error_type=type(error).__name__,
                                         source_modified=False,production_cutover_executed=False))+'\n')
        raise RuntimeError('Isolated privilege recovery failed; inspect redacted report') from None
    print('Privilege probe phase '+mode+' completed',flush=True)


if __name__=='__main__':main()
