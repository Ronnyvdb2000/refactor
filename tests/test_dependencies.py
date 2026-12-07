"""Guard direct dependency pins and workflow installation coverage."""
from pathlib import Path
import re
import shlex

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PROFILES = sorted(ROOT.glob('requirements*.txt'))


def collect(path, *, constraints=False, parents=()):
    path = path.resolve()
    assert path not in parents, f'Circular dependency include: {path}'
    result = []
    for raw in path.read_text().splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        if line.startswith(('-r ', '-c ')):
            result.extend(collect(path.parent / line[3:],
                                  constraints=constraints or line.startswith('-c '),
                                  parents=(*parents, path)))
        else:
            result.append((Requirement(line), constraints))
    return result


@pytest.mark.parametrize('path', PROFILES, ids=lambda p: p.name)
def test_profiles_resolve_direct_dependencies_to_one_exact_version(path):
    assert b'\r' not in path.read_bytes(), 'Requirements must use LF'
    entries = collect(path)
    pins = {}
    for req, _ in entries:
        name = canonicalize_name(req.name)
        exact = [s.version for s in req.specifier if s.operator == '==' and '*' not in s.version]
        if exact:
            pins.setdefault(name, set()).update(exact)
    for req, constraint in entries:
        if req.url:
            assert re.search(r'@[0-9a-f]{40}$', req.url), 'Git dependency needs a commit SHA'
            continue
        versions = pins.get(canonicalize_name(req.name), set())
        assert len(versions) == 1, f'{path.name}: missing or conflicting pin for {req.name}'
        assert next(iter(versions)) in req.specifier, f'{path.name}: conflicting range for {req}'


def test_workflow_installs_apply_constraints_or_isolated_tradingagents_profile():
    for path in (ROOT / '.github/workflows').glob('*.yml'):
        workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        for job in workflow.get('jobs', {}).values():
            for step in job.get('steps', []):
                command = step.get('run', '').replace('\\\n', ' ')
                for install in re.findall(r'pip install\s+([^\n]+)', command):
                    if '--upgrade pip' in install:
                        continue
                    if '-c requirements-runtime-constraints.txt' in install:
                        continue
                    # Profile-only installs inherit their constraints; extras
                    # must explicitly use the shared constraint file.
                    args = iter(shlex.split(install))
                    for arg in args:
                        if arg in ('--retries', '--timeout'):
                            next(args)
                        elif arg.startswith('--only-binary='):
                            continue
                        else:
                            assert arg == '-r', (path, install)
                            assert (ROOT / next(args)).is_file(), (path, install)
