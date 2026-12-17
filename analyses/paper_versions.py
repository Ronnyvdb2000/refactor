"""Independent trial namespaces using the preserved v2 measurement source."""
import hashlib
import importlib.util
from pathlib import Path
from psycopg2.extras import Json
from common.corporate_events import policy_hash

ACTIVE_VERSION = 4
ACTIVE_TRIAL = 'paper_10d_usd_v4'


def engine(version=ACTIVE_VERSION):
    if version not in (2,3,4):
        raise ValueError('Unsupported explicit paper version')
    source=Path(__file__).with_name('paper_trial.py')
    spec=importlib.util.spec_from_file_location(f'analyses._paper_engine_v{version}',source)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if version>=3:
        module.TRIAL=f'paper_10d_usd_v{version}'
        module.PROTOCOL.update(version=version,corporate_event_policy='reviewed_dated_events_v1',
            corporate_event_policy_hash=policy_hash(),
            entry_eligibility_hash=hashlib.sha256((source.parents[1]/'common/paper_entry_gate.py').read_bytes()).hexdigest())
    if version==4:
        from common.model_definitions import parameter_scoring_defaults
        module.PROTOCOL.update(predecessor_trial='paper_10d_usd_v3',
                               model_config=parameter_scoring_defaults())
    return module


def register(conn):
    """Create only the explicit active identity; never replace an existing protocol."""
    current=engine()
    with conn.cursor() as cur:
        cur.execute('INSERT INTO public.paper_trials(id,protocol) VALUES(%s,%s) '
                    'ON CONFLICT(id) DO NOTHING RETURNING id',
                    (current.TRIAL,Json(current.PROTOCOL)))
        created=cur.fetchone() is not None
        cur.execute('SELECT protocol FROM public.paper_trials WHERE id=%s',(current.TRIAL,))
        row=cur.fetchone()
        if not row or (created and row[0]!=current.PROTOCOL):
            raise RuntimeError('Nieuwe paperdefinitie is niet bevestigd opgeslagen')
        stored=row[0]
    conn.commit()
    return dict(trial=current.TRIAL,registered_now=created,protocol_hash=current.digest(stored),
                requested_protocol_hash=current.digest(current.PROTOCOL),
                definition_matches=stored==current.PROTOCOL)
