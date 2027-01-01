"""Verify live selection cohort semantics against disposable PostgreSQL in CI."""
import psycopg2
from psycopg2.extras import RealDictCursor
from test_project_checkpoint import native  # noqa: F401
from analyses.model_selections import QUERY


def test_latest_live_cohort_excludes_backtests_historical_future_and_unpicked(native):
    with psycopg2.connect(native[1]) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('''
            CREATE TABLE public.ml_runs (
                id integer PRIMARY KEY,model text,version text,horizon integer,target text,
                recorded_at timestamptz,source_run text,mode text,config jsonb);
            CREATE TABLE public.ml_scores (
                run_id integer,datum date,ticker text,score double precision,rank integer,
                entry_close numeric,picked boolean);
        ''')
        for ident,mode,config,offset in [(1,'prospective','{}',-2),
              (2,'backtest','{}',0),(3,'prospective','{"explicit_date":"2026-01-01"}',0),
              (4,'prospective','{}',1),(5,'prospective','{}',-3)]:
            cur.execute('''INSERT INTO ml_runs VALUES (%s,'a_par','v1',10,'target',
                CURRENT_TIMESTAMP + %s * interval '1 hour','123',%s,%s)''',
                (ident,ident,mode,config))
            cur.execute('''INSERT INTO ml_scores VALUES (%s,CURRENT_DATE + %s,%s,.5,1,50,true)''',
                        (ident,offset,f'PICK{ident}'))
        cur.execute("INSERT INTO ml_scores VALUES (1,CURRENT_DATE-2,'NOT_PICKED',.1,2,20,false)")
        cur.execute(QUERY)
        rows=cur.fetchall()
        assert [(r['id'],r['ticker']) for r in rows] == [(1,'PICK1')]
        # An actually stored empty selection is not replaced by an older nonempty one.
        cur.execute('UPDATE ml_scores SET picked=false WHERE run_id=1')
        cur.execute(QUERY)
        rows=cur.fetchall()
        assert len(rows)==1 and rows[0]['id']==1 and rows[0]['ticker'] is None


def test_candidate_query_uses_same_day_technicals_and_only_known_fundamentals(native):
    from common.candidate_picks import candidate_query
    with psycopg2.connect(native[1]) as conn, conn.cursor() as cur:
        cur.execute('''
            CREATE TABLE public.selecties(id integer,ticker text,datum text,koers numeric,created_at timestamptz);
            CREATE TABLE public.generieke_technicals(ticker text,datum text,rsi14 numeric);
            CREATE TABLE public.generieke_fundamentals(ticker text,datum text,trailing_pe numeric,bijgewerkt_op timestamptz);
            INSERT INTO selecties VALUES (1,'A','2026-12-31',12,'2026-12-31'),(2,'B','2026-12-31',15,'2026-12-31');
            INSERT INTO generieke_technicals VALUES ('A','2026-12-31',50),('B','2026-12-30',60);
            INSERT INTO generieke_fundamentals VALUES
                ('A','2026-12-31',20,'2027-01-01'),('B','2026-12-31',10,'2026-12-31');
        ''')
        cur.execute(candidate_query(['rsi14','trailing_pe']), ('2026-12-31','2026-12-31'))
        rows = cur.fetchall()
        assert [(r[0],r[3],r[4],r[5]) for r in rows] == [
            ('A','2026-12-31',50,None), ('B',None,None,10)]
