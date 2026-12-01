"""Preserve a prepared database context across model entrypoints on R2."""
import os
import re
import subprocess
import sys

from common.project_db import current_runtime


def run(command, *, check=False):
    backend=os.getenv('PROJECT_DB_BACKEND','supabase').strip().lower()
    if backend not in ('supabase','r2'):
        raise ValueError('Unknown project database backend')
    if backend == 'supabase':
        return subprocess.run(command,check=check)
    runtime = current_runtime()
    if runtime is None:
        raise RuntimeError('R2 model execution requires a prepared runtime; no child process started')
    if (not isinstance(command,list) or len(command)<3 or command[:2] != [sys.executable,'-m']
            or not re.fullmatch(r'(?:models|meta_models)\.[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*',command[2])
            or any(not isinstance(arg,str) for arg in command)):
        raise ValueError('Prepared model execution requires an explicit model module')
    from maintenance.project_r2_run import execute
    code = 0
    try:execute(command[2],command[3:],runtime.dsn)
    except SystemExit as error:
        code = error.code if isinstance(error.code,int) else 1
        if isinstance(error.code,str):print(error.code,file=sys.stderr)
    result = subprocess.CompletedProcess(command,code)
    if check and code:raise subprocess.CalledProcessError(code,command)
    return result
