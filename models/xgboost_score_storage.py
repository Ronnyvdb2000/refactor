"""Xgboost score storage.

Runtime settings and collaborators are explicit keyword dependencies.
The original entry module supplies these to retain its public API.
"""

from common.sel_par_inputs import sel_par_query, input_columns

import os
import datetime as dt
from typing import Dict, List, Optional
import pandas as pd

def open_database(*, SUPABASE_DB_URL, print_header, project_connect):
    try:

        conn = project_connect(
            SUPABASE_DB_URL,
            connect_timeout=20,
        )

        conn.autocommit = False

        print(
            "[DB] Verbinding met database geopend."
        )

        return conn

    except Exception as exc:

        print_header(
            "DATABASEVERBINDING MISLUKT"
        )

        print(
            f"Type fout : {type(exc).__name__}"
        )

        print(
            f"Fout      : {exc}"
        )

        if getattr(exc, "pgcode", None):

            print(
                f"pgcode    : {exc.pgcode}"
            )

        if getattr(exc, "pgerror", None):

            print(
                f"pgerror   : {exc.pgerror}"
            )

        raise RuntimeError(
            f"Databaseverbinding mislukt: {exc}"
        ) from exc


def haal_kolommen_op(conn, tabel: str, *, sel_par_query=sel_par_query) -> List[str]:
    try:

        with conn.cursor() as cur:

            cur.execute(
                sel_par_query("""
                SELECT
                    column_name
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = %s
                ORDER BY ordinal_position
                """),
                (tabel,),
            )

            return [
                row[0]
                for row in cur.fetchall()
            ]

    except Exception as exc:

        try:
            conn.rollback()
        except Exception:
            pass

        raise RuntimeError(
            f"Kolommen van {tabel} konden "
            f"niet worden gelezen: {exc}"
        ) from exc


def controleer_database_schema(
    conn,
    *,
    VERWACHTE_FEATURES,
    haal_kolommen_op,
    input_columns=input_columns,
    print_header,
    sel_par_query=sel_par_query,
) -> Dict[str, List[str]]:
    vereiste_tabellen = [
        "sel_par",
        "xgboost_scores",
        "xgboost_runs",
    ]

    print_header(
        "DATABASE SCHEMA CONTROLEREN"
    )

    with conn.cursor() as cur:

        cur.execute(
            sel_par_query("""
            SELECT
                table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name = ANY(%s)
            ORDER BY table_name
            """),
            (vereiste_tabellen,),
        )

        gevonden = {
            row[0]
            for row in cur.fetchall()
        }

    ontbrekend = [
        tabel
        for tabel in vereiste_tabellen
        if tabel not in gevonden
    ]

    for tabel in vereiste_tabellen:

        if tabel in gevonden:

            print(
                f"  ✅ {tabel}"
            )

        else:

            print(
                f"  ❌ {tabel} ONTBREEKT"
            )

    if ontbrekend:

        raise RuntimeError(
            "Ontbrekende databasetabellen: "
            + ", ".join(ontbrekend)
        )

    schema = {}

    for tabel in vereiste_tabellen:

        schema[tabel] = haal_kolommen_op(
            conn,
            tabel,
        )

    required = {'ticker', 'datum', 'strategie_details',
                *('tech_' + name for name in VERWACHTE_FEATURES)}
    missing = required - set(schema['sel_par'])
    if missing:
        raise RuntimeError('sel_par mist invoerkolommen: ' + ', '.join(sorted(missing)))
    schema['selecties'] = input_columns('selecties')
    schema['generieke_technicals'] = input_columns('generieke_technicals')
    return schema


def controleer_belangrijke_kolommen(
    schema: Dict[str, List[str]],
    *,
    VERWACHTE_FEATURES,
    print_header,
) -> None:
    print_header(
        "BELANGRIJKE DATABASEKOLOMMEN"
    )

    vereisten_verplicht = {

        "generieke_technicals": [
            "ticker",
            "datum",
            *VERWACHTE_FEATURES,
        ],

        "selecties": [
            "ticker",
            "datum",
            "strategie",
            "koers",
            "beurs",
        ],

        "xgboost_scores": [
            "ticker",
            "datum",
            "model_versie",
            "horizon",
            "score",
            "rang",
            "n_gescoord",
            "strategieen",
        ],
    }

    fouten = []

    for tabel, vereist in vereisten_verplicht.items():

        werkelijk = schema.get(
            tabel,
            [],
        )

        print("")
        print(
            f"[{tabel}]"
        )

        ontbrekend = [
            kolom
            for kolom in vereist
            if kolom not in werkelijk
        ]

        if ontbrekend:

            print(
                "  ❌ Ontbrekend:"
            )

            for kolom in ontbrekend:

                print(
                    f"     - {kolom}"
                )

            fouten.append(
                f"{tabel}: "
                + ", ".join(ontbrekend)
            )

        else:

            print(
                "  ✅ Verplichte kolommen aanwezig."
            )

        if tabel == "xgboost_scores":

            for optioneel in [
                "koers",
                "beurs",
            ]:

                if optioneel in werkelijk:

                    print(
                        f"  ℹ️ Optioneel aanwezig: "
                        f"{optioneel}"
                    )

                else:

                    print(
                        f"  ℹ️ Optioneel ontbreekt: "
                        f"{optioneel} "
                        f"(geen probleem)"
                    )

    runs_kolommen = schema.get(
        "xgboost_runs",
        [],
    )

    print("")
    print(
        "[xgboost_runs]"
    )

    if runs_kolommen:

        print(
            "  ✅ Tabel aanwezig."
        )

        print(
            "  Kolommen: "
            + ", ".join(runs_kolommen)
        )

        if "horizon" in runs_kolommen:

            print(
                "  ℹ️ horizon aanwezig — "
                "wordt verplicht gevuld."
            )

    if fouten:

        print_header(
            "DATABASESCHEMA PAST NIET BIJ SCORE SCRIPT"
        )

        for fout in fouten:

            print(
                f"  - {fout}"
            )

        raise RuntimeError(
            "De database bevat niet alle "
            "vereiste kolommen."
        )


def haal_nieuwe_selecties_op(
    conn,
    *,
    LOOKBACK_DAGEN,
    VERWACHTE_FEATURES,
    load_feature_context,
    print_header,
    restrict_to_feature_cutoff,
    scoring_inputs,
    sel_par_query=sel_par_query,
    sql_ident,
    technical_day_sql,
) -> pd.DataFrame:
    print_header("NIEUWE SELECTIES OPHALEN")
    context = load_feature_context()
    grensdatum = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=LOOKBACK_DAGEN)
    columns = ", ".join(f't.{sql_ident(name)}' for name in VERWACHTE_FEATURES)
    query = f"""
        SELECT s.ticker, s.datum AS selectie_datum, s.strategie,
               s.koers AS selectie_koers, s.beurs,
               t.datum AS technische_datum, {columns}
        FROM public.selecties s
        LEFT JOIN public.generieke_technicals t
          ON t.ticker = s.ticker AND t.datum::date = {technical_day_sql()}
        WHERE s.datum::timestamptz >= %s
        ORDER BY s.datum::timestamptz DESC, s.ticker, s.created_at ASC NULLS LAST, s.id
    """
    try:
        raw = pd.read_sql_query(sel_par_query(query), conn, params=(grensdatum,))
    except Exception as exc:
        conn.rollback()
        raise RuntimeError("Ophalen van nieuwe selecties mislukt") from exc
    raw = restrict_to_feature_cutoff(raw, "selectie_datum", context)
    if raw.empty:
        return raw
    ready, coverage = scoring_inputs(
        raw, VERWACHTE_FEATURES, date_column="selectie_datum",
        min_coverage=float(os.getenv("MODEL_MIN_FEATURE_COVERAGE", "0.8")),
        max_age=int(os.getenv("MODEL_MAX_INPUT_AGE_DAYS", "7")), feature_context=context,
    )
    print(f"[invoer] {coverage}", flush=True)
    def combine_strategies(series):
        return "; ".join(sorted({str(value).strip() for value in series if pd.notna(value) and str(value).strip()}))
    aggregation = dict(strategie=combine_strategies, selectie_koers="first", beurs="first", technische_datum="first")
    aggregation.update({name:"first" for name in VERWACHTE_FEATURES})
    grouped = ready.groupby(["ticker", "selectie_datum"], as_index=False).agg(aggregation)
    grouped.attrs["feature_context"] = context
    return grouped


def haal_bestaande_scores_op(
    conn,
    df_selecties: pd.DataFrame,
    *,
    normaliseer_datum,
    sel_par_query=sel_par_query,
) -> set:
    if df_selecties.empty:

        return set()

    min_datum = (
        df_selecties[
            "selectie_datum"
        ].min()
    )

    query = """
        SELECT
            ticker,
            datum,
            model_versie,
            horizon
        FROM public.xgboost_scores
        WHERE datum::timestamptz >= %s
    """

    try:

        with conn.cursor() as cur:

            cur.execute(
                sel_par_query(query),
                (min_datum,),
            )

            rows = cur.fetchall()

    except Exception as exc:

        try:
            conn.rollback()
        except Exception:
            pass

        raise RuntimeError(
            "Bestaande XGBoost-scores "
            "konden niet worden gelezen: "
            f"{exc}"
        ) from exc

    bestaande = set()

    for (
        ticker,
        datum,
        model_versie,
        horizon,
    ) in rows:

        datum_norm = (
            normaliseer_datum(
                datum
            )
        )

        if datum_norm is not None:

            datum_key = (
                pd.Timestamp(
                    datum_norm
                ).date()
            )

        else:

            datum_key = datum

        bestaande.add(
            (
                str(ticker).strip(),
                datum_key,
                str(model_versie).strip(),
                str(horizon).strip(),
            )
        )

    print(
        f"[DB] Bestaande scorecombinaties: "
        f"{len(bestaande)}"
    )

    return bestaande


def sla_scores_op(
    conn,
    resultaten: List[Dict],
    schema: Dict[str, List[str]],
    *,
    MODEL_FILES,
    print_header,
    sel_par_query=sel_par_query,
    sql_ident,
    voeg_rang_toe,
) -> int:
    print_header(
        "SCORES OPSLAAN"
    )

    if not resultaten:

        print(
            "Geen nieuwe scores om op te slaan."
        )

        return 0

    # v1.2: rang en n_gescoord toevoegen vóór de INSERT.
    # Zonder deze stap faalt de INSERT met NotNullViolation.
    resultaten = voeg_rang_toe(resultaten)

    beschikbare_kolommen = schema.get(
        "xgboost_scores",
        [],
    )

    # v1.2: rang en n_gescoord staan nu in de verplichte lijst,
    # want de database-kolommen zijn NOT NULL.
    verplichte_kolommen = [
        "ticker",
        "datum",
        "model_versie",
        "horizon",
        "score",
        "rang",
        "n_gescoord",
        "strategieen",
    ]

    ontbrekend = [
        kolom
        for kolom in verplichte_kolommen
        if kolom not in beschikbare_kolommen
    ]

    if ontbrekend:

        raise RuntimeError(
            "xgboost_scores mist verplichte "
            "kolommen: "
            + ", ".join(ontbrekend)
        )

    optionele_kolommen = [
        "koers",
        "beurs",
    ]

    insert_kolommen = list(
        verplichte_kolommen
    )

    for kolom in optionele_kolommen:

        if kolom in beschikbare_kolommen:

            insert_kolommen.append(
                kolom
            )

            print(
                f"[DB] xgboost_scores.{kolom}: "
                "aanwezig — wordt opgeslagen."
            )

        else:

            print(
                f"[DB] xgboost_scores.{kolom}: "
                "niet aanwezig — wordt overgeslagen."
            )

    kolommen_sql = ",\n            ".join(
        sql_ident(kolom)
        for kolom in insert_kolommen
    )

    placeholders = ",\n            ".join(
        f"%({kolom})s"
        for kolom in insert_kolommen
    )

    query = f"""
        INSERT INTO public.xgboost_scores (
            {kolommen_sql}
        )
        VALUES (
            {placeholders}
        )
        ON CONFLICT DO NOTHING
        RETURNING 1
    """

    insert_resultaten = []

    for resultaat in resultaten:

        record = {
            kolom:
                resultaat.get(kolom)
            for kolom in insert_kolommen
        }

        insert_resultaten.append(
            record
        )

    try:

        # RETURNING maakt het aantal daadwerkelijk ingevoegde rijen betrouwbaar.
        # Bij ON CONFLICT DO NOTHING kan een rij immers worden overgeslagen.
        from common.xgboost_evaluation import ensure_journal, prepare_journal, journal_record
        journal = prepare_journal({h: MODEL_FILES[h] for h in {r['horizon'] for r in resultaten}})
        werkelijk_opgeslagen = 0
        with conn.cursor() as cur:
            ensure_journal(cur)
            for record in insert_resultaten:
                cur.execute(sel_par_query(query), record)
                if cur.fetchone() is not None:
                    journal_record(cur, record, journal)
                    werkelijk_opgeslagen += 1

        if os.getenv('ML_ARCHIVE_REQUIRED') == '1':
            from common.model_archive import archive_xgboost
            archive_xgboost(conn, resultaten, MODEL_FILES)
        conn.commit()

        print(
            f"✅ {werkelijk_opgeslagen} score(s) werkelijk opgeslagen "
            f"({len(resultaten) - werkelijk_opgeslagen} conflict(en) overgeslagen)."
        )

        return werkelijk_opgeslagen

    except Exception as exc:

        try:
            conn.rollback()
        except Exception:
            pass

        print(
            f"❌ Opslaan scores mislukt: "
            f"{type(exc).__name__}: {exc}"
        )

        raise


def bepaal_run_horizon(modellen: Dict[str, object], *, HORIZONS) -> str:
    beschikbare = [
        horizon
        for horizon in HORIZONS
        if horizon in modellen
    ]

    if not beschikbare:

        return HORIZONS[0]

    return ",".join(
        beschikbare
    )


def registreer_run(
    conn,
    schema: Dict[str, List[str]],
    status: str,
    aantal_selecties: int,
    aantal_scores: int,
    foutmelding: Optional[str]=None,
    modellen: Optional[Dict[str, object]]=None,
    *,
    HORIZONS,
    MODEL_VERSIE,
    bepaal_run_horizon,
    sel_par_query=sel_par_query,
    sql_ident,
) -> None:
    kolommen = schema.get(
        "xgboost_runs",
        [],
    )

    if not kolommen:

        print(
            "[RUN] Geen kolommen beschikbaar."
        )

        return

    if modellen:

        run_horizon = (
            bepaal_run_horizon(
                modellen
            )
        )

    else:

        run_horizon = HORIZONS[0]

    mogelijke_waarden = {

        "model_versie":
            MODEL_VERSIE,

        "horizon":
            run_horizon,

        "status":
            status,

        "aantal_selecties":
            int(aantal_selecties),

        "aantal_scores":
            int(aantal_scores),

        "foutmelding":
            (
                str(foutmelding)[:2000]
                if foutmelding
                else None
            ),

        "gestart_op":
            dt.datetime.now(
                dt.timezone.utc
            ),

        "voltooid_op":
            dt.datetime.now(
                dt.timezone.utc
            ),

        "datum":
            dt.datetime.now(
                dt.timezone.utc
            ),
    }

    bruikbaar = [
        kolom
        for kolom in mogelijke_waarden
        if kolom in kolommen
    ]

    if "horizon" in kolommen:

        if "horizon" not in bruikbaar:

            bruikbaar.append(
                "horizon"
            )

    if not bruikbaar:

        print(
            "[RUN] Geen herkenbare kolommen "
            "om run te registreren."
        )

        return

    kolommen_sql = ", ".join(
        sql_ident(kolom)
        for kolom in bruikbaar
    )

    placeholders = ", ".join(
        f"%({kolom})s"
        for kolom in bruikbaar
    )

    query = f"""
        INSERT INTO public.xgboost_runs (
            {kolommen_sql}
        )
        VALUES (
            {placeholders}
        )
    """

    waarden = {
        kolom:
            mogelijke_waarden[kolom]
        for kolom in bruikbaar
    }

    try:

        with conn.cursor() as cur:

            cur.execute(
                sel_par_query(query),
                waarden,
            )

        conn.commit()

        print(
            f"[RUN] Run geregistreerd: "
            f"{status} | "
            f"horizon={run_horizon}"
        )

    except Exception as exc:

        try:
            conn.rollback()
        except Exception:
            pass

        print(
            f"⚠️ Runregistratie mislukt: "
            f"{type(exc).__name__}: {exc}"
        )
