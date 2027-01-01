"""Read stored model picks; do not score, train, or treat strats as models."""
from datetime import date, datetime, timezone
import json
from pathlib import Path

REGISTRY = {
    'a_par': ('Parametermodel', 'a__parameter_model_production.yml'),
    'xgboost': ('XGBoost V3', 'score_xgboost.yml'),
    'meta': ('Meta-model', 'a__meta_model_production.yml'),
    'meta_label': ('Meta-labelclassifier (onderzoek)', 'a_meta_labeling_classifier.yml'),
    'lightgbm': ('LightGBM V2 (kandidaat)', 'run_02XLightGBM V2 Trading.yml'),
    'catboost': ('CatBoost (kandidaat)', 'catboostV1_gecontroleerd.yml'),
    'xgboost_v4': ('XGBoost V4 (kandidaat)', 'run_02xgboostV4.yml'),
}
MODEL_JOBS = {
    'a_par': {'run-par-model', 'run-par-model-r2'},
    'xgboost': {'score-selecties', 'score-selecties-r2'},
    'meta': {'run', 'run-r2'},
    'meta_label': {'classifier', 'classifier-r2'},
    'lightgbm': {'LightGBM V2 Training'},
    'catboost': {'evaluate', 'evaluate-r2'},
    'xgboost_v4': {'train-xgboostv4'},
}
KEY = 'telegram/model-selections/latest.json'
META_KEY = 'telegram/model-selections/meta.json'

# Filter before choosing the latest cohort: a new backtest must not replace live picks.
QUERY = '''WITH cohorts AS (
 SELECT r.id,r.model,r.version,r.horizon,r.target,r.recorded_at,r.source_run,
        max(s.datum) AS selection_date
 FROM public.ml_runs r JOIN public.ml_scores s ON s.run_id=r.id
 WHERE r.mode='prospective'
   AND COALESCE(r.config->>'explicit_date','') IN ('','null')
   AND s.datum<=CURRENT_DATE
 GROUP BY r.id
), latest AS (
 SELECT DISTINCT ON (model,horizon,target) * FROM cohorts
 ORDER BY model,horizon,target,selection_date DESC,recorded_at DESC,id DESC
)
SELECT l.*,s.ticker,s.score,s.rank,s.entry_close
FROM latest l LEFT JOIN public.ml_scores s ON s.run_id=l.id
 AND s.datum=l.selection_date AND s.picked
ORDER BY l.model,l.horizon,l.target,s.rank,s.ticker'''


def model_snapshot(rows, runs, *, now=None, meta=None, catalog=()):
    now = now or datetime.now(timezone.utc)
    models, grouped = [], {}
    for row in rows:
        key = (row['model'], row['horizon'], row['target'])
        if key not in grouped:
            item = dict(key='|'.join(map(str,key)), model=row['model'],
                label=REGISTRY.get(row['model'], (row['model'],''))[0],
                version=row['version'], horizon=row['horizon'], target=row['target'],
                selection_date=str(row['selection_date']),
                selection_recorded_at=str(row['recorded_at']),
                archive_id=str(row['id']), selection_run_id=row.get('source_run'), status='stored_selection', picks=[])
            grouped[key] = item; models.append(item)
        if row.get('ticker') is not None:
            grouped[key]['picks'].append(dict(ticker=row['ticker'], score=float(row['score']),
                rank=int(row['rank']), price=row.get('entry_close')))
    if meta:
        if (meta.get("model") != "meta" or meta.get("mode") != "prospective"
                or date.fromisoformat(meta["selection_date"]) > now.date()):
            raise ValueError("Invalid live Meta selection")
        models.append(meta)
    for entry in catalog:
        if entry['model'] not in REGISTRY and not any(m['model']==entry['model'] for m in models):
            models.append(dict(key=entry['model'], model=entry['model'], label=entry['model'],
                status='research_only', picks=[], last_archive_at=str(entry['recorded_at'])))
    found = {m['model'] for m in models}
    for key, (label, _) in REGISTRY.items():
        if key not in found:
            models.append(dict(key=key, model=key, label=label, status='research_only' if key=='meta_label' else 'no_verified_selection', picks=[]))
    for model in models:
        workflow = REGISTRY.get(model['model'], ('',''))[1]
        candidates = [r for r in runs if r.get('head_branch')=='main'
            and r.get('path','').split('/')[-1]==workflow]
        last = max(candidates, key=lambda r:r['created_at']) if candidates else None
        model['last_run'] = workflow_attempt(last, model['model']) if last else None
    return dict(version=1, generated_at=now.isoformat(), models=models)


def workflow_attempt(run, model):
    """Workflow timestamps do not prove that the scorer/trainer executed."""
    result = dict(id=run['id'], at=run.get('run_started_at') or run['created_at'],
                  status=run.get('conclusion') or run['status'], url=run['html_url'])
    if 'jobs' not in run:
        return result
    jobs = run['jobs']
    executed = [j for j in jobs if j['name'] in MODEL_JOBS.get(model, set())
                and j.get('started_at') and j.get('conclusion') != 'skipped'
                and j['status'] in ('completed', 'in_progress')]
    result['model_job_started'] = bool(executed)
    if executed:
        first = min(executed, key=lambda j:j['started_at'])
        result['model_job_started_at'] = first['started_at']
    elif any(j['name'] == 'feature-preflight' and j.get('conclusion') == 'failure' for j in jobs):
        result['reason'] = 'Invoercontrole mislukt; model niet gestart.'
    elif run.get('conclusion') == 'skipped':
        result['reason'] = 'Workflow overgeslagen; model niet gestart.'
    elif any(j.get('conclusion') == 'failure' for j in jobs):
        result['reason'] = 'Voorbereiding mislukt; model niet gestart.'
    elif run['status'] != 'completed':
        result['reason'] = 'Model nog niet gestart.'
    else:
        result['reason'] = 'Geen modeluitvoering in deze workflowpoging.'
    return result


def runs_from_github():
    from dashboard.artifact_sync import gh
    from urllib.parse import quote
    rows = []
    for _, workflow in REGISTRY.values():
        path = quote(workflow, safe='')
        response = gh(f'repos/Ronnyvdb2000/refactor/actions/workflows/{path}/runs?branch=main&per_page=1')
        runs = json.loads(response)['workflow_runs']
        for run in runs:
            jobs = json.loads(gh(f'repos/Ronnyvdb2000/refactor/actions/runs/{int(run["id"])}/jobs?per_page=100'))
            if jobs['total_count'] > 100:
                raise ValueError('Model workflow job listing exceeds bound')
            run['jobs'] = jobs['jobs']
        rows.extend(runs)
    return rows


def save_meta_selection(top, *, version, horizon, selection_date, historical=False):
    """Export the actual top ten from the live scorer, without re-ranking it."""
    import os
    if historical or os.getenv('PROJECT_DB_BACKEND') != 'r2': return
    from common.backtest_storage import store
    value = dict(key='meta', model='meta', label='Meta-model', version=version,
        horizon=horizon, selection_date=str(selection_date), mode='prospective',
        selection_recorded_at=datetime.now(timezone.utc).isoformat(),
        selection_run_id=os.environ['GITHUB_RUN_ID'], source_sha=os.getenv('GITHUB_SHA'), status='stored_selection',
        picks=[dict(ticker=str(r['ticker']), strategy=str(r['strategie']),
                    score=float(r['score']), rank=i) for i,r in enumerate(top.to_dict('records'),1)])
    objects = store()
    # Model workflows and exports share project-r2-writer serialization.
    from botocore.exceptions import ClientError
    try:
        body = objects.client.get_object(Bucket=objects.bucket, Key=META_KEY)['Body']
        try: previous = json.loads(body.read(1024*1024))
        finally: body.close()
        if previous['selection_date'] > value['selection_date']:
            return
    except ClientError as error:
        if error.response.get('Error', {}).get('Code') not in ('NoSuchKey', '404'):
            raise
    objects.client.put_object(Bucket=objects.bucket, Key=META_KEY,
        Body=json.dumps(value,allow_nan=False).encode(), ContentType='application/json')


def publish_report(raw):
    """Use separate credentials; the Telegram receiver cannot access project backups."""
    import os
    import boto3
    from botocore.config import Config
    bucket = os.environ['TELEGRAM_REPORTS_BUCKET']
    if bucket == os.environ['R2_BUCKET']:
        raise ValueError('Telegram reports require a dedicated bucket')
    client = boto3.client('s3', endpoint_url=os.environ['R2_ENDPOINT_URL'], region_name='auto',
        aws_access_key_id=os.environ['TELEGRAM_REPORTS_ACCESS_KEY_ID'],
        aws_secret_access_key=os.environ['TELEGRAM_REPORTS_SECRET_ACCESS_KEY'],
        config=Config(signature_version='s3v4',connect_timeout=10,read_timeout=30,
                      retries={'max_attempts':2}))
    client.put_object(Bucket=bucket,Key=KEY,Body=raw,ContentType='application/json')


def export():
    from common.project_db import connect
    from common.backtest_storage import store
    from psycopg2.extras import RealDictCursor
    from botocore.exceptions import ClientError
    with connect(connect_timeout=30) as conn:
        conn.set_session(readonly=True, isolation_level='REPEATABLE READ')
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(QUERY); rows = cur.fetchall()
            cur.execute('SELECT model,max(recorded_at) AS recorded_at FROM public.ml_runs GROUP BY model')
            catalog = cur.fetchall()
    objects = store(); meta = None
    try:
        body = objects.client.get_object(Bucket=objects.bucket,Key=META_KEY)['Body']
        try: meta = json.loads(body.read(1024*1024))
        finally: body.close()
    except ClientError as error:
        if error.response.get('Error',{}).get('Code') not in ('NoSuchKey','404'): raise
    snapshot = model_snapshot(rows,runs_from_github(),meta=meta,catalog=catalog)
    raw = json.dumps(snapshot,default=str,allow_nan=False).encode()
    if len(raw)>1024*1024: raise ValueError('Model snapshot too large')
    publish_report(raw)
    Path('results').mkdir(exist_ok=True)
    Path('results/model_selections.json').write_bytes(raw)


if __name__ == '__main__':
    export()
