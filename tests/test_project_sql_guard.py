import pytest
from common.project_sql_guard import validate


@pytest.mark.parametrize('statement', [
    'COMMIT','END','ROLLBACK','BEGIN','CREATE TABLE x(a int)',
    'SELECT 1; COMMIT', '/* nested /*a*/ b*/ COMMIT',
    "SELECT set_config('session_replication_role','replica',true)",
    'DELETE FROM project_r2_internal.changes',
    'SET LOCAL session_replication_role=replica','COPY x FROM STDIN',
    'SELECT pg_catalog."set_config"(1,2,3)',
    'DELETE FROM "project_r2_internal".changes',
    'CALL proc()', 'PREPARE TRANSACTION x', 'SELECT $$unterminated',
])
def test_bypasses_are_rejected(statement):
    with pytest.raises(ValueError): validate(statement)


@pytest.mark.parametrize('statement', [
    "SELECT 'COMMIT; x'", 'SELECT $$COMMIT;$$;',
    '/* nested /* b */ c */ SELECT 1 -- COMMIT',
    'INSERT INTO public.x(a) VALUES(%s)',
    'WITH x AS (DELETE FROM t RETURNING *) SELECT * FROM x',
    "SET LOCAL statement_timeout='30s'", 'SELECT "strange;name" FROM t',
])
def test_normal_queries_and_quoted_contents_are_allowed(statement):
    validate(statement)
