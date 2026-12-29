"""Exercise the complete seed mapping against PostgreSQL, including repeat seeds."""
from datetime import date
import re

import pytest
from maintenance.sel_par_seed_sql import statements
from common.project_sql_guard import validate
from test_project_checkpoint import native


def test_seed_statements_stay_inside_durable_sql_surface():
    columns, queries = statements()
    assert columns[:4] == ['id', 'ticker', 'datum', 'strategie']
    for query in queries:
        validate(query)
        assert 'p_cutoff' not in query and 'pg_temp.' not in query


def test_native_seed_skips_unchanged_history_and_preserves_enrichment(native, monkeypatch):
    import psycopg2
    from psycopg2 import sql
    from maintenance.sel_par_seed import seed_r2
    source_dsn, _ = native
    columns, queries = statements()
    types = dict(id='bigint', datum='text', koers='double precision', parameters='jsonb',
                 created_at='timestamptz', selectiedatum='date', koers_selectiedatum='double precision',
                 selectie_bron_aantal='integer', selectie_bron_ids='bigint[]',
                 selectie_dubbele_bronrijen='jsonb', onderzoek_samengesteld_op='timestamptz',
                 strategieen='text[]', aantal_strategieen='integer', strategie_bron_ids='bigint[]',
                 conflicterende_kolommen='text[]', strategie_details='jsonb',
                 historische_featurebeschikbaarheid_geverifieerd='boolean',
                 vervolgkoersdatums_onafhankelijk_geverifieerd='boolean',
                 koersdatums='jsonb', rendement_basis_koers='double precision')
    with psycopg2.connect(source_dsn) as conn, conn.cursor() as cur:
        for table, names, key in [
            ('selecties', columns, 'id'),
            ('selecties_onderzoek_strategie_bron', re.search(r'INSERT INTO public\.selecties_onderzoek_strategie_bron \((.*?)\)', __import__('pathlib').Path('maintenance/sql/20261122_sel_par_direct.sql').read_text()).group(1).replace('"','').split(','), 'ticker,datum,strategie'),
            ('sel_par', re.search(r'INSERT INTO public\.sel_par \((.*?)\)', queries[1]).group(1).replace('"','').split(',') + ['koersdatums', 'rendement_basis_koers'], 'ticker,datum')]:
            cur.execute(sql.SQL('CREATE TABLE {} ({}, PRIMARY KEY('+key+'))').format(
                sql.Identifier(table), sql.SQL(',').join(sql.SQL('{} {}').format(sql.Identifier(n), sql.SQL(types.get(n,'text'))) for n in names)))
        cur.execute('CREATE TABLE sel_par_runs(selecties_tot date PRIMARY KEY,voltooid_op timestamptz,resultaat jsonb)')
        cur.execute("INSERT INTO selecties(id,ticker,datum,strategie,koers,parameters) VALUES (1,'A','2026-01-02','one',100,'{}'),(2,'A','2026-01-02','two',100,'{}')")
        first = seed_r2(cur, date(2026,1,2), True, {})
        assert (first['changed_strategy_rows'], first['changed_selection_rows']) == (0,1)
        assert first['merged_source_rows_removed'] == 1
        cur.execute('SELECT count(*) FROM selecties_onderzoek_strategie_bron')
        assert cur.fetchone()[0] == 0
        cur.execute("UPDATE sel_par SET tech_rsi14='65',koers_5d='110',koersdatums='{\"5\":\"2026-01-09\"}',rendement_basis_koers=100")
        # Snapshot enrichment must not cause a seed/remove/snapshot cycle.
        from pathlib import Path
        cur.execute(Path('maintenance/sql/20261122_sel_par_selection_snapshots.sql').read_text())
        repeated = seed_r2(cur, date(2026,1,2), True, {})
        assert (repeated['changed_strategy_rows'], repeated['changed_selection_rows']) == (0,0)
        cur.execute("SELECT tech_rsi14,koers_5d,koersdatums FROM sel_par")
        assert cur.fetchone() == ('65','110',{'5':'2026-01-09'})
        cur.execute("INSERT INTO selecties(id,ticker,datum,strategie,koers) VALUES (3,'B','2026-01-02','one',50)")
        late = seed_r2(cur, date(2026,1,2), True, {})
        assert (late['changed_strategy_rows'], late['changed_selection_rows']) == (0,1)
        cur.execute("UPDATE selecties SET koers=101 WHERE ticker='A'")
        changed = seed_r2(cur, date(2026,1,2), True, {})
        assert changed['changed_selection_rows'] == 1
        cur.execute("SELECT koers_5d,koersdatums FROM sel_par WHERE ticker='A'")
        assert cur.fetchone() == (None,{})

        cur.execute("INSERT INTO selecties(id,ticker,datum,strategie,koers) VALUES (4,'C','2026-01-02','one',75)")
    # The compiled DML must also pass the real restricted role, row capture,
    # durable commit, checkpoint verification and fresh replay path.
    from common import project_checkpoint as checkpoint
    from common.backtest_storage import R2Store, MARKER
    from common.project_journal import Journal
    from common.project_runtime import prepared
    from common.project_db import connect
    from test_project_runtime import FilesS3, clear_runner
    objects = R2Store(FilesS3(), 'private-test', 'project/v1/manifests')
    proof = checkpoint.export_and_verify(source_dsn, native[1], objects=objects)
    journal = Journal(R2Store(objects.client, objects.bucket, 'project/v1/transactions'))
    journal.initialize(proof['manifest'][MARKER]['sha256'], proof['manifest'])
    monkeypatch.setenv('PROJECT_DB_BACKEND', 'r2')
    for expected in [1, 0]:
        clear_runner(native[1])
        with prepared(native[1], journal, proof['manifest'], objects):
            with connect() as connection, connection.cursor() as cur:
                result = seed_r2(cur, date(2026,1,2), True, {})
                assert result['changed_selection_rows'] == expected
                assert result['changed_strategy_rows'] == 0
                cur.execute("SELECT koers_selectiedatum FROM sel_par WHERE ticker='C'")
                assert cur.fetchone()[0] == 75
