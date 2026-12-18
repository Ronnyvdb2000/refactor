"""Xgboost v3 reporting.

Runtime settings and collaborators are explicit keyword dependencies.
The original entry module supplies these to retain its public API.
"""

import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, List, Optional
import requests

def send_telegram(tekst: str, *, TELEGRAM_CHAT_ID, TELEGRAM_TOKEN) -> None:
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print(tekst)
        return

    url = (
        f"https://api.telegram.org/bot"
        f"{TELEGRAM_TOKEN}/sendMessage"
    )

    for i in range(0, len(tekst), 4096):

        try:

            r = requests.post(
                url,
                json={
                    "chat_id": TELEGRAM_CHAT_ID,
                    "text": tekst[i:i + 4096],
                    "disable_web_page_preview": True,
                },
                timeout=10,
            )

            if r.status_code != 200:

                print(
                    f"Telegram gaf status "
                    f"{r.status_code}: "
                    f"{r.text[:200]}"
                )

        except Exception as e:

            print(
                f"Telegram fout: {e}"
            )


def send_email(
    onderwerp: str,
    tekst: str,
    *,
    EMAIL_PASS,
    EMAIL_RECEIVER,
    EMAIL_USER,
) -> None:
    if (
        not EMAIL_USER
        or not EMAIL_PASS
        or not EMAIL_RECEIVER
    ):
        return

    try:

        msg = MIMEMultipart()

        msg["From"] = EMAIL_USER
        msg["To"] = EMAIL_RECEIVER
        msg["Subject"] = onderwerp

        msg.attach(
            MIMEText(
                tekst,
                "plain",
                "utf-8",
            )
        )

        server = smtplib.SMTP(
            "smtp.gmail.com",
            587,
        )

        server.starttls()

        server.login(
            EMAIL_USER,
            EMAIL_PASS,
        )

        server.send_message(msg)

        server.quit()

        print(
            f"Email verzonden naar "
            f"{EMAIL_RECEIVER}"
        )

    except Exception as e:

        print(
            f"Email fout: {e}"
        )


def waarschuwingen(res: Dict, *, AUC_VERSCHIL_WAARSCHUWING, _is_nan) -> List[str]:
    w: List[str] = []

    if (
        not _is_nan(res["top_model"])
        and not _is_nan(res["top_baseline"])
        and res["top_model"]
        <= res["top_baseline"]
    ):

        w.append(
            "model doet het niet beter "
            "dan de simpele baseline"
        )

    if (
        not _is_nan(res["auc"])
        and res["auc"] < 0.55
    ):

        w.append(
            "AUC dicht bij 0.50: "
            "weinig voorspellende waarde"
        )

    if _is_nan(
        res["auc_relatief"]
    ):

        w.append(
            "controle-model niet berekenbaar"
        )

    elif (
        not _is_nan(res["auc"])
        and (
            res["auc"]
            - res["auc_relatief"]
        )
        > AUC_VERSCHIL_WAARSCHUWING
    ):

        w.append(
            "AUC valt sterk terug zonder "
            "prijsniveau-features; mogelijk "
            "deels ticker-herkenning"
        )

    return w


def auc_regel(res: Dict, vorig: Optional[Dict], *, _f, _is_nan) -> str:
    if _is_nan(res["auc"]):

        tekst = "AUC n.v.t."

    else:

        tekst = (
            f"AUC {_f(res['auc'])}"
        )

    if (
        vorig
        and not _is_nan(res["auc"])
    ):

        delta = (
            res["auc"]
            - vorig["auc"]
        )

        tekst += (
            f" (vorige run "
            f"{vorig['run_datum']}: "
            f"{vorig['auc']:.3f}, "
            f"{delta:+.3f})"
        )

    return tekst


def model_status(
    horizon: str,
    *,
    FEATURE_COLUMNS,
    MODEL_DIR,
    MODEL_VERSIE,
    valideer_modelbestand,
) -> str:
    bestandsnaam = (
        os.path.join(MODEL_DIR, f"{MODEL_VERSIE}_{horizon}_model.pkl")
    )

    if valideer_modelbestand(
        bestandsnaam,
        FEATURE_COLUMNS,
        horizon,
        stil=True,
    ):

        return "bestaand model technisch gecontroleerd; kwaliteit niet bevestigd"

    return "geen technisch bruikbaar modelbestand"


def bouw_bericht(
    resultaten: List[Dict],
    vorige: Dict[str, Dict],
    datum: str,
    *,
    BASELINE_KOLOM,
    _f,
    _pr,
    auc_regel,
    model_status,
    waarschuwingen,
) -> str:
    regels = [
        f"🤖 XGBoostV3 — wekelijkse "
        f"hertraining ({datum})",
        "",
    ]

    for res in resultaten:

        h = res["horizon"]

        if res["status"] != "getraind":

            status_model = model_status(
                h
            )

            regels.append(
                f"[{h}] ⏳ "
                f"{res['opmerking']}"
            )

            regels.append(
                f"  Modelstatus: "
                f"{status_model}"
            )

            regels.append("")

            continue

        regels.append(
            f"[{h}] ✅ train "
            f"{res['n_train']} | test "
            f"{res['n_test']} "
            f"(vanaf {res['split_datum']})"
        )

        regels.append(
            f"  {auc_regel(res, vorige.get(h))} | "
            f"accuratesse "
            f"{res['accuratesse'] * 100:.1f}%"
        )

        regels.append(
            f"  Top {res['top_n']} model: "
            f"{_pr(res['top_model'])} | "
            f"baseline ({BASELINE_KOLOM}): "
            f"{_pr(res['top_baseline'])} | "
            f"alle: {_pr(res['test_gem'])}"
        )

        regels.append(
            f"  Controle: AUC "
            f"{_f(res['auc_relatief'])} | "
            f"top {res['top_n']}: "
            f"{_pr(res['top_relatief'])}"
        )

        for w in waarschuwingen(res):

            regels.append(
                f"  ⚠️ {w}"
            )

        regels.append("")

    regels.append(
        "Trend: tabel xgboost_runs "
        "in de projectdatabase."
    )

    return "\n".join(regels)
