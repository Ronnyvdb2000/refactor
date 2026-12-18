#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
score_xgboost.py
================

Scoort NIEUWE selecties met de getrainde XGBoostV3-modellen.

Modellen:
    models/xgboostV3_10d_model.pkl
    models/xgboostV3_30d_model.pkl
    models/xgboostV3_60d_model.pkl

Werking:
- Beschikbare geldige modellen worden geladen.
- Ontbrekende modellen worden overgeslagen.
- Nieuwe selecties worden uit:
      generieke_technicals
      selecties
  gehaald.
- Alleen selecties binnen LOOKBACK_DAGEN worden verwerkt.
- Reeds opgeslagen combinaties worden niet opnieuw gescoord.
- Features en volgorde worden gecontroleerd tegen
  model.feature_names_in_.
- Nieuwe scores worden opgeslagen in xgboost_scores.
- TOP_N wordt naar Telegram/e-mail gestuurd.
- Een run wordt geregistreerd in xgboost_runs wanneer
  daarvoor geschikte kolommen aanwezig zijn.
- Echte fouten eindigen met exit code 1.

Belangrijk:
De score is een modelscore/rangorde.
Het is GEEN garantie en wordt niet als een gekalibreerde
beleggingskans geïnterpreteerd.

Database-aanpassing:
- xgboost_scores.koers is optioneel.
- xgboost_scores.beurs is optioneel.
- xgboost_runs.horizon wordt gevuld wanneer deze kolom bestaat.

Datum-aanpassing:
- selecties.datum, generieke_technicals.datum en
  xgboost_scores.datum kunnen als TEXT in PostgreSQL staan.
- Daarom worden datumvelden in de SQL expliciet naar
  timestamptz gecast.

Wijzigingen v1.1 (2026-10-04):
- haal_bestaande_scores_op: xgboost_scores.datum wordt nu ook
  naar timestamptz gecast (fout: text >= timestamp).
- haal_nieuwe_selecties_op: technische snapshot op de selectiedatum (weekend: vrijdag),
  met expliciete invoerdekking voordat er nieuwe scores worden opgeslagen.
  Historische as-of-fallback is verwijderd; oudere features worden niet
  gescoord buiten deze beperkte weekendregel.

Wijzigingen v1.2 (2026-10-06):
- sla_scores_op: 'rang' en 'n_gescoord' zijn NOT NULL in de
  database maar werden niet gevuld (NotNullViolation op
  xgboost_scores.rang). Nieuwe functie voeg_rang_toe() berekent
  per (model_versie, horizon, datum) een ranking: rang 1 =
  hoogste score, n_gescoord = aantal scores in die groep.
  Beide kolommen zijn nu opgenomen in verplichte_kolommen en
  worden vóór de INSERT ingevuld.

Wijzigingen v1.3 (2026-10-06):
- stuur_telegram: HTML-modus met klikbare Yahoo Finance-link per
  ticker ("📈 Grafiek"), vetgedrukte ticker en score. Nieuwe
  hulpfunctie bouw_telegram_bericht() zodat de opmaak los staat
  van het verzenden.
"""
from models import xgboost_score_storage as _xgboost_score_storage
from models import xgboost_score_reporting as _xgboost_score_reporting
from common.project_db import connect as project_connect
from common.model_definitions import (ML_FEATURES, RELATIVE_ML_FEATURES, ML_HORIZONS, TOP_SCORE_FRACTION, BASELINE_FEATURE)

from common.sel_par_inputs import sel_par_query, input_columns

import os
import html
from urllib.parse import quote
import sys
import smtplib
import traceback
import warnings
import datetime as dt

from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, List, Optional

import joblib
import pandas as pd
import psycopg2
import psycopg2.extras
import requests
import xgboost
import numpy as np
from common.model_inputs import InputUnavailable, scoring_inputs, technical_day_sql
from common.feature_pipeline import load_feature_context, restrict_to_feature_cutoff, context_summary


warnings.filterwarnings(
    "ignore",
    message="pandas only supports SQLAlchemy"
)


# ============================================================
# CONFIGURATIE
# ============================================================

MODEL_VERSIE = "xgboostV3"

HORIZONS = list(ML_HORIZONS)

TOP_N = int(
    os.getenv("TOP_N", "10")
)

LOOKBACK_DAGEN = int(
    os.getenv("LOOKBACK_DAGEN", "3")
)

SUPABASE_DB_URL = os.getenv(
    "SUPABASE_DB_URL",
    ""
).strip()

TELEGRAM_TOKEN = os.getenv(
    "TELEGRAM_TOKEN",
    ""
).strip()

TELEGRAM_CHAT_ID = os.getenv(
    "TELEGRAM_CHAT_ID",
    ""
).strip()

EMAIL_USER = os.getenv(
    "EMAIL_USER",
    ""
).strip()

EMAIL_PASS = os.getenv(
    "EMAIL_PASS",
    ""
).strip()

EMAIL_RECEIVER = os.getenv(
    "EMAIL_RECEIVER",
    ""
).strip()

MODEL_DIR = os.getenv(
    "XGBOOST_MODEL_DIR",
    "models"
).strip() or "models"

MODEL_FILES = {
    horizon: os.path.join(
        MODEL_DIR,
        f"{MODEL_VERSIE}_{horizon}_model.pkl",
    )
    for horizon in HORIZONS
}


# ============================================================
# EXACTE FEATURES UIT TRAINING
# ============================================================

VERWACHTE_FEATURES = list(ML_FEATURES)


# ============================================================
# ALGEMENE HULPFUNCTIES
# ============================================================

def print_header(titel: str) -> None:
    print("")
    print("=" * 70)
    print(titel)
    print("=" * 70)


def sql_ident(naam: str) -> str:
    """
    Maakt een veilige PostgreSQL identifier.

    Alleen eenvoudige databasekolomnamen zijn toegestaan.
    """

    if not naam:
        raise ValueError(
            "Lege SQL identifier."
        )

    if not naam.replace("_", "").isalnum():
        raise ValueError(
            f"Ongeldige SQL identifier: {naam!r}"
        )

    return '"' + naam.replace('"', '""') + '"'


def normaliseer_datum(waarde):
    if waarde is None:
        return None

    try:
        if pd.isna(waarde):
            return None
    except (TypeError, ValueError):
        pass

    try:
        ts = pd.to_datetime(
            waarde,
            errors="coerce",
        )

        if pd.isna(ts):
            return None

        return ts.to_pydatetime()

    except (TypeError, ValueError):
        return waarde


def format_score(score: float) -> str:
    return f"{float(score):.4f}"


def voeg_rang_toe(
    resultaten: List[Dict],
) -> List[Dict]:
    """
    Voegt 'rang' en 'n_gescoord' toe aan elke rij in resultaten.

    Rang 1 = hoogste score binnen dezelfde
    (model_versie, horizon, datum) van DEZE RUN.
    n_gescoord = aantal nieuwe scores in die groep.
    Dit is geen globale ranking van alle historisch opgeslagen scores.

    Werkt in-place: muteert de dicts in de lijst.
    """
    if not resultaten:
        return resultaten

    groepen: Dict[tuple, List[Dict]] = {}

    for r in resultaten:

        d = r.get("datum")

        try:
            d_key = (
                pd.Timestamp(d).date()
                if d is not None
                else None
            )
        except Exception:
            d_key = d

        key = (
            str(r.get("model_versie", "")),
            str(r.get("horizon", "")),
            d_key,
        )

        groepen.setdefault(key, []).append(r)

    for _, groep in groepen.items():

        gesorteerd = sorted(
            groep,
            key=lambda x: float(x.get("score", 0.0)),
            reverse=True,
        )

        n = len(gesorteerd)

        for i, r in enumerate(
            gesorteerd,
            start=1,
        ):
            r["rang"] = i
            r["n_gescoord"] = n

    return resultaten


# ============================================================
# CONFIGURATIE CONTROLEREN
# ============================================================

def controleer_configuratie() -> None:

    if not SUPABASE_DB_URL:
        raise RuntimeError(
            "SUPABASE_DB_URL ontbreekt. "
            "Deze variabele is verplicht."
        )

    if TOP_N < 1:
        raise RuntimeError(
            f"TOP_N moet minimaal 1 zijn. "
            f"Ontvangen: {TOP_N}"
        )

    if LOOKBACK_DAGEN < 0:
        raise RuntimeError(
            "LOOKBACK_DAGEN mag niet negatief zijn."
        )

    print_header(
        "XGBOOSTV3 SCORING"
    )

    print(
        f"Modelversie       : {MODEL_VERSIE}"
    )

    print(
        f"Horizons          : "
        f"{', '.join(HORIZONS)}"
    )

    print(
        f"TOP_N             : {TOP_N}"
    )

    print(
        f"LOOKBACK_DAGEN    : {LOOKBACK_DAGEN}"
    )

    print(
        f"Modelmap          : "
        f"{os.path.abspath(MODEL_DIR)}"
    )

    print(
        f"XGBoost versie    : "
        f"{xgboost.__version__}"
    )

    print(
        "Telegram          : "
        + (
            "geconfigureerd"
            if TELEGRAM_TOKEN
            and TELEGRAM_CHAT_ID
            else "niet geconfigureerd"
        )
    )

    print(
        "E-mail            : "
        + (
            "geconfigureerd"
            if EMAIL_USER
            and EMAIL_PASS
            and EMAIL_RECEIVER
            else "niet geconfigureerd"
        )
    )


# ============================================================
# DATABASE VERBINDING
# ============================================================

def open_database():

    """Delegate to :mod:`models.xgboost_score_storage` with current runtime settings."""
    return _xgboost_score_storage.open_database(
        SUPABASE_DB_URL=SUPABASE_DB_URL,
        print_header=print_header,
        project_connect=project_connect,
    )


# ============================================================
# DATABASE SCHEMA
# ============================================================

def haal_kolommen_op(
    conn,
    tabel: str,
) -> List[str]:

    """Delegate to :mod:`models.xgboost_score_storage` with current runtime settings."""
    return _xgboost_score_storage.haal_kolommen_op(
        conn,
        tabel,
        sel_par_query=sel_par_query,
    )


def controleer_database_schema(
    conn,
) -> Dict[str, List[str]]:

    """Delegate to :mod:`models.xgboost_score_storage` with current runtime settings."""
    return _xgboost_score_storage.controleer_database_schema(
        conn,
        VERWACHTE_FEATURES=VERWACHTE_FEATURES,
        haal_kolommen_op=haal_kolommen_op,
        input_columns=input_columns,
        print_header=print_header,
        sel_par_query=sel_par_query,
    )


# ============================================================
# BELANGRIJKE KOLOMMEN CONTROLEREN
# ============================================================

def controleer_belangrijke_kolommen(
    schema: Dict[str, List[str]],
) -> None:

    """Delegate to :mod:`models.xgboost_score_storage` with current runtime settings."""
    return _xgboost_score_storage.controleer_belangrijke_kolommen(
        schema,
        VERWACHTE_FEATURES=VERWACHTE_FEATURES,
        print_header=print_header,
    )


# ============================================================
# MODELLEN LADEN
# ============================================================

def laad_modellen() -> Dict[str, object]:

    print_header(
        "XGBOOSTV3 MODELLEN LADEN"
    )

    modellen = {}

    for horizon in HORIZONS:

        bestand = MODEL_FILES[horizon]

        print("")
        print(
            f"[{horizon}]"
        )

        print(
            f"  Bestand: {bestand}"
        )

        if not os.path.exists(bestand):

            print(
                "  ⏭️ Ontbreekt — wordt overgeslagen."
            )

            continue

        grootte = os.path.getsize(
            bestand
        )

        print(
            f"  Grootte: {grootte:,} bytes"
        )

        if grootte == 0:

            print(
                "  ❌ Bestand is leeg."
            )

            continue

        try:

            model = joblib.load(
                bestand
            )

            if not hasattr(
                model,
                "predict_proba",
            ):

                print(
                    "  ❌ Model heeft geen "
                    "predict_proba()."
                )

                continue

            if not hasattr(
                model,
                "feature_names_in_",
            ):

                print(
                    "  ❌ Model heeft geen "
                    "feature_names_in_."
                )

                continue

            model_features = list(
                model.feature_names_in_
            )

            if model_features != VERWACHTE_FEATURES:

                print(
                    "  ❌ Featurevolgorde komt "
                    "niet overeen."
                )

                print(
                    f"     Model    : "
                    f"{model_features}"
                )

                print(
                    f"     Verwacht : "
                    f"{VERWACHTE_FEATURES}"
                )

                continue

            print(
                "  ✅ Model geldig."
            )

            print(
                f"  Features: "
                f"{model_features}"
            )

            modellen[horizon] = model

        except Exception as exc:

            print(
                f"  ❌ Laden mislukt: "
                f"{type(exc).__name__}: {exc}"
            )

    if not modellen:

        raise RuntimeError(
            "Geen enkel geldig "
            "XGBoostV3-model beschikbaar."
        )

    print("")
    print(
        "Beschikbare modellen: "
        + ", ".join(
            modellen.keys()
        )
    )

    ontbrekend = [
        horizon
        for horizon in HORIZONS
        if horizon not in modellen
    ]

    if ontbrekend:

        print(
            "Overgeslagen horizons: "
            + ", ".join(ontbrekend)
        )

    return modellen


# ============================================================
# NIEUWE SELECTIES OPHALEN
# ============================================================

def haal_nieuwe_selecties_op(conn) -> pd.DataFrame:
    """Delegate to :mod:`models.xgboost_score_storage` with current runtime settings."""
    return _xgboost_score_storage.haal_nieuwe_selecties_op(
        conn,
        LOOKBACK_DAGEN=LOOKBACK_DAGEN,
        VERWACHTE_FEATURES=VERWACHTE_FEATURES,
        load_feature_context=load_feature_context,
        print_header=print_header,
        restrict_to_feature_cutoff=restrict_to_feature_cutoff,
        scoring_inputs=scoring_inputs,
        sel_par_query=sel_par_query,
        sql_ident=sql_ident,
        technical_day_sql=technical_day_sql,
    )


def haal_bestaande_scores_op(
    conn,
    df_selecties: pd.DataFrame,
) -> set:

    """Delegate to :mod:`models.xgboost_score_storage` with current runtime settings."""
    return _xgboost_score_storage.haal_bestaande_scores_op(
        conn,
        df_selecties,
        normaliseer_datum=normaliseer_datum,
        sel_par_query=sel_par_query,
    )


# ============================================================
# SCORE BEREKENEN
# ============================================================

def positieve_score(
    model,
    X: pd.DataFrame,
) -> float:

    probabilities = model.predict_proba(
        X
    )

    if getattr(
        probabilities,
        "ndim",
        0,
    ) != 2:

        raise RuntimeError(
            "predict_proba() gaf geen "
            "2D-array terug."
        )

    if probabilities.shape[1] != 2:
        raise RuntimeError(
            "Verwacht precies twee klassekansen bij binaire classificatie; "
            f"ontvangen: {probabilities.shape[1]}."
        )

    classes = list(
        getattr(
            model,
            "classes_",
            [],
        )
    )

    if len(classes) != 2 or set(classes) != {0, 1}:
        raise InputUnavailable("Model heeft geen expliciete binaire klassen 0 en 1")
    index = classes.index(1)

    value = float(probabilities[0, index])
    if not np.isfinite(value) or not 0 <= value <= 1:
        raise InputUnavailable("Model gaf geen geldige klassekans")
    return value


# ============================================================
# SELECTIES SCOREN
# ============================================================

def score_selecties(
    df_selecties: pd.DataFrame,
    modellen: Dict[str, object],
    bestaande: set,
) -> List[Dict]:

    print_header(
        "SELECTIES SCOREN"
    )

    resultaten = []
    prediction_errors = []

    if df_selecties.empty:

        print(
            "Geen selecties om te scoren."
        )

        return resultaten

    totaal = len(
        df_selecties
    )

    for positie, (_, rij) in enumerate(
        df_selecties.iterrows(),
        start=1,
    ):

        ticker = str(
            rij["ticker"]
        ).strip()

        selectie_datum_ts = pd.to_datetime(
            rij["selectie_datum"],
            errors="coerce",
        )

        if pd.isna(
            selectie_datum_ts
        ):

            print(
                f"[{positie}/{totaal}] "
                f"{ticker}: ongeldige datum."
            )

            continue

        datum_key = (
            selectie_datum_ts.date()
        )

        print(
            f"[{positie}/{totaal}] "
            f"{ticker} | "
            f"{datum_key} | "
            f"{rij.get('strategie', '')}"
        )

        X = pd.DataFrame(
            [
                {
                    feature:
                    float(rij[feature])
                    for feature
                    in VERWACHTE_FEATURES
                }
            ],
            columns=VERWACHTE_FEATURES,
        )

        for horizon, model in modellen.items():

            sleutel = (
                ticker,
                datum_key,
                MODEL_VERSIE,
                horizon,
            )

            if sleutel in bestaande:

                print(
                    f"   ⏭️ {horizon}: "
                    "al gescoord."
                )

                continue

            try:

                score = positieve_score(
                    model,
                    X,
                )

                if not pd.notna(
                    score
                ):

                    print(
                        f"   ❌ {horizon}: "
                        "score is NaN."
                    )

                    continue

                resultaat = {

                    "ticker":
                        ticker,

                    "datum":
                        selectie_datum_ts.to_pydatetime(),

                    "technische_datum": rij.get("technische_datum"),

                    "model_versie":
                        MODEL_VERSIE,

                    "horizon":
                        horizon,

                    "score":
                        float(score),

                    "strategieen":
                        str(
                            rij.get(
                                "strategie",
                                "",
                            )
                        ),

                    "koers":
                        (
                            float(
                                rij[
                                    "selectie_koers"
                                ]
                            )
                            if pd.notna(
                                rij.get(
                                    "selectie_koers"
                                )
                            )
                            else None
                        ),

                    "beurs":
                        str(
                            rij.get(
                                "beurs",
                                "",
                            )
                        ).strip(),
                }

                resultaten.append(
                    resultaat
                )

                print(
                    f"   ✅ {horizon}: "
                    f"{format_score(score)}"
                )

            except Exception as exc:
                prediction_errors.append(f"{ticker}/{horizon}: {type(exc).__name__}")
                print(
                    f"   ❌ {horizon}: "
                    f"{type(exc).__name__}: "
                    f"{exc}"
                )

    print("")
    print(
        f"Nieuwe scores berekend: "
        f"{len(resultaten)}"
    )

    if prediction_errors:
        raise InputUnavailable("Scoring onvolledig; geen nieuwe scores gepubliceerd: " + "; ".join(prediction_errors[:5]))
    return resultaten


# ============================================================
# SCORES OPSLAAN
# ============================================================

def sla_scores_op(
    conn,
    resultaten: List[Dict],
    schema: Dict[str, List[str]],
) -> int:

    """Delegate to :mod:`models.xgboost_score_storage` with current runtime settings."""
    return _xgboost_score_storage.sla_scores_op(
        conn,
        resultaten,
        schema,
        MODEL_FILES=MODEL_FILES,
        print_header=print_header,
        sel_par_query=sel_par_query,
        sql_ident=sql_ident,
        voeg_rang_toe=voeg_rang_toe,
    )


# ============================================================
# RUN REGISTREREN
# ============================================================

def bepaal_run_horizon(
    modellen: Dict[str, object],
) -> str:

    """Delegate to :mod:`models.xgboost_score_storage` with current runtime settings."""
    return _xgboost_score_storage.bepaal_run_horizon(
        modellen,
        HORIZONS=HORIZONS,
    )


def registreer_run(
    conn,
    schema: Dict[str, List[str]],
    status: str,
    aantal_selecties: int,
    aantal_scores: int,
    foutmelding: Optional[str] = None,
    modellen: Optional[Dict[str, object]] = None,
) -> None:

    """Delegate to :mod:`models.xgboost_score_storage` with current runtime settings."""
    return _xgboost_score_storage.registreer_run(
        conn,
        schema,
        status,
        aantal_selecties,
        aantal_scores,
        foutmelding,
        modellen,
        HORIZONS=HORIZONS,
        MODEL_VERSIE=MODEL_VERSIE,
        bepaal_run_horizon=bepaal_run_horizon,
        sel_par_query=sel_par_query,
        sql_ident=sql_ident,
    )


# ============================================================
# TOP RESULTATEN
# ============================================================

def bepaal_top_resultaten(
    resultaten: List[Dict],
) -> pd.DataFrame:

    """Delegate to :mod:`models.xgboost_score_reporting` with current runtime settings."""
    return _xgboost_score_reporting.bepaal_top_resultaten(
        resultaten,
        TOP_N=TOP_N,
    )


# ============================================================
# TELEGRAM — BERICHT OPBOUWEN (HTML)
# ============================================================

def bouw_telegram_bericht(
    df_top: pd.DataFrame,
) -> str:
    """
    Bouwt het Telegram-bericht in HTML-modus, met per ticker een
    klikbare link naar de Yahoo Finance-grafiek.
    """
    return _xgboost_score_reporting.bouw_telegram_bericht(
        df_top,
        TOP_N=TOP_N,
        context_summary=context_summary,
        normaliseer_datum=normaliseer_datum,
    )


# ============================================================
# TELEGRAM — VERSTUREN
# ============================================================

def meld_input_status(message):
    """Delegate to :mod:`models.xgboost_score_reporting` with current runtime settings."""
    return _xgboost_score_reporting.meld_input_status(
        message,
        TELEGRAM_CHAT_ID=TELEGRAM_CHAT_ID,
        TELEGRAM_TOKEN=TELEGRAM_TOKEN,
    )


def stuur_telegram(
    df_top: pd.DataFrame,
) -> bool:
    """
    Verstuurt het TOP-resultaten bericht via Telegram met HTML-opmaak
    (klikbare links, vetgedrukte tickers en scores).
    """
    return _xgboost_score_reporting.stuur_telegram(
        df_top,
        TELEGRAM_CHAT_ID=TELEGRAM_CHAT_ID,
        TELEGRAM_TOKEN=TELEGRAM_TOKEN,
        bouw_telegram_bericht=bouw_telegram_bericht,
    )


# ============================================================
# E-MAIL
# ============================================================

def stuur_email(
    df_top: pd.DataFrame,
) -> bool:

    """Delegate to :mod:`models.xgboost_score_reporting` with current runtime settings."""
    return _xgboost_score_reporting.stuur_email(
        df_top,
        EMAIL_PASS=EMAIL_PASS,
        EMAIL_RECEIVER=EMAIL_RECEIVER,
        EMAIL_USER=EMAIL_USER,
        MODEL_VERSIE=MODEL_VERSIE,
    )


# ============================================================
# SAMENVATTING
# ============================================================

def toon_samenvatting(
    modellen: Dict[str, object],
    df_selecties: pd.DataFrame,
    resultaten: List[Dict],
    opgeslagen: int,
    df_top: pd.DataFrame,
) -> None:

    """Delegate to :mod:`models.xgboost_score_reporting` with current runtime settings."""
    return _xgboost_score_reporting.toon_samenvatting(
        modellen,
        df_selecties,
        resultaten,
        opgeslagen,
        df_top,
        print_header=print_header,
    )


# ============================================================
# MAIN
# ============================================================

def main() -> int:

    starttijd = (
        dt.datetime.now(
            dt.timezone.utc
        )
    )

    conn = None

    modellen = {}

    schema = {}

    df_selecties = (
        pd.DataFrame()
    )

    resultaten = []

    opgeslagen = 0

    try:

        controleer_configuratie()

        print("")
        print(
            f"[START] "
            f"{starttijd.isoformat()}"
        )

        modellen = laad_modellen()

        conn = open_database()

        schema = (
            controleer_database_schema(
                conn
            )
        )

        controleer_belangrijke_kolommen(
            schema
        )

        df_selecties = (
            haal_nieuwe_selecties_op(
                conn
            )
        )

        if df_selecties.empty:

            print_header(
                "GEEN NIEUWE SELECTIES"
            )

            print(
                "Er zijn binnen "
                "LOOKBACK_DAGEN geen "
                "bruikbare nieuwe "
                "selecties gevonden."
            )

            registreer_run(
                conn,
                schema,
                status="geen_selecties",
                aantal_selecties=0,
                aantal_scores=0,
                modellen=modellen,
            )

            meld_input_status("XGBoost scoring: geen nieuwe selecties binnen het ingestelde venster.")
            return 0

        bestaande = (
            haal_bestaande_scores_op(
                conn,
                df_selecties,
            )
        )

        resultaten = (
            score_selecties(
                df_selecties,
                modellen,
                bestaande,
            )
        )

        opgeslagen = (
            sla_scores_op(
                conn,
                resultaten,
                schema,
            )
        )

        df_top = (
            bepaal_top_resultaten(
                resultaten
            )
        )

        df_top.attrs["feature_context"] = df_selecties.attrs.get("feature_context")

        telegram_ok = (
            stuur_telegram(
                df_top
            )
        )

        email_ok = (
            stuur_email(
                df_top
            )
        )

        registreer_run(
            conn,
            schema,
            status="succes",
            aantal_selecties=len(
                df_selecties
            ),
            aantal_scores=opgeslagen,
            modellen=modellen,
        )

        toon_samenvatting(
            modellen,
            df_selecties,
            resultaten,
            opgeslagen,
            df_top,
        )

        eindtijd = (
            dt.datetime.now(
                dt.timezone.utc
            )
        )

        duur = (
            eindtijd - starttijd
        )

        print("")
        print(
            f"[KLAAR] "
            f"{eindtijd.isoformat()}"
        )

        print(
            f"[DUUR] {duur}"
        )

        if df_top.empty:

            print(
                "[INFO] Geen nieuwe "
                "TOP-resultaten."
            )

        if (
            TELEGRAM_TOKEN
            and TELEGRAM_CHAT_ID
        ):

            print(
                "[INFO] Telegram status: "
                + (
                    "OK"
                    if telegram_ok
                    else "niet verzonden"
                )
            )

        if (
            EMAIL_USER
            and EMAIL_PASS
            and EMAIL_RECEIVER
        ):

            print(
                "[INFO] E-mail status: "
                + (
                    "OK"
                    if email_ok
                    else "niet verzonden"
                )
            )

        return 0

    except Exception as exc:

        print("")
        print("=" * 70)
        print(
            "❌ XGBOOSTV3 SCORING MISLUKT"
        )
        print("=" * 70)

        print(
            f"Type fout : "
            f"{type(exc).__name__}"
        )

        print(
            f"Fout      : {exc}"
        )

        print("")
        print(
            "VOLLEDIGE TRACEBACK:"
        )

        traceback.print_exc()
        reason = str(exc)[:600] if isinstance(exc, InputUnavailable) else type(exc).__name__
        meld_input_status("XGBoost scoring ONVOLLEDIG: " + reason)

        if conn is not None:

            try:

                registreer_run(
                    conn,
                    schema,
                    status="fout",
                    aantal_selecties=len(
                        df_selecties
                    ),
                    aantal_scores=opgeslagen,
                    foutmelding=str(
                        exc
                    )[:2000],
                    modellen=modellen,
                )

            except Exception as run_exc:

                print(
                    "[RUN] "
                    "Foutregistratie mislukt: "
                    f"{run_exc}"
                )

        return 1

    finally:

        if conn is not None:

            try:

                conn.close()

                print(
                    "[DB] Verbinding gesloten."
                )

            except Exception as exc:

                print(
                    "[DB] Sluiten verbinding "
                    f"mislukt: {exc}"
                )


# ============================================================
# PROGRAMMA START HIER
# ============================================================

if __name__ == "__main__":

    sys.exit(
        main()
)

