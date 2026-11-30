"""Keep application SQL behind the migration boundary."""
import ast
from pathlib import Path


def test_application_connections_use_shared_factory():
    # Frozen paper engines require a separately versioned migration: changing
    # their bytes invalidates the execution hash of existing trial baskets.
    frozen = {'analyses/paper_trial.py', 'analyses/paper_trial_legacy.py'}
    violations = []
    for folder in ('models', 'meta_models', 'combiners', 'analyses', 'weekly', 'research'):
        for path in Path(folder).glob('*.py'):
            tree = ast.parse(path.read_text(), filename=str(path))
            if path.as_posix() in frozen:
                continue
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and isinstance(node.func.value, ast.Name)
                        and node.func.value.id == 'psycopg2' and node.func.attr == 'connect'):
                    violations.append(f'{path}:{node.lineno}')
    assert not violations, 'Direct application connections: ' + ', '.join(violations)
