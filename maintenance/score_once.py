"""Guard automatic sel_par consumers using the existing daily JSON report.

No DDL. A session advisory lock spans the child process. Uncertain attempts are
NOT automatically repeated: external notifications cannot be transactionally
committed with PostgreSQL. Manual runs use the same readiness and once-per-source checks.
"""
from common.project_db import connect as project_connect
import argparse
from datetime import datetime, timezone
import os
import json
from pathlib import Path
import subprocess
import sys

from common.feature_pipeline import load_feature_context
from common.run_manifest import assert_ready, manifest_hash
from common.project_process import run as run_model

MODELS = {'a_par': 'meta_models.a_par_model',
          'a_meta': 'meta_models.a_meta_model_score',
          'xgboost': 'models.score_xgboost'}


def feature_input(context):
    """Identity of the exact validated release, not a claim about value equality."""
    return dict(schema_version=1, manifest_hash=manifest_hash(context),
                selection_cutoff=context['selection_cutoff'],
                source_run_id=str(context['source_run_id']),
                source_run_attempt=str(context['source_run_attempt']),
                source_sha=context['source_sha'])


def write_lineage_report(model, report):
    path=Path(f'results/project_r2_daily_scoring_{model}.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json…2906 tokens truncated…                  (context["selection_cutoff"],))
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
   
