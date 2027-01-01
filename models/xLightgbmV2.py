
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
xLightgbmV2.py
==============

LightGBM trainingsengine, opvolger van lightgbmV1
(methodiek xgboostV3).

WIJZIGINGEN T.O.V. V1
---------------------
1. EMBARGO: trainrijen waarvan het label (horizon) in de
   testperiode reikt worden weggelaten.
   Uitzetten met --geen-embargo.

2. TARGET: standaard marktneutraal ("excess"):
       1 = forward return > mediaan van dezelfde datum
   Met --target abs krijg je het V1-target.

3. EVALUATIE PER DATUM:
   Gemiddelde AUC per datum en gemiddelde Spearman IC per datum,
   naast de gepoolde AUC.

4. UITSCHIETERS:
   Top-20% rapporteert gemiddelde, mediaan en getrimd gemiddelde.

5. STRATEGIE-FILTER:
   --exclude-strategie sluit selecties van strategieën uit
   wanneer forward_returns een kolom `strategie` heeft.

6. EARLY STOPPING:
   Tijdsgebonden validatieset (laatste 15% van trainingsdatums),
   met embargo.

7. OPSLAG:
   Per horizon een pkl-bundel:
       model       -> model voor evaluatie
       model_full  -> model voor productie

8. AUC_VERSCHIL_WAARSCHUWING wordt gebruikt.

9. PREFLIGHT:
   Vooraf controleren of er genoeg data is per horizon.

10. NOTIFICATIES:
    Telegram en HTML-e-mail na de trainingsrun.

VERBETERINGEN IN DEZE VERSIE
----------------------------
11. pct() blijft voor fracties zoals accuracy.
12. pct_return() voor rendementen in procentpunten.
13. TRAIN/TEST toont rijen, unieke datums en datumbereik.
14. Embargoperiode wordt expliciet weergegeven.
15. Correcte rendementweergave in console, Telegram en e-mail.

GEBRUIK
-------
    python -m models.xLightgbmV2
    python -m models.xLightgbmV2 --horizons 10d
    python -m models.xLightgbmV2 --target abs
    python -m models.xLightgbmV2 --exclude-strategie bot_00db
    python -m models.xLightgbmV2 --strict
    python -m models.xLightgbmV2 --geen-notify

DATABASE
--------
Environment variable: SUPABASE_DB_URL

OUTPUT (results/)
-----------------
    lightgbmV2_<h>_model.pkl
    lightgbmV2_<h>_feature_importance.json
    lightgbmV2_<h>_correlations.json
    lightgbmV2_<h>_test_predictions.json
    lightgbmV2_summary.txt
"""
from models import lightgbm_v2_data as _lightgbm_v2_data
from models import lightgbm_v2_reporting as _lightgbm_v2_reporting
from common.project_db import connect as project_connect
from common.model_definitions import (ML_FEATURES, RELATIVE_ML_FEATURES, ML_HORIZONS, TOP_SCORE_FRACTION, BASELINE_FEATURE)

from common.temporal_contract import purge_before, purged_training, valid_labels
from common.sel_par_inputs import sel_par_query, input_columns
from common.horizons import calendar_embargo

import argparse
import datetime as dt
import html
import os
from common.reports import write_json
import smtplib
import sys
import warnings

from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import psycopg2
import requests

from scipy.stats import trim_mean
from sklearn.metrics import accuracy_score, roc_auc_score

warnings.filterwarnings("ignore")


# ============================================================
# CONFIGURATIE
# ============================================================

MODEL_VERSIE = "lightgbmV2"

HORIZONS_DEFAULT = ','.join(ML_HORIZONS)

TOP_N_FRACTIE = TOP_SCORE_FRACTION
TRIM_FRACTIE = 0.10

TRAIN_FRACTIE = 0.80
VALIDATIE_FRACTIE = 0.15

MIN_RIJEN_TRAINING = 100
MIN_RIJEN_TEST = 30
MIN_RIJEN_VALIDATIE = 50
MIN_RIJEN_PER_DATUM = 10
MIN_DATUMS = 20
DATUMS_WAARSCHUWING = 60

MAX_BOMEN = 1000
BOMEN_ZONDER_VALIDATIE = 400
EARLY_STOPPING_RONDES = 50

RANDOM_STATE = 42

RESULTS_DIR = os.environ.get("RESULTS_DIR", "results")
os.makedirs(RESULTS_DIR, exist_ok=True)

FEATURE_COLUMNS = list(ML_FEATURES)

FEATURE_COLUMNS_RELATIEF = list(RELATIVE_ML_FEATURES)

BASELINE_KOLOM = BASELINE_FEATURE

AUC_VERSCHIL_WAARSCHUWING = 0.10

AUC_ALARM = 0.50
AUC_GOED = 0.55


# ============================================================
# HULPFUNCTIES
# ============================================================

def is_nan(value):
    if value is None:
        return True

    try:
        return bool(pd.isna(value))
    except Exception:
        return False


def fmt(value, decimals=3):
    if is_nan(value):
        return "n.v.t."

    return f"{float(value):.{decimals}f}"


def pct(value, decimals=2):
    """
    Formatteert fracties als percentages.

    Voorbeeld:
        0.25 -> 25.00%

    Geschikt voor accuracy en vergelijkbare fracties.
    """
    if is_nan(value):
        return "n.v.t."

    return f"{float(value) * 100:.{decimals}f}%"


def pct_return(value, decimals=2):
    """
    Formatteert rendementen die al in procentpunten staan.

    Voorbeeld:
        2.50 -> 2.50%

    Geen extra vermenigvuldiging met 100.
    """
    if is_nan(value):
        return "n.v.t."

    return f"{float(value):.{decimals}f}%"


def safe_float(value):
    if is_nan(value):
        return None

    return float(value)


def horizon_dagen(horizon):
    return int(str(horizon).lower().replace("d", ""))


def embargo_kalenderdagen(horizon):
    return calendar_embargo(horizon)


def heeft_kolom(conn, tabel, kolom):
    """Delegate to :mod:`models.lightgbm_v2_data` with current runtime settings."""
    return _lightgbm_v2_data.heeft_kolom(
        conn,
        tabel,
        kolom,
        input_columns=input_columns,
        sel_par_query=sel_par_query,
    )


def bouw_query(met_strategie, uitsluiten):
    """Delegate to :mod:`models.lightgbm_v2_data` with current runtime settings."""
    return _lightgbm_v2_data.bouw_query(
        met_strategie,
        uitsluiten,
    )


def get_training_data(conn, uitsluiten):
    """Delegate to :mod:`models.lightgbm_v2_data` with current runtime settings."""
    return _lightgbm_v2_data.get_training_data(
        conn,
        uitsluiten,
        bouw_query=bouw_query,
        heeft_kolom=heeft_kolom,
        sel_par_query=sel_par_query,
    )


# ============================================================
# PREFLIGHT
# ============================================================

def preflight_report(df, horizons):
    """Delegate to :mod:`models.lightgbm_v2_data` with current runtime settings."""
    return _lightgbm_v2_data.preflight_report(
        df,
        horizons,
        MIN_DATUMS=MIN_DATUMS,
        MIN_RIJEN_TEST=MIN_RIJEN_TEST,
        MIN_RIJEN_TRAINING=MIN_RIJEN_TRAINING,
    )


# ============================================================
# DATA VOORBEREIDEN
# ============================================================

def prepare_horizon_data(df, horizon, target_mode):
    """Delegate to :mod:`models.lightgbm_v2_data` with current runtime settings."""
    return _lightgbm_v2_data.prepare_horizon_data(
        df,
        horizon,
        target_mode,
        FEATURE_COLUMNS=FEATURE_COLUMNS,
        MIN_RIJEN_PER_DATUM=MIN_RIJEN_PER_DATUM,
    )


# ============================================================
# CHRONOLOGISCHE SPLIT MET EMBARGO
# ============================================================

def time_split(df, horizon, embargo=True):
    """Delegate to :mod:`models.lightgbm_v2_data` with current runtime settings."""
    return _lightgbm_v2_data.time_split(
        df,
        horizon,
        embargo,
        DATUMS_WAARSCHUWING=DATUMS_WAARSCHUWING,
        MIN_DATUMS=MIN_DATUMS,
        MIN_RIJEN_PER_DATUM=MIN_RIJEN_PER_DATUM,
        MIN_RIJEN_TEST=MIN_RIJEN_TEST,
        MIN_RIJEN_TRAINING=MIN_RIJEN_TRAINING,
        TRAIN_FRACTIE=TRAIN_FRACTIE,
        embargo_kalenderdagen=embargo_kalenderdagen,
        purged_training=purged_training,
    )


def split_validatie(train_df, horizon, embargo=True):
    """Delegate to :mod:`models.lightgbm_v2_data` with current runtime settings."""
    return _lightgbm_v2_data.split_validatie(
        train_df,
        horizon,
        embargo,
        MIN_RIJEN_PER_DATUM=MIN_RIJEN_PER_DATUM,
        MIN_RIJEN_TRAINING=MIN_RIJEN_TRAINING,
        MIN_RIJEN_VALIDATIE=MIN_RIJEN_VALIDATIE,
        VALIDATIE_FRACTIE=VALIDATIE_FRACTIE,
        embargo_kalenderdagen=embargo_kalenderdagen,
        purged_training=purged_training,
    )


# ============================================================
# CORRELATIE
# ============================================================

def calculate_correlations(
    train_df,
    target_column,
    horizon,
):
    print()
    print(
        f"[{horizon}] Correlatieanalyse "
        f"op TRAINING-set..."
    )

    rows = []

    target = pd.to_numeric(
        train_df[target_column],
        errors="coerce",
    )

    for feature in FEATURE_COLUMNS:
        x = pd.to_numeric(
            train_df[feature],
            errors="coerce",
        )

        valid = pd.concat(
            [x, target],
            axis=1,
        ).dropna()

        if len(valid) < 10:
            pearson = np.nan
            spearman = np.nan

        else:
            pearson = valid.iloc[:, 0].corr(
                valid.iloc[:, 1],
                method="pearson",
            )

            spearman = valid.iloc[:, 0].corr(
                valid.iloc[:, 1],
                method="spearman",
            )

        rows.append(
            {
                "feature": feature,
                "pearson": pearson,
                "spearman": spearman,
                "abs_pearson": (
                    abs(pearson)
                    if not pd.isna(pearson)
                    else np.nan
                ),
                "abs_spearman": (
                    abs(spearman)
                    if not pd.isna(spearman)
                    else np.nan
                ),
            }
        )

    result = (
        pd.DataFrame(rows)
        .sort_values(
            "abs_spearman",
            ascending=False,
        )
    )

    filename = os.path.join(
        RESULTS_DIR,
        f"{MODEL_VERSIE}_{horizon}_correlations.json",
    )

    write_json(result, filename)

    for _, row in result.head(10).iterrows():
        print(
            f"  {row['feature']:<22} "
            f"Pearson {fmt(row['pearson'])} | "
            f"Spearman {fmt(row['spearman'])}"
        )

    return result


# ============================================================
# MODEL
# ============================================================

def create_lightgbm_model(n_estimators):
    return lgb.LGBMClassifier(
        objective="binary",
        boosting_type="gbdt",
        n_estimators=int(n_estimators),
        learning_rate=0.03,
        num_leaves=31,
        max_depth=6,
        min_child_samples=40,
        subsample=0.80,
        subsample_freq=1,
        colsample_bytree=0.80,
        reg_alpha=0.10,
        reg_lambda=0.50,
        random_state=RANDOM_STATE,
        n_jobs=-1,
        verbosity=-1,
        importance_type="gain",
    )


def per_datum_metrics(
    df,
    prob_col,
    ret_col,
    target_col,
):
    aucs = []
    ics = []

    for _, grp in df.groupby("datum"):
        if len(grp) < MIN_RIJEN_PER_DATUM:
            continue

        if grp[target_col].nunique() == 2:
            aucs.append(
                roc_auc_score(
                    grp[target_col],
                    grp[prob_col],
                )
            )

        ic = grp[prob_col].corr(
            grp[ret_col],
            method="spearman",
        )

        if not pd.isna(ic):
            ics.append(ic)

    return (
        float(np.mean(aucs))
        if aucs
        else np.nan,

        float(np.mean(ics))
        if ics
        else np.nan,

        len(aucs),
    )


def train_model(
    train_df,
    test_df,
    features,
    target_column,
    horizon,
    embargo,
):
    fit_df, val_df = split_validatie(
        train_df,
        horizon,
        embargo,
    )

    if val_df is not None:
        model = create_lightgbm_model(
            MAX_BOMEN
        )

        model.fit(
            fit_df[features],
            fit_df["target"],
            eval_set=[
                (
                    val_df[features],
                    val_df["target"],
                )
            ],
            eval_metric="auc",
            callbacks=[
                lgb.early_stopping(
                    EARLY_STOPPING_RONDES,
                    verbose=False,
                )
            ],
        )

        best_iteration = int(
            getattr(
                model,
                "best_iteration_",
                0,
            )
            or MAX_BOMEN
        )

    else:
        model = create_lightgbm_model(
            BOMEN_ZONDER_VALIDATIE
        )

        model.fit(
            train_df[features],
            train_df["target"],
        )

        best_iteration = BOMEN_ZONDER_VALIDATIE

    X_test = test_df[features]
    y_test = test_df["target"]

    probabilities = model.predict_proba(
        X_test
    )[:, 1]

    predictions = (
        probabilities >= 0.50
    ).astype(int)

    accuracy = accuracy_score(
        y_test,
        predictions,
    )

    auc = (
        roc_auc_score(
            y_test,
            probabilities,
        )
        if y_test.nunique() >= 2
        else np.nan
    )

    auc_abs = (
        roc_auc_score(
            test_df["is_profitable"],
            probabilities,
        )
        if test_df["is_profitable"].nunique() >= 2
        else np.nan
    )

    result = test_df.copy()

    result["model_probability"] = probabilities
    result["model_prediction"] = predictions

    auc_datum, ic_datum, n_datums = per_datum_metrics(
        result,
        "model_probability",
        target_column,
        "target",
    )

    metrics = {
        "accuracy": accuracy,
        "auc": auc,
        "auc_abs": auc_abs,
        "auc_datum": auc_datum,
        "ic_datum": ic_datum,
        "n_datums_eval": n_datums,
        "used_validation": val_df is not None,
    }

    return (
        model,
        result,
        metrics,
        best_iteration,
    )


def top_n_stats(
    df,
    sort_column,
    target_column,
    n_top,
    descending=True,
):
    ordered = df.sort_values(
        sort_column,
        ascending=not descending,
    )

    selected = ordered.head(n_top)[
        target_column
    ]

    if selected.empty:
        return {
            "gem": np.nan,
            "med": np.nan,
            "trim": np.nan,
        }

    return {
        "gem": float(selected.mean()),
        "med": float(selected.median()),
        "trim": float(
            trim_mean(
                selected.values,
                TRIM_FRACTIE,
            )
        ),
    }


def save_feature_importance(
    model,
    features,
    horizon,
):
    importance = pd.DataFrame(
        {
            "feature": features,

            "importance_gain": (
                model.booster_.feature_importance(
                    importance_type="gain"
                )
            ),

            "importance_split": (
                model.booster_.feature_importance(
                    importance_type="split"
                )
            ),
        }
    ).sort_values(
        "importance_gain",
        ascending=False,
    )

    filename = os.path.join(
        RESULTS_DIR,
        f"{MODEL_VERSIE}_{horizon}_feature_importance.json",
    )

    write_json(importance, filename)

    print()
    print(f"[{horizon}] Feature importance:")

    for _, row in importance.iterrows():
        print(
            f"  {row['feature']:<22} "
            f"gain={row['importance_gain']:.2f} "
            f"split={int(row['importance_split'])}"
        )

    return importance


# ============================================================
# ÉÉN HORIZON
# ============================================================

def train_horizon(
    df,
    horizon,
    target_mode,
    embargo,
    uitgesloten,
):
    print()
    print()

    print("=" * 70)
    print(
        f"LIGHTGBM V2 — HORIZON {horizon} "
        f"— target={target_mode}"
    )
    print("=" * 70)

    target_column = f"fwd_ret_{horizon}"

    work = prepare_horizon_data(
        df,
        horizon,
        target_mode,
    )

    print(
        f"[{horizon}] Bruikbare rijen: {len(work):,}"
    )
    print(
        f"[{horizon}] Tickers: "
        f"{work['ticker'].nunique():,}"
    )
    print(
        f"[{horizon}] Datums : "
        f"{work['datum'].nunique():,}"
    )

    train_df, test_df, split_date, train_einde = time_split(
        work,
        horizon,
        embargo,
    )

    # ========================================================
    # VERBETERING 2: UITGEBREIDE TRAIN/TEST-DIAGNOSTIEK
    # ========================================================

    print(
        f"[{horizon}] Splitdatum : "
        f"{split_date.date()}"
    )

    print(
        f"[{horizon}] TRAIN: "
        f"{len(train_df):,} rijen, "
        f"{train_df['datum'].nunique():,} datums "
        f"({train_df['datum'].min().date()} "
        f"t/m {train_df['datum'].max().date()})"
    )

    print(
        f"[{horizon}] TEST : "
        f"{len(test_df):,} rijen, "
        f"{test_df['datum'].nunique():,} datums "
        f"({test_df['datum'].min().date()} "
        f"t/m {test_df['datum'].max().date()})"
    )

    embargo_dagen = (
        embargo_kalenderdagen(horizon)
        if embargo
        else 0
    )

    print(
        f"[{horizon}] Embargo: "
        f"{embargo_dagen} kalenderdagen"
    )

    if embargo:
        print(
            f"[{horizon}] Embargo-periode: "
            f"na {train_einde.date()} "
            f"tot en met {split_date.date()} "
            f"(test start na splitdatum)"
        )

    print(
        f"[{horizon}] Basisrate target: "
        f"train {train_df['target'].mean():.3f} | "
        f"test {test_df['target'].mean():.3f}"
    )

    # ========================================================
    # CORRELATIE
    # ========================================================

    calculate_correlations(
        train_df,
        target_column,
        horizon,
    )

    # ========================================================
    # VOLLEDIG MODEL
    # ========================================================

    print(
        f"\n[{horizon}] "
        f"Volledig LightGBM-model trainen..."
    )

    model, test_predictions, metrics, best_iteration = train_model(
        train_df,
        test_df,
        FEATURE_COLUMNS,
        target_column,
        horizon,
        embargo,
    )

    from common.model_archive import archive_candidate
    archive_candidate(test_predictions.assign(score=test_predictions['model_probability']),
                      model='lightgbm', version=MODEL_VERSIE, horizon=horizon,
                      target=target_mode, train=train_df, features=FEATURE_COLUMNS, estimator=model,
                      config={'embargo': embargo, 'candidate_only': True})

    n_top = max(
        1,
        int(
            len(test_predictions) * TOP_N_FRACTIE
        ),
    )

    top_model = top_n_stats(
        test_predictions,
        "model_probability",
        target_column,
        n_top,
        True,
    )

    top_baseline = top_n_stats(
        test_predictions,
        BASELINE_KOLOM,
        target_column,
        n_top,
        False,
    )

    test_stats = {
        "gem": float(
            test_predictions[target_column].mean()
        ),

        "med": float(
            test_predictions[target_column].median()
        ),

        "trim": float(
            trim_mean(
                test_predictions[target_column].values,
                TRIM_FRACTIE,
            )
        ),
    }

    # ========================================================
    # CONTROLEMODEL
    # ========================================================

    print(
        f"\n[{horizon}] Controlemodel trainen..."
    )

    control_model, control_predictions, control_metrics, _ = train_model(
        train_df,
        test_df,
        FEATURE_COLUMNS_RELATIEF,
        target_column,
        horizon,
        embargo,
    )

    top_control = top_n_stats(
        control_predictions,
        "model_probability",
        target_column,
        n_top,
        True,
    )

    save_feature_importance(
        model,
        FEATURE_COLUMNS,
        horizon,
    )

    # ========================================================
    # PRODUCTIEMODEL
    # ========================================================

    n_full = max(
        50,
        int(best_iteration * 1.10),
    )

    model_full = create_lightgbm_model(
        n_full
    )

    full_training = purged_training(work, horizon, pd.Timestamp.now(tz='UTC'), target_mode=target_mode, min_per_date=MIN_RIJEN_PER_DATUM)
    if len(full_training) < MIN_RIJEN_TRAINING or full_training.target.nunique() < 2:
        raise RuntimeError('Onvoldoende bekende labels voor het volledige model')
    model_full.fit(
        full_training[FEATURE_COLUMNS],
        full_training["target"],
    )

    bundle = {
        "versie": MODEL_VERSIE,
        "horizon": horizon,
        "target_mode": target_mode,
        "features": list(FEATURE_COLUMNS),
        "split_date": str(split_date),
        "embargo": bool(embargo),
        "best_iteration": best_iteration,
        "uitgesloten_strategieen": list(uitgesloten),
        "model": model,
        "model_full": model_full,
    }

    os.makedirs("models", exist_ok=True)
    model_filename = os.path.join(
        "models",
        f"{MODEL_VERSIE}_{horizon}_model.pkl",
    )

    joblib.dump(
        bundle,
        model_filename,
    )

    # Scoor de nieuwste selectiedag, zodat het rapport dit model toont.
    from common.candidate_picks import publish_candidate_picks
    publish_candidate_picks(
        model_full, FEATURE_COLUMNS, model='lightgbm', version=MODEL_VERSIE,
        horizon=horizon, target=target_mode, train=full_training,
        config={'test_auc': None if pd.isna(metrics['auc']) else float(metrics['auc'])})

    # ========================================================
    # TESTVOORSPELLINGEN
    # ========================================================

    predictions_filename = os.path.join(
        RESULTS_DIR,
        f"{MODEL_VERSIE}_{horizon}_test_predictions.json",
    )

    output_columns = [
        "ticker",
        "datum",
        target_column,
        "target",
        "model_probability",
        "model_prediction",
        BASELINE_KOLOM,
    ]

    write_json(
        test_predictions[output_columns].sort_values("model_probability", ascending=False),
        predictions_filename,
    )

    # ========================================================
    # AUC-CONTROLE
    # ========================================================

    if (
        not pd.isna(metrics["auc"])
        and not pd.isna(control_metrics["auc"])
    ):
        auc_delta = (
            metrics["auc"]
            - control_metrics["auc"]
        )
    else:
        auc_delta = np.nan

    auc_waarschuwing = (
        not pd.isna(auc_delta)
        and abs(auc_delta)
        > AUC_VERSCHIL_WAARSCHUWING
    )

    # ========================================================
    # RESULTATEN
    # ========================================================

    print()
    print("-" * 70)
    print(f"[{horizon}] RESULTAAT")
    print("-" * 70)

    print(
        f"Train / Test         : "
        f"{len(train_df):,} / {len(test_df):,}"
    )

    print(
        f"Tickers              : "
        f"{work['ticker'].nunique():,}"
    )

    print(
        f"Early stopping       : "
        f"{metrics['used_validation']} "
        f"(best_iteration={best_iteration})"
    )

    print(
        f"Accuracy             : "
        f"{metrics['accuracy'] * 100:.2f}%"
    )

    print(
        f"AUC (target)         : "
        f"{fmt(metrics['auc'])}"
    )

    print(
        f"AUC (fwd_ret > 0)    : "
        f"{fmt(metrics['auc_abs'])}"
    )

    print(
        f"AUC per datum (gem.) : "
        f"{fmt(metrics['auc_datum'])} "
        f"over {metrics['n_datums_eval']} datums"
    )

    print(
        f"IC per datum (gem.)  : "
        f"{fmt(metrics['ic_datum'])}"
    )

    print(
        f"Controle AUC         : "
        f"{fmt(control_metrics['auc'])}"
    )

    print(
        f"Controle AUC/datum   : "
        f"{fmt(control_metrics['auc_datum'])}"
    )

    print(
        f"AUC verschil         : "
        f"{fmt(auc_delta)}"
    )

    if auc_waarschuwing:
        print(
            f"  !! WAARSCHUWING: "
            f"|AUC verschil| > "
            f"{AUC_VERSCHIL_WAARSCHUWING:.2f}: "
            f"het volledige model leunt mogelijk "
            f"op absolute prijsniveaus."
        )

    # ========================================================
    # VERBETERING 3: CORRECTE RENDEMENTWEERGAVE
    # ========================================================

    print()
    print(
        f"Top {n_top} (20%)        "
        f"gem      med      getrimd"
    )

    for naam, st in (
        ("model   ", top_model),
        ("baseline", top_baseline),
        ("controle", top_control),
        ("testset ", test_stats),
    ):
        print(
            f"  {naam}           "
            f"{pct_return(st['gem']):>8} "
            f"{pct_return(st['med']):>8} "
            f"{pct_return(st['trim']):>8}"
        )

    print(
        f"\nModel opgeslagen: {model_filename}"
    )

    return {
        "horizon": horizon,
        "status": "getraind",
        "reden": "",
        "target_mode": target_mode,
        "n_total": len(work),
        "n_train": len(train_df),
        "n_test": len(test_df),
        "n_tickers": work["ticker"].nunique(),
        "split_date": str(split_date),
        "accuracy": metrics["accuracy"],
        "auc": metrics["auc"],
        "auc_abs": metrics["auc_abs"],
        "auc_datum": metrics["auc_datum"],
        "ic_datum": metrics["ic_datum"],
        "control_auc": control_metrics["auc"],
        "auc_delta": auc_delta,
        "auc_waarschuwing": auc_waarschuwing,
        "top_n": n_top,
        "top_model_gem": top_model["gem"],
        "top_model_med": top_model["med"],
        "top_model_trim": top_model["trim"],
        "top_baseline_gem": top_baseline["gem"],
        "top_baseline_med": top_baseline["med"],
        "top_baseline_trim": top_baseline["trim"],
        "top_control_gem": top_control["gem"],
        "test_gem": test_stats["gem"],
        "test_med": test_stats["med"],
        "test_trim": test_stats["trim"],
        "model_file": model_filename,
        "fout": "",
    }


def fout_resultaat(
    horizon,
    target_mode,
    fout,
):
    reden = str(fout)

    leeg = {
        "horizon": horizon,
        "status": "overgeslagen",
        "reden": reden,
        "target_mode": target_mode,
        "n_total": 0,
        "n_train": 0,
        "n_test": 0,
        "n_tickers": 0,
        "split_date": "",
        "auc_waarschuwing": False,
        "top_n": 0,
        "model_file": "",
        "fout": reden,
    }

    for sleutel in (
        "accuracy",
        "auc",
        "auc_abs",
        "auc_datum",
        "ic_datum",
        "control_auc",
        "auc_delta",
        "top_model_gem",
        "top_model_med",
        "top_model_trim",
        "top_baseline_gem",
        "top_baseline_med",
        "top_baseline_trim",
        "top_control_gem",
        "test_gem",
        "test_med",
        "test_trim",
    ):
        leeg[sleutel] = np.nan

    return leeg


# ============================================================
# SUMMARY FILE
# ============================================================

def write_summary(results, args):
    """Delegate to :mod:`models.lightgbm_v2_reporting` with current runtime settings."""
    return _lightgbm_v2_reporting.write_summary(
        results,
        args,
        MODEL_VERSIE=MODEL_VERSIE,
        RESULTS_DIR=RESULTS_DIR,
        safe_float=safe_float,
    )


# ============================================================
# NOTIFICATIES — TELEGRAM
# ============================================================

def _esc(s):
    """Delegate to :mod:`models.lightgbm_v2_reporting` with current runtime settings."""
    return _lightgbm_v2_reporting._esc(
        s,
    )


def _status_emoji(result):
    """Delegate to :mod:`models.lightgbm_v2_reporting` with current runtime settings."""
    return _lightgbm_v2_reporting._status_emoji(
        result,
        AUC_ALARM=AUC_ALARM,
        AUC_GOED=AUC_GOED,
        is_nan=is_nan,
    )


def maak_telegram_bericht(results, args):
    """Delegate to :mod:`models.lightgbm_v2_reporting` with current runtime settings."""
    return _lightgbm_v2_reporting.maak_telegram_bericht(
        results,
        args,
        _esc=_esc,
        _status_emoji=_status_emoji,
        fmt=fmt,
        is_nan=is_nan,
        pct_return=pct_return,
    )


def stuur_telegram(tekst):
    """Delegate to :mod:`models.lightgbm_v2_reporting` with current runtime settings."""
    return _lightgbm_v2_reporting.stuur_telegram(
        tekst,
    )


# ============================================================
# NOTIFICATIES — E-MAIL
# ============================================================

def _horizon_blok_html(r):
    """Delegate to :mod:`models.lightgbm_v2_reporting` with current runtime settings."""
    return _lightgbm_v2_reporting._horizon_blok_html(
        r,
        AUC_ALARM=AUC_ALARM,
        AUC_GOED=AUC_GOED,
        _status_emoji=_status_emoji,
        fmt=fmt,
        is_nan=is_nan,
        pct=pct,
        pct_return=pct_return,
    )


def maak_email_html(results, args):
    """Delegate to :mod:`models.lightgbm_v2_reporting` with current runtime settings."""
    return _lightgbm_v2_reporting.maak_email_html(
        results,
        args,
        _horizon_blok_html=_horizon_blok_html,
    )


def stuur_email(html_body, heeft_modellen):
    """Delegate to :mod:`models.lightgbm_v2_reporting` with current runtime settings."""
    return _lightgbm_v2_reporting.stuur_email(
        html_body,
        heeft_modellen,
    )


def stuur_notificaties(results, args):
    """
    Stuurt Telegram en e-mail.
    Notificatiefouten blokkeren de training niet.
    """

    if getattr(
        args,
        "geen_notify",
        False,
    ):
        print(
            "Notificaties uitgeschakeld "
            "via --geen-notify."
        )

        return

    try:
        telegram_tekst = maak_telegram_bericht(
            results,
            args,
        )

        ok_tg = stuur_telegram(
            telegram_tekst
        )

    except Exception as e:
        print(
            f"Telegram-voorbereiding faalde: {e}",
            file=sys.stderr,
        )

        ok_tg = False

    try:
        email_html = maak_email_html(
            results,
            args,
        )

        n_ok = sum(
            1
            for r in results
            if r["status"] == "getraind"
        )

        ok_mail = stuur_email(
            email_html,
            heeft_modellen=(n_ok > 0),
        )

    except Exception as e:
        print(
            f"E-mail-voorbereiding faalde: {e}",
            file=sys.stderr,
        )

        ok_mail = False

    print(
        f"Notificaties: "
        f"Telegram={'OK' if ok_tg else 'skip/fout'}, "
        f"mail={'OK' if ok_mail else 'skip/fout'}."
    )


# ============================================================
# MAIN
# ============================================================

def parse_args():
    ap = argparse.ArgumentParser(
        description="LightGBM V2 training"
    )

    ap.add_argument(
        "--horizons",
        default=HORIZONS_DEFAULT,
        help=(
            "komma-gescheiden, "
            "bv. 10d,30d,60d"
        ),
    )

    ap.add_argument(
        "--target",
        choices=[
            "excess",
            "abs",
        ],
        default="excess",
        help=(
            "excess = boven mediaan van dezelfde datum "
            "(standaard); "
            "abs = forward return > 0 "
            "(zoals V1/xgboostV3)"
        ),
    )

    ap.add_argument(
        "--exclude-strategie",
        default="",
        help=(
            "komma-gescheiden strategieen "
            "om uit te sluiten, bv. bot_00db"
        ),
    )

    ap.add_argument(
        "--geen-embargo",
        action="store_true",
        help=(
            "zet de embargo uit "
            "(gedrag van V1)"
        ),
    )

    ap.add_argument(
        "--strict",
        action="store_true",
        help=(
            "exit met code 1 als niet ALLE "
            "opgegeven horizons getraind zijn"
        ),
    )

    ap.add_argument(
        "--geen-notify",
        action="store_true",
        help=(
            "stuur geen Telegram/e-mail notificatie"
        ),
    )

    return ap.parse_args()


def main():
    args = parse_args()

    horizons = [
        h.strip()
        for h in args.horizons.split(",")
        if h.strip()
    ]

    uitsluiten = [
        s.strip()
        for s in args.exclude_strategie.split(",")
        if s.strip()
    ]

    embargo = not args.geen_embargo

    print()
    print("=" * 70)
    print("LIGHTGBMV2 — HISTORISCHE TRAINING")
    print("=" * 70)

    print(
        f"Horizons : {', '.join(horizons)}"
    )

    print(
        f"Target   : {args.target}"
    )

    print(
        f"Embargo  : {embargo}"
    )

    print(
        f"Top      : "
        f"{TOP_N_FRACTIE * 100:.0f}%"
    )

    print(
        f"Strict   : {args.strict}"
    )

    print(
        f"Notify   : {not args.geen_notify}"
    )

    db_url = os.environ.get(
        "SUPABASE_DB_URL"
    )

    if not db_url:
        raise RuntimeError(
            "SUPABASE_DB_URL ontbreekt."
        )

    print(
        "\nVerbinding maken met Supabase..."
    )

    conn = project_connect(
        db_url
    )

    try:
        df = get_training_data(
            conn,
            uitsluiten,
        )

    finally:
        conn.close()

    rapport = preflight_report(
        df,
        horizons,
    )

    results = []

    for horizon in horizons:
        kan_trainen, reden, _, _ = rapport[
            horizon
        ]

        if not kan_trainen:
            print()

            print(
                f"OVERGESLAGEN [{horizon}]: {reden}"
            )

            results.append(
                fout_resultaat(
                    horizon,
                    args.target,
                    reden,
                )
            )

            continue

        try:
            results.append(
                train_horizon(
                    df,
                    horizon,
                    args.target,
                    embargo,
                    uitsluiten,
                )
            )

        except Exception as e:
            print()

            print(
                f"ERROR [{horizon}]: {e}"
            )

            results.append(
                fout_resultaat(
                    horizon,
                    args.target,
                    e,
                )
            )

    write_summary(
        results,
        args,
    )

    getraind = [
        r
        for r in results
        if r["status"] == "getraind"
    ]

    n_getraind = len(getraind)
    n_totaal = len(results)

    print()
    print("=" * 78)
    print("LIGHTGBMV2 RUN VOLTOOID")
    print("=" * 78)

    print(
        f"{'Hor':>4} | "
        f"{'Status':<12} | "
        f"{'AUC':>6} | "
        f"{'AUC/d':>6} | "
        f"{'IC/d':>7} | "
        f"{'Ctrl':>6} | Reden"
    )

    print("-" * 78)

    for r in results:
        if r["status"] == "getraind":
            print(
                f"{r['horizon']:>4} | "
                f"getraind     | "
                f"{fmt(r['auc']):>6} | "
                f"{fmt(r['auc_datum']):>6} | "
                f"{fmt(r['ic_datum']):>7} | "
                f"{fmt(r['control_auc']):>6} | -"
            )

        else:
            reden = str(
                r.get(
                    "reden",
                    r.get("fout", ""),
                )
            )

            if len(reden) > 40:
                reden = reden[:37] + "..."

            print(
                f"{r['horizon']:>4} | "
                f"overgeslagen | "
                f"{'-':>6} | "
                f"{'-':>6} | "
                f"{'-':>7} | "
                f"{'-':>6} | "
                f"{reden}"
            )

    print("-" * 78)

    print(
        f"Modellen : "
        f"{n_getraind}/{n_totaal} getraind"
    )

    print(
        f"Output   : {RESULTS_DIR}/"
    )

    # Notificaties sturen tenzij uitgeschakeld.
    stuur_notificaties(
        results,
        args,
    )

    if args.strict and n_getraind < n_totaal:
        raise SystemExit(
            f"STRIKT: "
            f"{n_totaal - n_getraind} "
            f"van {n_totaal} horizons "
            f"niet getraind."
        )

    if n_getraind == 0:
        raise SystemExit(
            "Geen enkele horizon kon getraind worden."
        )


if __name__ == "__main__":
    main()

