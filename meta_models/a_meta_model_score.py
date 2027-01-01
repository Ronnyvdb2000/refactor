#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
a_meta_model_score.py — BEREKENT META-MODEL SCORES v2.0

Refactor: gebruikt nu common/ voor alle gedeelde bouwstenen.
Leest het laatste model, scoort de laatste selectiedatum en schrijft
naar meta_model_scores. Stuurt een Telegram-bericht met de top 10.
"""
from common.project_db import connect as project_connect

from common.sel_par_inputs import sel_par_query

import os
import sys
import argparse

import psycopg2
import psycopg2.extras
import pandas as pd
import numpy as np

from common import (
    today_str, safe_float, esc, yahoo_link,
    send_telegram, send_email
)

from common.features import MODEL_HORIZON, MODEL_FEATURES
from common.model_inputs import canonical_selecties_sql, InputUnavailable, scoring_inputs, technical_day_sql
from common.feature_pipeline import load_feature_context, context_summary

SUPABASE_DB_URL = os.environ.get("SUPABASE_DB_URL")

GENERIEKE_TECHNICALS = [
    "atr14", "atr14_pct", "rsi14", "ibs", "ma50", "ma200",
    "pct_from_ma50", "pct_from_ma200", "vol_ratio_20d", "high52w", "pct_from_high52w",
]

MIN_COMPLETE_RIJEN = 10
MIN_FEATURE_COVERAGE = float(os.getenv("MODEL_MIN_FEATURE_COVERAGE", "0.8"))
MAX_INPUT_AGE_DAYS = int(os.getenv("MODEL_MAX_INPUT_AGE_DAYS", "7"))

# ============================================================
# TELEGRAM
# ============================================================

def _format_koers(koers) -> str:
    try:
        if koers is None or pd.isna(koers):
            return "-"
        return f"{float(koers):.2f}"
    except Exception:
        return "-"

def bouw_telegram_bericht(df: pd.DataFrame, datum: str, versie: str) -> str:
    scores = df["score"].values
    mediaan = float(np.median(scores))
    laagste = float(scores.min())
    hoogste = float(scores.max())
    std = float(scores.std(ddof=1)) if len(scores) > 1 else 0.0

    if "koers" not in df.columns:
        df["koers"] = np.nan

    top10 = df.nlargest(10, "score")[["ticker", "strategie", "score", "koers"]]

    regels = [
        "📊 <b>Meta-model scores</b>",
        "",
        f"Datum: <b>{esc(datum)}</b>",
        f"Model: <code>{esc(versie)}</code>",
        f"Totaal: <b>{len(df)}</b> scores",
        "",
        "<b>Top 10:</b>",
    ]

    for i, (_, r) in enumerate(top10.iterrows(), start=1):
        ticker = str(r["ticker"])
        ticker_url = ticker.replace(" ", "")
        yahoo_url = f"https://finance.yahoo.com/quote/{ticker_url}"
        koers_str = _format_koers(r.get("koers"))
        score_val = float(r["score"])

        regels.append(
            f"{i:>2}. <b>{esc(ticker)}</b> — "
            f"{esc(r['strategie'])} — "
            f"score <b>{score_val:+.3f}</b> — "
            f"koers {koers_str} — "
            f'<a href="{yahoo_url}">📈 Grafiek</a>'
        )

    regels += [
        "",
        "<b>Verdeling:</b>",
        f"  hoogste   {hoogste:+.3f}",
        f"  mediaan   {mediaan:+.3f}",
        f"  laagste   {laagste:+.3f}",
        f"  std       {std:.3f}",
        f"  spreiding {hoogste - laagste:.3f}",
    ]
    return "\n".join(regels)

# ============================================================
# DATABASE
# ============================================================

def haal_laatste_model(conn):
    query = """
        SELECT versie, horizon_dagen, features, coefs, scaler_mean, scaler_std, ridge_alpha
        FROM meta_model_models
        WHERE horizon_dagen = %s
        ORDER BY getraind_op DESC, versie DESC
        LIMIT 1;
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sel_par_query(query), (MODEL_HORIZON,))
        row = cur.fetchone()
    return row

def haal_selecties(conn, features, datum=None):
    context = load_feature_context()
    if context:
        print("[pipeline] " + context_summary(context), flush=True)
        if datum is not None and pd.Timestamp(datum).date().isoformat() > context["selection_cutoff"]:
            raise InputUnavailable("Expliciete datum ligt na de feature-peildatum")
    s = [f for f in features if f not in GENERIEKE_TECHNICALS]
    g = [f for f in features if f in GENERIEKE_TECHNICALS]

    select_delen = ["s.ticker", "s.datum", "s.strategie", "s.koers"]
    for k in s:
        select_delen.append(f"s.{k}")
    for k in g:
        select_delen.append(f"g.{k}")
    select_lijst = ",\n            ".join(select_delen)

    if g:
        select_delen.append("g.datum AS technische_datum")
        select_lijst = ",\n            ".join(select_delen)
        lateral = f"""
        LEFT JOIN generieke_technicals g
          ON g.ticker = s.ticker AND g.datum::date = {technical_day_sql()}
        """
    else:
        select_lijst += ", s.datum AS technische_datum"
        lateral = ""

    if datum is None:
        with conn.cursor() as cur:
            if context:
                cur.execute(sel_par_query("SELECT MAX(datum::date)::text FROM selecties WHERE datum::date <= %s::date;"),
                            (context["selection_cutoff"],))
            else:
                cur.execute(sel_par_query("SELECT MAX(datum) FROM selecties;"))
            datum = cur.fetchone()[0]
    if context and datum is None:
        raise InputUnavailable("Geen selecties binnen de bevestigde feature-peildatum")
    print(f"Scoren voor datum: {datum}")

    query = canonical_selecties_sql() + f"""
        SELECT
            {select_lijst}
        FROM s
        {lateral}
        WHERE s.datum = %s;
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sel_par_query(query), (datum,))
        frame = pd.DataFrame(cur.fetchall())
        frame.attrs["feature_context"] = context
        return frame, datum

# ============================================================
# MAIN
# ============================================================

# Verified by the 2026-12-04 production input audit: these source strategies
# do not populate the trained model's raw bot-score feature. No score is imputed.
SCORELESS_STRATEGIES = frozenset(('bot_00mr_orb', 'bot_00supervar', 'bot_combi_volatiel'))


def model_parameters(model_row):
    features = list(model_row["features"])
    if features != list(MODEL_FEATURES):
        raise InputUnavailable("Opgeslagen model heeft niet de huidige featurevolgorde")
    coefs = np.array(model_row["coefs"], dtype=float)
    mean = np.array(model_row["scaler_mean"], dtype=float)
    std = np.array(model_row["scaler_std"], dtype=float)
    if (any(array.shape != (len(features),) for array in (coefs, mean, std))
            or not all(np.isfinite(array).all() for array in (coefs, mean, std))
            or (std <= 0).any()):
        raise InputUnavailable("Modelcoëfficiënten/scaler zijn ongeldig")
    return features,coefs,mean,std


def predict_scores(frame, model_row):
    features,coefs,mean,std = model_parameters(model_row)
    scores = ((frame[features].values - mean) / std) @ coefs
    if not np.isfinite(scores).all():
        raise InputUnavailable("Model gaf niet-eindige scores; niets opgeslagen")
    return scores


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--datum", type=str, default=None)
    parser.add_argument('--check-only', action='store_true', help='Alleen model/invoer controleren; geen opslag of berichten')
    args = parser.parse_args()

    if not SUPABASE_DB_URL:
        print("FOUT: SUPABASE_DB_URL ontbreekt.", file=sys.stderr)
        sys.exit(1)

    conn = project_connect(SUPABASE_DB_URL)
    try:
        model_row = haal_laatste_model(conn)
        if model_row is None:
            print("Geen model gevonden. Draai eerst python -m meta_models.a_meta_model_train.")
            if not args.check_only:
                send_telegram("⚠️ <b>Meta-model score</b>\n\nGeen model gevonden.")
            sys.exit(1)

        versie = model_row["versie"]
        features,coefs,mean,std = model_parameters(model_row)

        print(f"Model: {versie}")
        print(f"Horizon: {model_row['horizon_dagen']}d, features: {len(features)}")

        df, datum = haal_selecties(conn, features, args.datum)
        feature_context = df.attrs.get("feature_context")
        print(f"{len(df)} selecties opgehaald.")

        if df.empty:
            if args.check_only:
                raise InputUnavailable("Geen selecties voor deze datum")
            print("Geen selecties voor die datum.")
            send_telegram(f"📊 <b>Meta-model scores</b>\n\nDatum: <b>{datum}</b>\n<i>Geen selecties voor deze datum.</i>")
            return

        n_totaal = len(df)
        df, coverage = scoring_inputs(
            df, features, date_column="datum", min_rows=MIN_COMPLETE_RIJEN,
            min_coverage=MIN_FEATURE_COVERAGE, max_age=MAX_INPUT_AGE_DAYS,
            historical=args.datum is not None, rank_features=True,
            scoreless_strategies=SCORELESS_STRATEGIES, feature_context=feature_context,
        )
        print(f"[invoer] {coverage}")
        n_gescoord = len(df)
        # Scores berekenen
        scores = predict_scores(df, model_row)
        if args.check_only:
            print("Meta-invoercontrole geslaagd; geen scores opgeslagen of berichten verstuurd.", flush=True)
            return 0
        df["score"] = scores

        insert = """
            INSERT INTO meta_model_scores
                (datum, ticker, strategie, score, model_versie, horizon_dagen)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (datum, ticker, strategie, model_versie, horizon_dagen)
            DO UPDATE SET score = EXCLUDED.score, created_at = now();
        """
        rijen = [
            (datum, r["ticker"], r["strategie"], float(r["score"]), versie, MODEL_HORIZON)
            for _, r in df.iterrows()
        ]
        with conn.cursor() as cur:
            cur.executemany(insert, rijen)
        conn.commit()
        print(f"{len(rijen)} scores opgeslagen in meta_model_scores.")

        top = df.nlargest(10, "score")[["ticker", "strategie", "score", "koers"]]
        print("\nTop 10 scores:")
        print(top.to_string(index=False))

        try:
            from analyses.model_selections import save_meta_selection
            save_meta_selection(top, version=versie, horizon=MODEL_HORIZON,
                                selection_date=datum, historical=args.datum is not None)
        except Exception as export_error:
            print(f"[WARN] Modelselectie-overzicht niet bijgewerkt: {type(export_error).__name__}")

        bericht = bouw_telegram_bericht(df, datum, versie)
        summary = coverage[-1]
        bericht = (f"Invoerdekking: {summary['usable']}/{summary.get('eligible', summary['total'])} complete modelgeschikte snapshots "
                   f"voor selectiedatum {summary['datum']}, koersdatum {summary['technische_datum']}; "
                   f"{summary.get('excluded_no_source_score', 0)} selecties uit bronnen zonder botscore niet beoordeeld; "
                   f"overige onvolledige rijen overgeslagen.\n\n") + bericht

        if feature_context:
            bericht = esc(context_summary(feature_context)) + "\n\n" + bericht
        if args.datum:
            bericht = "Historische scoring met het geselecteerde model; geen walk-forward backtest.\n\n" + bericht
        ok = send_telegram(bericht, parse_mode="HTML")
        if os.getenv("TELEGRAM_TOKEN") and os.getenv("TELEGRAM_CHAT_ID") and not ok:
            raise RuntimeError("Telegram-rapport niet verzonden")

    except Exception as e:
        import traceback
        err = traceback.format_exc()
        print(err)
        if not args.check_only:
            send_telegram(f"⚠️ <b>Meta-model score FOUT</b>\n\n<code>{esc(str(e)[:400])}</code>", parse_mode="HTML")
        sys.exit(1)
    finally:
        conn.close()

if __name__ == "__main__":
    sys.exit(main())
   
