from pathlib import Path

from maintenance.audit_project_r2_workflows import audit,dependencies


def write(root,path,text):
    file = root/path
    file.parent.mkdir(parents=True,exist_ok=True)
    file.write_text(text)


def test_follows_local_imports_and_recognizes_native_aliases(tmp_path):
    write(tmp_path,'app/main.py','from app.worker import run\n')
    write(tmp_path,'app/worker.py','from psycopg2 import connect as db\ndef run(): return db("dsn")\n')
    report = dependencies(tmp_path,['app.main'])
    assert report['native_connection_modules'] == ['app.worker']


def test_factory_native_adapter_is_not_reported_as_a_bypass(tmp_path):
    write(tmp_path,'app/main.py','from common.project_db import connect\ndef run(): return connect()\n')
    write(tmp_path,'common/project_db.py','import psycopg2\ndef connect(): return psycopg2.connect("dsn")\n')
    report = dependencies(tmp_path,['app.main'])
    assert report['native_connection_modules'] == []
    assert 'app.main' in report['factory_modules']


def test_runner_requires_shared_lock_and_no_supabase_secret(tmp_path):
    write(tmp_path,'maintenance/project_r2_run.py','import runpy\nrunpy.run_module("app.worker")\n')
    write(tmp_path,'.github/workflows/cycle.yml','''
name: cycle
on: workflow_dispatch
jobs:
  guarded:
    concurrency: {group: project-r2-writer}
    steps:
      - run: python -m maintenance.project_r2_run --module app.worker
  missing_lock:
    steps:
      - run: python -m maintenance.project_r2_run --module app.worker
  leaked_source:
    concurrency: {group: project-r2-writer}
    env: {SUPABASE_DB_URL: "${{ secrets.SUPABASE_DB_URL }}"}
    steps:
      - run: python -m maintenance.project_r2_run --module app.worker
''')
    rows = {r['job']:r for r in audit(tmp_path)['jobs']}
    assert rows['guarded']['status'] == 'prepared_r2_route_requires_runtime_proof'
    assert rows['missing_lock']['status'] == 'r2_runner_route_requires_review'
    assert rows['leaked_source']['status'] == 'r2_runner_route_requires_review'
    assert audit(tmp_path)['production_ready'] is False


def test_local_composite_routes_include_application_and_inherited_credentials(tmp_path):
    write(tmp_path,'.github/actions/project-r2-module/action.yml','''
runs:
  using: composite
  steps:
    - run: python -m maintenance.project_r2_run --module "$MODULE"
''')
    write(tmp_path,'maintenance/project_r2_run.py','pass\n')
    write(tmp_path,'app/worker.py','from common.project_db import connect\n')
    write(tmp_path,'common/project_db.py','pass\n')
    write(tmp_path,'.github/workflows/cycle.yml','''
on: workflow_dispatch
jobs:
  cycle:
    concurrency: {group: project-r2-writer}
    steps:
      - uses: ./.github/actions/project-r2-module
        with: {module: app.worker}
''')
    row=audit(tmp_path)['jobs'][0]
    assert row['status']=='prepared_r2_route_requires_runtime_proof'
    assert 'app.worker' in row['entrypoints']
    path=tmp_path/'.github/workflows/cycle.yml'
    path.write_text('env: {SUPABASE_DB_URL: "${{ secrets.SUPABASE_DB_URL }}"}\n'+path.read_text())
    assert audit(tmp_path)['jobs'][0]['status']=='r2_runner_route_requires_review'


def test_guarded_fallback_is_distinct_from_unprepared_database_job(tmp_path):
    write(tmp_path,'common/project_db.py','pass\n')
    write(tmp_path,'maintenance/project_r2_run.py','pass\n')
    write(tmp_path,'.github/workflows/cycle.yml','''
on: workflow_dispatch
jobs:
  worker:
    needs: backend
    if: needs.backend.outputs.backend == 'supabase'
    env: {SUPABASE_DB_URL: "${{ secrets.SUPABASE_DB_URL }}"}
  worker-r2:
    concurrency: {group: project-r2-writer}
    steps:
      - run: python -m maintenance.project_r2_run --module app.worker
  unrelated:
    env: {SUPABASE_DB_URL: "${{ secrets.SUPABASE_DB_URL }}"}
''')
    rows={row['job']:row for row in audit(tmp_path)['jobs']}
    assert rows['worker']['status']=='guarded_supabase_fallback_route'
    assert rows['worker-r2']['status']=='prepared_r2_route_requires_runtime_proof'
    assert rows['unrelated']['status']=='supabase_or_unprepared_database_route'
    assert audit(tmp_path)['production_ready'] is False
