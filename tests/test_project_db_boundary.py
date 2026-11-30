"""Keep application SQL behind the migration boundary."""
import ast
from pathlib import Path


def test_application_connections_use_shared_factory():
    # Frozen paper engines require a separately versioned migration: changing
    # their bytes invalidates the execution hash of existing trial baskets.
    frozen = {'analyses/paper_trial.py', 'analyses/paper_trial_legacy.py'}
    violations = []
    for folder in ('models', 'meta_models', 'combiners', 'analyses', 'weekly', 'research'):
        for path in Path(folder).rglob('*.py'):
            tree = ast.parse(path.read_text(), filename=str(path))
            if path.as_posix() in frozen:
                continue
            aliases = {alias.asname or alias.name for node in ast.walk(tree)
                       if isinstance(node,ast.Import) for alias in node.names
                       if alias.name == 'psycopg2'}
            for node in ast.walk(tree):
                if (isinstance(node,ast.Attribute) and isinstance(node.value,ast.Name)
                        and node.value.id in aliases and node.attr == 'connect'):
                    violations.append(f'{path}:{node.lineno}')
                if (isinstance(node,ast.ImportFrom) and node.module == 'psycopg2'
                        and any(alias.name == 'connect' for alias in node.names)):
                    violations.append(f'{path}:{node.lineno}')
    assert not violations, 'Direct application connections: ' + ', '.join(violations)
