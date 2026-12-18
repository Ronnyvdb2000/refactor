#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
xgboostV3.py — wekelijkse hertraining per horizon (10d / 30d / 60d)

Versie 3.3

Belangrijk:
- Alleen succesvol getrainde modellen worden opgeslagen.
- Modellen worden eerst naar een tijdelijk bestand geschreven.
- Het tijdelijke bestand wordt gecontroleerd en daarna atomair vervangen.
- Een mislukte/te kleine/corrupte nieuwe training overschrijft nooit
  een bestaand geldig model.
- Een horizon met onvoldoende data veroorzaakt GEEN workflow failure.
- Ontbrekende modellen worden als "nog niet beschikbaar" behandeld.
- Een bestaand geldig model blijft behouden als een nieuwe training
  voor die horizon nog niet mogelijk is.
- Tijdssplit gebeurt op volledige datumgrenzen.
- Horizonafhankelijke wachtruimte scheidt trainingslabels van de testperiode.
"""
from models import xgboost_v3_artifacts as _xgboost_v3_artifacts
from models import xgboost_v3_reporting as _xgboost_v3_reporting
from common.project_db import connect as project_connect
from common.model_definitions import (ML_FEATURES, RELATIVE_ML_FEATURES, ML_HORIZONS, TOP_SCORE_FRACTION, BASELINE_FEATURE)

from common.temporal_contract import purge_before, valid_labels
from common.sel_par_inputs import sel_par_query

import os
import smtplib
import warnings
import datetime as dt

from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, List, Optional

import joblib
import pandas as pd
import psycopg2
import requests
import xgboost as xgb

from sklearn.metrics import roc_auc_score
from common.horizons import calendar_embargo
from common.model_publication import publication_gate, check_incumbents


warnings.filterwarnings(
    "ignore",
    message="pandas only supports SQLAlchemy"
)


# ============================================================
# CONFIGURATIE
# ============================================================

MODEL_VERSIE = "xgboostV3"
MODEL_DIR = "models"

HORIZONS = list(ML_HORIZONS)

FEATURE_COLUMNS = list(ML_FEATURES)

FEATURE_COLUMNS_RELATIEF = list(RELATIVE_ML_FEATURES)

TOP_N_FRACTIE = TOP_SCORE_FRACTION

BASELINE_KOLOM = BASELINE_FEATURE

AUC_VERSCHIL_WAARSCHUWING = 0.10

MIN_RIJEN_TRAINING = 30
MIN_RIJEN_TEST = 10

# Een geldig joblib-model hoort ruim groter te zijn dan dit.
# Dit is uitsluitend een sanity check; de echte controle
# gebeurt door joblib.load + predict_proba + features.
MIN_MODEL_BYTES = 1000


# ============================================================
# OMGEVING
# ============================================================

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

EMAIL_USER = os.getenv("EMAIL_USER", "")
EMAIL_PASS = os.getenv("EMAIL_PASS", "")
EMAIL_RECEIVER = os.getenv("EMAIL_RECEIVER", "")


# ============================================================
# SQL
# ============================================================

JOIN_QUERY = """
WITH fr_dedup AS (
    SELECT DISTINCT ON (ticker, datum)
        ticker,
        datum,
        fwd_ret_10d,
        fwd_ret_30d,
        fwd_ret_60d,
        label_end_10d, label_end_30d, label_end_60d, labels_review
    FROM forward_returns
    ORDER BY
        ticker,
        datum,
        (
            (fwd_ret_10d IS NOT NULL)::int +
            (fwd_ret_30d IS NOT NULL)::int +
            (fwd_ret_60d IS NOT NULL)::int
        ) DESC
)

SELECT
    gt.ticker,
    gt.datum,
    gt.atr14,
    gt.atr14_pct,
    gt.rsi14,
    gt.ibs,
    gt.ma50,
    gt.ma200,
    gt.pct_from_ma50,
    gt.pct_from_ma200,
    gt.vol_ratio_20d,
    gt.high52w,
    gt.pct_from_high52w,
    fr_dedup.fwd_ret_10d,
    fr_dedup.fwd_ret_30d,
    fr_dedup.fwd_ret_60d,
    fr_dedup.label_end_10d, fr_dedup.label_end_30d, fr_dedup.label_end_60d, fr_dedup.labels_review
FROM generieke_technicals gt

JOIN fr_dedup
    ON fr_dedup.ticker = gt.ticker
    AND fr_dedup.datum = gt.datum;
"""


NAN = float("nan")


# ============================================================
# HULPFUNCTIES
# ============================================================

def _is_nan(v) -> bool:

    if v is None:
        return True

    try:
        return bool(pd.isna(v))
    except Exception:
        return False


def _db_waarde(v):

    if _is_nan(v):
        return None

    return v


def _f(v, decimalen: int = 3) -> str:

    if _is_nan(v):
        return "n.v.t."

    return f"{v:.{decimalen}f}"


def _pr(v) -> str:

    if _is_nan(v):
        return "n.v.t."

    return f"{v:+.2f}%"


# ============================================================
# TELEGRAM
# ============================================================

def send_telegram(tekst: str) -> None:

    """Delegate to :mod:`models.xgboost_v3_reporting` with current runtime settings."""
    return _xgboost_v3_reporting.send_telegram(
        tekst,
        TELEGRAM_CHAT_ID=TELEGRAM_CHAT_ID,
        TELEGRAM_TOKEN=TELEGRAM_TOKEN,
    )


# ============================================================
# EMAIL
# ============================================================

def send_email(
    onderwerp: str,
    tekst: str,
) -> None:

    """Delegate to :mod:`models.xgboost_v3_reporting` with current runtime settings."""
    return _xgboost_v3_reporting.send_email(
        onderwerp,
        tekst,
        EMAIL_PASS=EMAIL_PASS,
        EMAIL_RECEIVER=EMAIL_RECEIVER,
        EMAIL_USER=EMAIL_USER,
    )


# ============================================================
# DATA
# ============================================================

def get_training_data(
    conn,
) -> pd.DataFrame:

    return pd.read_sql(
        sel_par_query(JOIN_QUERY),
        conn,
    )


def toon_data_diagnose(
    df: pd.DataFrame,
) -> None:

    print("")
    print("=" * 70)
    print("DATA-DIAGNOSE PER HORIZON")
    print("=" * 70)

    for horizon in HORIZONS:

        target = f"fwd_ret_{horizon}"

        if target not in df.columns:

            print(
                f"[{horizon}] {target}: "
                f"ONTBREEKT"
            )

            continue

        aantal_target = int(
            df[target].notna().sum()
        )

        aantal_datums = int(
            df.loc[
                df[target].notna(),
                "datum",
            ].nunique()
        )

        df_temp = df.dropna(
            subset=FEATURE_COLUMNS
            + [target, "datum"]
        )

        print(
            f"[{horizon}] "
            f"{target}: "
            f"{aantal_target} niet-lege labels | "
            f"{aantal_datums} datums | "
            f"{len(df_temp)} complete records"
        )

    print("=" * 70)
    print("")


# ============================================================
# EVALUATIE
# ============================================================

def top_n_gemiddelde(
    df: pd.DataFrame,
    sorteer_kolom: str,
    target: str,
    n_top: int,
    aflopend: bool,
) -> float:

    gesorteerd = df.sort_values(
        sorteer_kolom,
        ascending=not aflopend,
    )

    return float(
        gesorteerd
        .head(n_top)[target]
        .mean()
    )


# ============================================================
# MODEL TRAINEN
# ============================================================

def train_en_evalueer(
    train_df: pd.DataFrame,
    test_df: pd.DataFrame,
    features: List[str],
    target_column: str,
    n_top: int,
):

    model = xgb.XGBClassifier(
        n_estimators=150,
        learning_rate=0.03,
        max_depth=5,
        subsample=0.8,
        colsample_bytree=0.8,
        random_state=42,
        eval_metric="logloss",
    )

    model.fit(
        train_df[features],
        train_df["is_profitable"],
    )

    proba = model.predict_proba(
        test_df[features]
    )[:, 1]

    accuratesse = float(
        model.score(
            test_df[features],
            test_df["is_profitable"],
        )
    )

    if test_df["is_profitable"].nunique() < 2:

        auc = NAN

    else:

        auc = float(
            roc_auc_score(
                test_df["is_profitable"],
                proba,
            )
        )

    eval_df = test_df.assign(
        proba=proba
    )

    top_rendement = top_n_gemiddelde(
        eval_df,
        "proba",
        target_column,
        n_top,
        aflopend=True,
    )

    return (
        model,
        accuratesse,
        auc,
        top_rendement,
    )


# ============================================================
# RESULTAAT
# ============================================================

def leeg_resultaat(
    horizon: str,
    status: str,
    opmerking: str,
) -> Dict:

    return {
        "horizon": horizon,
        "status": status,
        "opmerking": opmerking,
        "n_train": None,
        "n_test": None,
        "split_datum": None,
        "accuratesse": NAN,
        "auc": NAN,
        "auc_relatief": NAN,
        "top_n": None,
        "top_model": NAN,
        "top_baseline": NAN,
        "top_relatief": NAN,
        "test_gem": NAN,
    }


# ============================================================
# MODEL VALIDATIE
# ============================================================

def valideer_modelbestand(
    bestandsnaam: str,
    features: List[str],
    horizon: str,
    stil: bool = False,
) -> bool:

    """Delegate to :mod:`models.xgboost_v3_artifacts` with current runtime settings."""
    return _xgboost_v3_artifacts.valideer_modelbestand(
        bestandsnaam,
        features,
        horizon,
        stil,
        MIN_MODEL_BYTES=MIN_MODEL_BYTES,
    )


# ============================================================
# MODEL OPSLAAN + CONTROLEREN
# ============================================================

def sla_model_veilig_op(
    model,
    horizon: str,
    features: List[str],
) -> str:

    """Delegate to :mod:`models.xgboost_v3_artifacts` with current runtime settings."""
    return _xgboost_v3_artifacts.sla_model_veilig_op(
        model,
        horizon,
        features,
        MIN_MODEL_BYTES=MIN_MODEL_BYTES,
        MODEL_DIR=MODEL_DIR,
        MODEL_VERSIE=MODEL_VERSIE,
        valideer_modelbestand=valideer_modelbestand,
    )


# ============================================================
# TRAINING PER HORIZON
# ============================================================

def train_voor_horizon(
    df: pd.DataFrame,
    horizon: str,
) -> Dict:

    embargo_dagen = calendar_embargo(horizon)

    target_column = (
        f"fwd_ret_{horizon}"
    )

    if target_column not in df.columns:

        msg = (
            f"doelkolom '{target_column}' "
            f"ontbreekt in de dataset"
        )

        print(
            f"[{horizon}] ⏭️ {msg}."
        )

        return leeg_resultaat(
            horizon,
            "geen_doelkolom",
            msg,
        )

    df_horizon = df.copy()

    # Eerst controleren hoeveel labels werkelijk bestaan.
    aantal_labels = int(
        df_horizon[target_column]
        .notna()
        .sum()
    )

    if aantal_labels == 0:

        msg = (
            f"geen ingevulde {target_column} "
            f"labels beschikbaar"
        )

        print(
            f"[{horizon}] ⏳ {msg}."
        )

        return leeg_resultaat(
            horizon,
            "onvoldoende_data",
            msg,
        )

    df_horizon["is_profitable"] = (
        df_horizon[target_column] > 0
    ).astype(int)

    df_clean = df_horizon.dropna(
        subset=FEATURE_COLUMNS
        + [target_column, "datum"]
    )

    if len(df_clean) < MIN_RIJEN_TRAINING:

        msg = (
            "nog niet genoeg data met "
            "ingevulde features "
            f"(minimaal {MIN_RIJEN_TRAINING} "
            f"vereist, nu {len(df_clean)})"
        )

        print(
            f"[{horizon}] ⏳ {msg}."
        )

        return leeg_resultaat(
            horizon,
            "onvoldoende_data",
            msg,
        )

    # --------------------------------------------------------
    # DATUMS NORMALISEREN
    # --------------------------------------------------------

    df_clean = df_clean.copy()

    df_clean["datum"] = pd.to_datetime(
        df_clean["datum"]
    )

    df_clean = (
        df_clean
        .sort_values("datum")
        .reset_index(drop=True)
    )

    unieke_datums = (
        df_clean["datum"]
        .drop_duplicates()
        .sort_values()
        .reset_index(drop=True)
    )

    if len(unieke_datums) < 2:

        msg = (
            "onvoldoende verschillende "
            "datums voor een tijdssplit"
        )

        print(
            f"[{horizon}] ⏳ {msg}."
        )

        return leeg_resultaat(
            horizon,
            "onvoldoende_datums",
            msg,
        )

    split_datum_index = int(
        len(unieke_datums) * 0.80
    )

    # Zorg dat er altijd minstens één datum
    # voor de testperiode overblijft.
    split_datum_index = min(
        max(split_datum_index, 1),
        len(unieke_datums) - 1,
    )

    split_datum = unieke_datums[
        split_datum_index
    ]

    # Een eerdere selectiedatum is niet genoeg: het latere rendement van
    # die rij mag niet doorlopen in de testperiode. De kalenderbenadering
    # volgt dezelfde horizonregels als de andere modellen in deze repo.
    train_grens = split_datum - pd.Timedelta(days=embargo_dagen)
    train_df = purge_before(df_clean[df_clean["datum"] < train_grens], horizon, split_datum)
    n_embargo = int(((df_clean["datum"] >= train_grens)
                     & (df_clean["datum"] < split_datum)).sum())
    print(f"[{horizon}] Tijdsscheiding: {embargo_dagen} kalenderdagen; "
          f"{n_embargo} rijen tussen {train_grens.date()} en "
          f"{split_datum.date()} uitgesloten van training.")

    test_df = df_clean[
        df_clean["datum"] >= split_datum
    ].copy()

    # --------------------------------------------------------
    # TESTSET CONTROLE
    # --------------------------------------------------------

    if len(test_df) < MIN_RIJEN_TEST:

        msg = (
            "te weinig recente data voor "
            "een tijdsgebaseerde test-set "
            f"(nu {len(test_df)}, minimaal "
            f"{MIN_RIJEN_TEST} vereist)"
        )

        print(
            f"[{horizon}] ⏳ {msg}."
        )

        return leeg_resultaat(
            horizon,
            "te_weinig_testdata",
            msg,
        )

    # --------------------------------------------------------
    # TRAINSET CONTROLE
    # --------------------------------------------------------

    if len(train_df) < MIN_RIJEN_TRAINING:

        msg = (
            f"te weinig data in de trainingsset na {embargo_dagen} kalenderdagen scheiding "
            f"(nu {len(train_df)}, minimaal "
            f"{MIN_RIJEN_TRAINING} vereist)"
        )

        print(
            f"[{horizon}] ⏳ {msg}."
        )

        return leeg_resultaat(
            horizon,
            "te_weinig_trainingdata",
            msg,
        )

    if (
        train_df["is_profitable"]
        .nunique()
        < 2
    ):

        msg = (
            "trainingsset bevat maar "
            "1 klasse (alles winst of alles verlies)"
        )

        print(
            f"[{horizon}] ⏳ {msg}."
        )

        return leeg_resultaat(
            horizon,
            "een_klasse",
            msg,
        )

    n_top = max(
        1,
        int(
            len(test_df)
            * TOP_N_FRACTIE
        ),
    )

    print(
        f"[{horizon}] Start training op "
        f"{len(train_df)} records "
        f"(vóór {train_grens}, testgrens {split_datum}), "
        f"test op {len(test_df)} "
        f"recentere records..."
    )

    # --------------------------------------------------------
    # HOOFDMODEL
    # --------------------------------------------------------

    (
        model,
        accuratesse,
        auc,
        top_model,
    ) = train_en_evalueer(
        train_df,
        test_df,
        FEATURE_COLUMNS,
        target_column,
        n_top,
    )

    # --------------------------------------------------------
    # BASELINE
    # --------------------------------------------------------

    top_baseline = top_n_gemiddelde(
        test_df,
        BASELINE_KOLOM,
        target_column,
        n_top,
        aflopend=False,
    )

    test_gem = float(
        test_df[target_column].mean()
    )

    # --------------------------------------------------------
    # CONTROLEMODEL
    # --------------------------------------------------------

    (
        _,
        _,
        auc_relatief,
        top_relatief,
    ) = train_en_evalueer(
        train_df,
        test_df,
        FEATURE_COLUMNS_RELATIEF,
        target_column,
        n_top,
    )

    print(
        f"[{horizon}] Model getraind. "
        f"Test-accuratesse: "
        f"{accuratesse * 100:.2f}% | "
        f"AUC: {_f(auc)}"
    )

    print(
        f"[{horizon}] Top {n_top}/"
        f"{len(test_df)} volgens model: "
        f"{target_column}="
        f"{top_model:.3f}% | "
        f"baseline ({BASELINE_KOLOM}): "
        f"{top_baseline:.3f}% | "
        f"hele test-set: "
        f"{test_gem:.3f}%"
    )

    print(
        f"[{horizon}] Controle-model: "
        f"AUC {_f(auc_relatief)} | "
        f"top {n_top}: "
        f"{_pr(top_relatief)}"
    )

    decision = publication_gate(
        model, version=MODEL_VERSIE, horizon=horizon, target_mode='abs',
        features=FEATURE_COLUMNS, train=train_df, test=test_df,
        metrics=dict(auc=auc, auc_relative=auc_relatief,
                     top_model=top_model, top_baseline=top_baseline),
        incumbent_paths=[os.path.join(MODEL_DIR, f'{MODEL_VERSIE}_{horizon}_model.pkl')],
    )
    published = decision['publish_advice'] == 'PUBLISH'
    if published:
        check_incumbents(decision)
        sla_model_veilig_op(model, horizon, FEATURE_COLUMNS)

    return {
        "horizon": horizon,
        "status": "getraind" if published else "kwaliteit_hold",
        "opmerking": None if published else "HOLD: " + "; ".join(decision["issues"]),
        "n_train": int(len(train_df)),
        "n_test": int(len(test_df)),
        "split_datum": str(
            split_datum.date()
        ),
        "accuratesse": accuratesse,
        "auc": auc,
        "auc_relatief": auc_relatief,
        "top_n": int(n_top),
        "top_model": top_model,
        "top_baseline": top_baseline,
        "top_relatief": top_relatief,
        "test_gem": test_gem,
    }


# ============================================================
# VORIGE RUNS
# ============================================================

def haal_vorige_runs(
    conn,
) -> Dict[str, Dict]:

    vorige: Dict[str, Dict] = {}

    query = """
        SELECT auc, run_datum
        FROM xgboost_runs
        WHERE model_versie = %(model_versie)s
          AND horizon = %(horizon)s
          AND status = 'getraind'
          AND auc IS NOT NULL
        ORDER BY run_datum DESC
        LIMIT 1;
    """

    for horizon in HORIZONS:

        with conn.cursor() as cur:

            cur.execute(
                sel_par_query(query),
                {
                    "model_versie": MODEL_VERSIE,
                    "horizon": horizon,
                },
            )

            rij = cur.fetchone()

        if rij:

            vorige[horizon] = {
                "auc": float(rij[0]),
                "run_datum": rij[1].strftime(
                    "%Y-%m-%d"
                ),
            }

    return vorige


# ============================================================
# LOGGEN
# ============================================================

def log_runs(
    conn,
    resultaten: List[Dict],
) -> None:

    query = """
        INSERT INTO xgboost_runs (
            model_versie,
            horizon,
            status,
            opmerking,
            n_train,
            n_test,
            split_datum,
            accuratesse,
            auc,
            auc_relatief,
            top_n,
            top_model_rendement,
            top_baseline_rendement,
            top_relatief_rendement,
            test_gemiddelde
        )
        VALUES (
            %(model_versie)s,
            %(horizon)s,
            %(status)s,
            %(opmerking)s,
            %(n_train)s,
            %(n_test)s,
            %(split_datum)s,
            %(accuratesse)s,
            %(auc)s,
            %(auc_relatief)s,
            %(top_n)s,
            %(top_model)s,
            %(top_baseline)s,
            %(top_relatief)s,
            %(test_gem)s
        );
    """

    with conn.cursor() as cur:

        for res in resultaten:

            params = {
                k: _db_waarde(v)
                for k, v in res.items()
            }

            params["model_versie"] = MODEL_VERSIE

            cur.execute(
                sel_par_query(query),
                params,
            )

    conn.commit()


# ============================================================
# WAARSCHUWINGEN
# ============================================================

def waarschuwingen(
    res: Dict,
) -> List[str]:

    """Delegate to :mod:`models.xgboost_v3_reporting` with current runtime settings."""
    return _xgboost_v3_reporting.waarschuwingen(
        res,
        AUC_VERSCHIL_WAARSCHUWING=AUC_VERSCHIL_WAARSCHUWING,
        _is_nan=_is_nan,
    )


# ============================================================
# BERICHT
# ============================================================

def auc_regel(
    res: Dict,
    vorig: Optional[Dict],
) -> str:

    """Delegate to :mod:`models.xgboost_v3_reporting` with current runtime settings."""
    return _xgboost_v3_reporting.auc_regel(
        res,
        vorig,
        _f=_f,
        _is_nan=_is_nan,
    )


def model_status(
    horizon: str,
) -> str:

    """Delegate to :mod:`models.xgboost_v3_reporting` with current runtime settings."""
    return _xgboost_v3_reporting.model_status(
        horizon,
        FEATURE_COLUMNS=FEATURE_COLUMNS,
        MODEL_DIR=MODEL_DIR,
        MODEL_VERSIE=MODEL_VERSIE,
        valideer_modelbestand=valideer_modelbestand,
    )


def bouw_bericht(
    resultaten: List[Dict],
    vorige: Dict[str, Dict],
    datum: str,
) -> str:

    """Delegate to :mod:`models.xgboost_v3_reporting` with current runtime settings."""
    return _xgboost_v3_reporting.bouw_bericht(
        resultaten,
        vorige,
        datum,
        BASELINE_KOLOM=BASELINE_KOLOM,
        _f=_f,
        _pr=_pr,
        auc_regel=auc_regel,
        model_status=model_status,
        waarschuwingen=waarschuwingen,
    )


# ============================================================
# CONTROLE ALLE MODELFILES
# ============================================================

def controleer_alle_modelbestanden() -> bool:

    """Delegate to :mod:`models.xgboost_v3_artifacts` with current runtime settings."""
    return _xgboost_v3_artifacts.controleer_alle_modelbestanden(
        FEATURE_COLUMNS=FEATURE_COLUMNS,
        HORIZONS=HORIZONS,
        MODEL_DIR=MODEL_DIR,
        MODEL_VERSIE=MODEL_VERSIE,
        valideer_modelbestand=valideer_modelbestand,
    )


# ============================================================
# ONGELDIGE PLACEHOLDERS OPRUIMEN
# ============================================================

def verwijder_ongeldige_placeholders() -> None:

    """Delegate to :mod:`models.xgboost_v3_artifacts` with current runtime settings."""
    return _xgboost_v3_artifacts.verwijder_ongeldige_placeholders(
        FEATURE_COLUMNS=FEATURE_COLUMNS,
        HORIZONS=HORIZONS,
        MIN_MODEL_BYTES=MIN_MODEL_BYTES,
        MODEL_DIR=MODEL_DIR,
        MODEL_VERSIE=MODEL_VERSIE,
        valideer_modelbestand=valideer_modelbestand,
    )


# ============================================================
# MAIN
# ============================================================

def train_xgboost3() -> None:

    db_url = os.environ.get(
        "SUPABASE_DB_URL"
    )

    if not db_url:

        raise RuntimeError(
            "SUPABASE_DB_URL ontbreekt "
            "in de omgeving."
        )

    datum = (
        dt.datetime.now(
            dt.timezone.utc
        )
        .strftime("%Y-%m-%d")
    )

    print(
        "Dataset ophalen uit Supabase "
        "(generieke_technicals + "
        "forward_returns)..."
    )

    conn = project_connect(
        db_url
    )

    resultaten = []
    vorige: Dict[str, Dict] = {}

    try:

        df = get_training_data(
            conn
        )

        print(
            f"{len(df)} gejoinde rijen "
            f"opgehaald."
        )

        print(
            f"Aantal features per model: "
            f"{len(FEATURE_COLUMNS)}"
        )

        toon_data_diagnose(
            df
        )

        # ----------------------------------------------------
        # OUDE 1-BYTE PLACEHOLDERS VERWIJDEREN
        # ----------------------------------------------------

        verwijder_ongeldige_placeholders()

        # ----------------------------------------------------
        # ALLE HORIZONS TRAINEN
        # ----------------------------------------------------

        for horizon in HORIZONS:

            resultaat = train_voor_horizon(
                df,
                horizon,
            )

            resultaten.append(
                resultaat
            )

        # ----------------------------------------------------
        # VORIGE RUNS
        # ----------------------------------------------------

        try:

            vorige = haal_vorige_runs(
                conn
            )

        except Exception as e:

            conn.rollback()

            print(
                "[WARN] vorige runs niet "
                f"op te halen: {e}"
            )

        # ----------------------------------------------------
        # RUN LOGGEN
        # ----------------------------------------------------

        try:

            log_runs(
                conn,
                resultaten,
            )

            print(
                "Run gelogd in "
                "xgboost_runs."
            )

        except Exception as e:

            conn.rollback()

            print(
                "[WARN] loggen in "
                f"xgboost_runs mislukt: {e}"
            )

    finally:

        conn.close()

    # --------------------------------------------------------
    # BERICHTEN
    # --------------------------------------------------------

    bericht = bouw_bericht(
        resultaten,
        vorige,
        datum,
    )

    send_telegram(
        bericht
    )

    send_email(
        f"XGBoostV3 hertraining {datum}",
        bericht,
    )

    print("")
    controleer_alle_modelbestanden()

    print(f"XGBoostV3 afgerond: {sum(r['status'] == 'getraind' for r in resultaten)} gepubliceerd, "
          f"{sum(r['status'] == 'kwaliteit_hold' for r in resultaten)} HOLD.")


# ============================================================
# START
# ============================================================

if __name__ == "__main__":

    train_xgboost3()

