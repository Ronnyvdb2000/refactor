"""Repository-wide boundaries for Action revisions, token writes and silent catches."""
import ast
from collections import Counter
import json
from pathlib import Path
import re

import yaml

ROOT = Path(__file__).resolve().parents[1]
POLICY = json.loads((ROOT / '.github/workflow-security-policy.json').read_text())


def uses_values(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == 'uses':
                yield child
            else:
                yield from uses_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from uses_values(child)


def test_every_external_action_is_a_verified_full_commit_including_composites():
    manifest = json.loads((ROOT / '.github/action-pins.json').read_text())
    approved = {(row['ref'].split('@')[0], row['sha']) for row in manifest['pins']}
    for row in manifest['pins']:
        assert row['type'] == 'commit'
        assert re.fullmatch('[0-9a-f]{40}', row['sha'])
        assert row['ref'].startswith(row['repository'] + '/') or row['ref'].startswith(row['repository'] + '@')
        assert row['source_url'].startswith('https://api.github.com/repos/' + row['repository'] + '/')
    for path in (ROOT / '.github').rglob('*.y*ml'):
        data = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        for reference in uses_values(data):
            if reference.startswith('./'):
                continue
            name, revision = reference.rsplit('@', 1)
            assert re.fullmatch('[0-9a-f]{40}', revision), (path, reference)
            assert (name, revision) in approved, (path, reference)


def test_no_implicit_workflow_permissions_or_unapproved_contents_writers():
    found = set()
    allowed = {(file, job) for file, jobs in POLICY['contents_write_jobs'].items() for job in jobs}
    for path in (ROOT / '.github/workflows').glob('*.y*ml'):
        data = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        default = data['permissions']
        assert isinstance(default, dict) and default.get('contents') == 'read', path
        for job_name, job in data['jobs'].items():
            permissions = job.get('permissions', default)
            assert isinstance(permissions, dict), (path, job_name)
            if permissions.get('contents') == 'write':
                assert (path.name, job_name) in allowed, (path, job_name)
                found.add((path.name, job_name))
    assert found == allowed


def test_broad_pass_is_limited_to_reviewed_failure_preservation_handlers():
    actual = Counter()
    expected = {(row['path'], row['function']): row['count'] for row in POLICY['intentional_broad_pass']}
    for path in ROOT.rglob('*.py'):
        relative = path.relative_to(ROOT)
        if relative.parts[0] in ('tests', '.git'):
            continue
        tree = ast.parse(path.read_text())
        functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler) or not all(isinstance(s, ast.Pass) for s in node.body):
                continue
            broad = node.type is None or any(isinstance(n, ast.Name) and n.id in ('Exception', 'BaseException') for n in ast.walk(node.type))
            if not broad:
                continue
            owners = [n for n in functions if n.lineno <= node.lineno <= n.end_lineno]
            function = min(owners, key=lambda n:n.end_lineno-n.lineno).name if owners else '<module>'
            actual[(relative.as_posix(), function)] += 1
    assert dict(actual) == expected
