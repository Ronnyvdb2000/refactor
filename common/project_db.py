"""Explicit project connection boundary; R2 requires a prepared runner context."""
import os
import json
from pathlib import Path
from contextlib import contextmanager
from contextvars import ContextVar

import psycopg2


_runtime = ContextVar('project_database_runtime', default=None)
CONFIG = Path(__file__).resolve().parents[1] / 'config/project_runtime.json'


def configured_backend():
    from common.project_configuration import backend
    return backend(json.loads(CONFIG.read_text()), production=True)


@contextmanager
def runtime_session(runtime):
    """Bind an explicitly prepared runtime without changing global drivers."""
    if _runtime.get() is not None:
        raise RuntimeError('A project runtime is already bound')
    token = _runtime.set(runtime)
    try:
        yield runtime
    finally:
        _runtime.reset(token)


def current_runtime():
    """Return the explicitly bound runtime for coordinated in-process tasks."""
    return _runtime.get()


def connect(dsn=None, **kwargs):
    """Return the native connection, preserving its transaction semantics.

    Reject an unprepared backend before opening any connection. In particular,
    an R2 configuration must never silently write back to Supabase.
    """
    configured = configured_backend()
    backend = os.environ.get('PROJECT_DB_BACKEND', configured).strip().lower()
    if configured == 'r2' and backend != 'r2':
        raise RuntimeError('Supabase fallback is not enabled after R2 activation; explicit rollback is required')
    runtime = _runtime.get()
    if runtime is not None:
        if backend != 'r2':
            raise RuntimeError('Prepared project runtime requires explicit PROJECT_DB_BACKEND=r2')
        # Application DSNs identify the old logical project. They must never be
        # forwarded to a production server while this runtime is selected.
        return runtime.connect(**kwargs)
    if backend != 'supabase':
        raise RuntimeError('PROJECT_DB_BACKEND is not enabled: durable project R2 commits are required')
    if dsn is None:
        dsn = os.environ.get('SUPABASE_DB_URL', '').strip().strip('"').strip("'")
        if not dsn:
            raise RuntimeError('SUPABASE_DB_URL ontbreekt')
    return psycopg2.connect(dsn, **kwargs)
