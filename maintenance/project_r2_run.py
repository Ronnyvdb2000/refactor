"""Run an application module inside an explicitly configured R2 runner."""
import argparse
import json
import os
from pathlib import Path
import re
import runpy
import sys

from common.backtest_storage import R2Store,store,MARKER
from common.project_journal import Journal
from common.project_runtime import prepared


def execute(module, arguments, local_dsn):
    if not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+',module):
        raise ValueError('A qualified application module is required')
    if not isinstance(arguments,list) or any(not isinstance(arg,str) for arg in arguments):
        raise ValueError('Module arguments must be a JSON list of strings')
    previous_url = os.environ.get('SUPABASE_DB_URL')
    previous_argv = sys.argv
    # Even a legacy direct connection can reach only this disposable database.
    # Committed writes bypassing the factory are detected at runtime shutdown.
    os.environ['SUPABASE_DB_URL'] = local_dsn
    sys.argv = [module,*arguments]
    try:
        try:
            runpy.run_module(module,run_name='__main__',alter_sys=True)
        except SystemExit as error:
            if error.code not in (None,0):
                raise
    finally:
        sys.argv = previous_argv
        if previous_url is None:
            os.environ.pop('SUPABASE_DB_URL',None)
        else:
            os.environ['SUPABASE_DB_URL'] = previous_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True)
    parser.add_argument('--module',required=True)
    parser.add_argument('--argv-json',default='[]')
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text())
    if config.get('backend') != 'r2' or os.getenv('PROJECT_DB_BACKEND') != 'r2':
        raise RuntimeError('Runner requires explicit R2 configuration; no backend fallback')
    arguments = json.loads(args.argv_json)
    namespace = config['namespace']
    base = store()
    journal = Journal(R2Store(base.client,base.bucket,namespace+'/transactions'),namespace)
    checkpoints = R2Store(base.client,base.bucket,'project/v1/manifests')
    reference = config['checkpoint_reference']
    reference[MARKER].setdefault('bucket',base.bucket)
    with prepared(os.environ['LOCAL_PROJECT_VERIFY_DB_URL'],journal,reference,checkpoints) as runtime:
        execute(args.module,arguments,runtime.dsn)


if __name__ == '__main__':
    main()
