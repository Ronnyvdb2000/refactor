"""Conservative static inventory of workflow database routes; no remote calls."""
import argparse
import ast
import json
from pathlib import Path
import re

import yaml

ROOT = Path(__file__).resolve().parents[1]
FACTORY = 'common.project_db'
PYTHON = re.compile(r'\bpython(?:3)?\s+(?:-u\s+)?(?:(-m)\s+)?([A-Za-z_][\w./-]*(?:\.py)?)')


def module_path(root, name):
    path = root.joinpath(*name.split('.')).with_suffix('.py')
    return path if path.is_file() else None


def dependencies(root, entrypoints):
    queue = list(entrypoints)
    seen,native,factories,dynamic,missing = set(),set(),set(),set(),set()
    while queue:
        name = queue.pop()
        if name in seen:continue
        seen.add(name)
        path = module_path(root,name)
        if path is None:
            missing.add(name)
            continue
        tree = ast.parse(path.read_text(),filename=str(path))
        aliases = {}
        imported = []
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):
                for item in node.names:
                    aliases[item.asname or item.name.split('.')[0]] = item.name
                    imported.append(item.name)
            elif isinstance(node,ast.ImportFrom) and node.module:
                base = node.module
                if node.level:
                    parts = name.split('.')[:-node.level]
                    base = '.'.join([*parts,base])
                imported.append(base)
                for item in node.names:
                    aliases[item.asname or item.name] = base+'.'+item.name
                    imported.append(base+'.'+item.name)
        if name == FACTORY:
            factories.add(name)
            continue  # Its native connection is the approved backend adapter.
        for node in ast.walk(tree):
            if not isinstance(node,ast.Call):continue
            fn = node.func
            parts = []
            while isinstance(fn,ast.Attribute):parts.insert(0,fn.attr);fn=fn.value
            if isinstance(fn,ast.Name):parts.insert(0,aliases.get(fn.id,fn.id))
            target = '.'.join(parts)
            if target in ('psycopg2.connect','psycopg.connect','sqlalchemy.create_engine'):
                native.add(name)
            if target == FACTORY+'.connect':factories.add(name)
            if target in ('importlib.import_module','__import__','runpy.run_module','runpy.run_path'):
                dynamic.add(name)
        queue.extend(item for item in imported if module_path(root,item))
    return dict(modules=sorted(seen),native_connection_modules=sorted(native),
                factory_modules=sorted(factories),dynamic_import_modules=sorted(dynamic),
                missing_entrypoints=sorted(missing))


def expanded_steps(root, steps, ancestors=()):
    """Include local composite actions in route and credential inspection."""
    result=[]
    for step in steps:
        result.append(step)
        reference=step.get('uses','')
        if not reference.startswith('./'):continue
        directory=(root/reference[2:]).resolve()
        if not directory.is_relative_to(root.resolve()) or reference in ancestors:
            raise ValueError('Unsafe or recursive local workflow action')
        candidates=[directory/'action.yml',directory/'action.yaml']
        path=next((path for path in candidates if path.is_file()),None)
        if path is None:continue
        action=yaml.load(path.read_text(),Loader=yaml.BaseLoader)
        result.extend(expanded_steps(root,action.get('runs',{}).get('steps',[]),(*ancestors,reference)))
    return result


def audit(root=ROOT):
    jobs = []
    for path in sorted((root/'.github/workflows').glob('*.y*ml')):
        workflow = yaml.load(path.read_text(),Loader=yaml.BaseLoader)
        for name,job in (workflow.get('jobs') or {}).items():
            steps = expanded_steps(root,job.get('steps') or [])
            runs = '\n'.join(str(step.get('run','')) for step in steps)
            entries = set()
            for match in PYTHON.finditer(runs):
                value = match[2]
                if match[1]:entries.add(value)
                elif value.endswith('.py'):entries.add(value[:-3].replace('/','.'))
            entries.update(re.findall(r'--module\s+([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+)',runs))
            for step in steps:
                if step.get('uses')=='./.github/actions/project-r2-module':
                    module=step.get('with',{}).get('module','')
                    if re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+',module):entries.add(module)
            info = dependencies(root,entries)
            serialized = json.dumps([workflow.get('env',{}),job,steps])
            secret = bool(re.search(r'secrets\.(?:SUPABASE_DB_URL|SUPABASE_URL|SUPABASE_KEY|SUPABASE_SERVICE_ROLE_KEY)\b',serialized))
            runner = 'maintenance.project_r2_run' in entries
            lock = (job.get('concurrency') or {}).get('group') if isinstance(job.get('concurrency'),dict) else None
            guarded = runner and lock == 'project-r2-writer' and not secret
            if guarded:status = 'prepared_r2_route_requires_runtime_proof'
            elif runner:status = 'r2_runner_route_requires_review'
            elif secret or info['native_connection_modules'] or info['factory_modules']:
                status = 'supabase_or_unprepared_database_route'
            elif info['missing_entrypoints'] or info['dynamic_import_modules']:
                status = 'manual_review_required'
            else:status = 'no_static_database_route_found'
            inline = ('psycopg' in runs or 'create_engine(' in runs or 'supabase' in runs.lower())
            if inline and not guarded and status == 'no_static_database_route_found':
                status = 'manual_review_required'
            jobs.append(dict(workflow=path.name,job=name,status=status,entrypoints=sorted(entries),
                             supabase_secret=secret,shared_writer_lock=lock=='project-r2-writer',
                             selected_supabase_route=(job.get('needs')=='backend' and
                                 "needs.backend.outputs.backend == 'supabase'" in job.get('if','')),
                             inline_database_code=inline,**info))
    # A retained fallback route is distinct from a job with no R2 counterpart.
    # This still says nothing about runtime acceptance of the paired R2 route.
    lookup={(row['workflow'],row['job']):row for row in jobs}
    for row in jobs:
        candidate=lookup.get((row['workflow'],row['job']+'-r2'))
        if (row['status']=='supabase_or_unprepared_database_route' and row['selected_supabase_route']
                and candidate and candidate['status']=='prepared_r2_route_requires_runtime_proof'):
            row['status']='guarded_supabase_fallback_route'
    counts = {status:sum(row['status']==status for row in jobs) for status in sorted({r['status'] for r in jobs})}
    return dict(version=1,scope='static_workflow_inventory',production_ready=False,
                limitations=['Dynamic imports and shell wrappers require runtime verification.',
                             'A prepared route is not proof of a successful production cycle.'],
                counts=counts,jobs=jobs)


def markdown(result):
    lines = ['# R2-workflowcontrole','',
             'Statische controle; dit rapport geeft geen productieacceptatie.', '',
             '| Workflow | Job | Route | Rechtstreeks databasecontact |',
             '|---|---|---|---|']
    for row in result['jobs']:
        if row['status'] == 'no_static_database_route_found':continue
        native = ', '.join(row['native_connection_modules']) or '—'
        lines.append(f"| {row['workflow']} | {row['job']} | {row['status']} | {native} |")
    lines += ['', 'Dynamische imports en shell-wrappers vereisen uitvoeringsbewijs. '
              'Ook een voorbereide R2-route moet nog een volledige cyclus doorlopen.', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default='results/project_r2_workflows.json')
    parser.add_argument('--markdown')
    args = parser.parse_args()
    result = audit()
    path = Path(args.output);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,indent=2)+'\n')
    if args.markdown:Path(args.markdown).write_text(markdown(result))
    print(json.dumps(result['counts'],sort_keys=True))


if __name__ == '__main__':main()
