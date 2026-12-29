"""Compile the audited seed mapping into DML without changing stored functions.

The R2 runner forbids DDL. Keep the existing mapping as the single source, but
use CTEs instead of temporary tables and skip identical conflict updates.
"""
from functools import lru_cache
from pathlib import Path
import re


@lru_cache(maxsize=1)
def statements():
    text = (Path(__file__).parent/'sql/20261122_sel_par_direct.sql').read_text()
    source = text.split('CREATE TEMP TABLE sel_par_refresh_bron ON COMMIT DROP AS\n', 1)[1].split(';\n', 1)[0]
    stage = text.split('CREATE TEMP TABLE sel_par_refresh_stage ON COMMIT DROP AS\n', 1)[1].split(';\n', 1)[0]
    source = source.replace('p_cutoff', '%(cutoff)s')
    stage = stage.replace('pg_temp.sel_par_refresh_bron', 'seed_source')
    stage = re.sub(r"jsonb_agg\(jsonb_build_object\('strategie'.*? AS strategie_details", "'[]'::jsonb AS strategie_details", stage)
    schema = text.split('IS DISTINCT FROM ARRAY[', 1)[1].split(']::text[]', 1)[0]
    columns = re.findall("'([^']+)'", schema)
    queries = []
    for table in ('selecties_onderzoek_strategie_bron', 'sel_par'):
        insert = text.split('INSERT INTO public.'+table+' ', 1)[1].split(';\n', 1)[0]
        insert = 'INSERT INTO public.'+table+' '+insert
        insert = insert.replace('pg_temp.sel_par_refresh_bron', 'seed_source').replace('pg_temp.sel_par_refresh_stage', 'seed_stage')
        # Only source-owned assignments decide whether an update is needed.
        # Audit time must never force a rewrite. CASE expressions that preserve
        # enriched labels are deliberately left verbatim in the assignment list.
        if insert.count('ON CONFLICT') != 1:
            raise ValueError('Seed mapping requires one explicit conflict clause')
        fields = re.findall(r'"(\w+)"=EXCLUDED\."\1"', insert)
        fields = [f for f in fields if f not in ('onderzoek_samengesteld_op', 'strategie_details')]
        if not fields or len(fields) != len(set(fields)):
            raise ValueError('Seed mapping has ambiguous source assignments')
        comparisons = [f'{table}."{f}" IS DISTINCT FROM EXCLUDED."{f}"' for f in fields]
        if table == 'sel_par':
            # The post-seed snapshot adds `selectie`; compare only the seed
            # projection so a repeat cannot remove and then re-add snapshots.
            comparisons.append("(SELECT jsonb_agg(d - 'selectie' ORDER BY d->>'strategie') FROM jsonb_array_elements(sel_par.strategie_details) d) IS DISTINCT FROM EXCLUDED.strategie_details")
        insert = insert.replace('\n  ON CONFLICT', ' WHERE true\n  ON CONFLICT')
        insert += '\nWHERE ' + '\n OR '.join(comparisons) + '\nRETURNING 1'
        prefix = 'WITH seed_source AS MATERIALIZED ('+source+')'
        if table == 'sel_par':
            prefix += ', seed_stage AS MATERIALIZED ('+stage+')'
        queries.append('SELECT 0' if table == 'selecties_onderzoek_strategie_bron' else prefix+', changed AS ('+insert+') SELECT count(*) FROM changed')
    queries.append(prefix + ' SELECT count(*),sum(selectie_bron_aantal),(SELECT count(*) FROM seed_source) FROM seed_stage')
    return columns, queries
