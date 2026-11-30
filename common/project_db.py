"""Explicit project connection boundary; durable R2 writes are not enabled yet."""
import os

import psycopg2


def connect(dsn=None, **kwargs):
    """Return the native connection, preserving its transaction semantics.

    Reject an unfinished backend before opening any connection. In particular,
    an R2 configuration must never silently write back to Supabase.
    """
    backend = os.environ.get('PROJECT_DB_BACKEND', 'supabase').strip().lower()
    if backend != 'supabase':
        raise RuntimeError('PROJECT_DB_BACKEND is not enabled: durable project R2 commits are required')
    if dsn is None:
        dsn = os.environ.get('SUPABASE_DB_URL', '').strip().strip('"').strip("'")
        if not dsn:
            raise RuntimeError('SUPABASE_DB_URL ontbreekt')
    return psycopg2.connect(dsn, **kwargs)
