"""Xgboost score reporting.

Runtime settings and collaborators are explicit keyword dependencies.
The original entry module supplies these to retain its public API.
"""

import html
from urllib.parse import quote
import smtplib
import datetime as dt
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, List
import pandas as pd
import requests

def bepaal_top_resultaten(resultaten: List[Dict], *, TOP_N) -> pd.DataFrame:
    if not resultaten:

        return pd.DataFrame()

    df = pd.DataFrame(
        resultaten
    )

    if df.empty:

        return df

    df["score"] = pd.to_numeric(
        df["score"],
        errors="coerce",
    )

    df = df.dropna(
        subset=["score"]
    ).copy()

    if df.empty:

        return df

    df = df.sort_values(
        by=[
            "score",
            "ticker",
        ],
        ascending=[
            False,
            True,
        ],
    )

    return (
        df
        .head(TOP_N)
        .reset_index(drop=True)
    )


def bouw_telegram_bericht(
    df_top: pd.DataFrame,
    *,
    TOP_N,
    context_summary,
    normaliseer_datum,
) -> str:
    """
    Bouwt het Telegram-bericht in HTML-modus, met per ticker een
    klikbare link naar de Yahoo Finance-grafiek.
    """
    regels = [
        "📊 <b>XGBoostV3 — TOP nieuwe selecties</b>",
        "",
        "Modellen: "
        + ", ".join(
            sorted(df_top["horizon"].unique())
        ),
        f"TOP_N: {TOP_N}",
        "",
    ]

    if df_top.attrs.get("feature_context"):
        regels.append(html.escape(context_summary(df_top.attrs["feature_context"])))

    for index, rij in df_top.iterrows():

        ticker = str(rij["ticker"])
        horizon = str(rij["horizon"])
        score = float(rij["score"])

        koers = rij.get("koers")
        beurs = str(rij.get("beurs", "") or "")
        strategieen = str(rij.get("strategieen", "") or "")

        if pd.notna(koers):
            koers_txt = f"{float(koers):.2f}"
        else:
            koers_txt = "-"

        # Yahoo Finance link (URL-safe maken)
        ticker_url = quote(ticker.replace(" ", ""), safe=".-^=")
        yahoo_url = f"https://finance.yahoo.com/quote/{ticker_url}"

        regel = (
            f"{index + 1}. "
            f"<b>{html.escape(ticker)}</b> | "
            f"{horizon} | "
            f"score <b>{score:.4f}</b> | "
            f"koers {koers_txt} | "
            f'<a href="{yahoo_url}">📈 Grafiek</a>'
        )

        regels.append(regel)

        selection_day = normaliseer_datum(rij.get("datum"))
        feature_day = normaliseer_datum(rij.get("technische_datum"))
        if selection_day is not None and feature_day is not None:
            regels.append(f"   Selectiedatum: {selection_day:%Y-%m-%d}; koersdatum: {feature_day:%Y-%m-%d}")

        if beurs:
            regels.append(f"   Beurs: {html.escape(beurs)}")

        if strategieen:
            regels.append(f"   Strategie: {html.escape(strategieen)}")

        regels.append("")

    bericht = "\n".join(regels)

    if len(bericht) > 3900:
        bericht = bericht[:3900] + "\n…"

    return bericht


def meld_input_status(message, *, TELEGRAM_CHAT_ID, TELEGRAM_TOKEN):
    if not (TELEGRAM_TOKEN and TELEGRAM_CHAT_ID):
        return False
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": message}, timeout=20,
        )
        ok = response.status_code == 200 and bool(response.json().get("ok"))
        print(f"[Telegram] Statusmelding: {'verzonden' if ok else 'niet verzonden'}", flush=True)
        return ok
    except Exception:
        print("[Telegram] Statusmelding niet verzonden", flush=True)
        return False


def stuur_telegram(
    df_top: pd.DataFrame,
    *,
    TELEGRAM_CHAT_ID,
    TELEGRAM_TOKEN,
    bouw_telegram_bericht,
) -> bool:
    """
    Verstuurt het TOP-resultaten bericht via Telegram met HTML-opmaak
    (klikbare links, vetgedrukte tickers en scores).
    """

    if not (TELEGRAM_TOKEN and TELEGRAM_CHAT_ID):
        print("[Telegram] Niet geconfigureerd — overgeslagen.")
        return False

    if df_top.empty:
        print("[Telegram] Geen TOP-resultaten.")
        return False

    bericht = bouw_telegram_bericht(df_top)

    url = (
        "https://api.telegram.org/bot"
        f"{TELEGRAM_TOKEN}"
        "/sendMessage"
    )

    try:

        response = requests.post(
            url,
            data={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": bericht,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            },
            timeout=20,
        )

        response.raise_for_status()

        data = response.json()

        if not data.get("ok"):
            raise RuntimeError(
                f"Telegram antwoordde met fout: {data}"
            )

        print("✅ Telegrambericht verzonden.")
        return True

    except Exception as exc:

        print(
            f"❌ Telegram verzenden mislukt: "
            f"{type(exc).__name__}: {exc}"
        )

        return False


def stuur_email(
    df_top: pd.DataFrame,
    *,
    EMAIL_PASS,
    EMAIL_RECEIVER,
    EMAIL_USER,
    MODEL_VERSIE,
) -> bool:
    if not (
        EMAIL_USER
        and EMAIL_PASS
        and EMAIL_RECEIVER
    ):

        print(
            "[E-mail] Niet geconfigureerd "
            "— overgeslagen."
        )

        return False

    if df_top.empty:

        print(
            "[E-mail] Geen TOP-resultaten."
        )

        return False

    onderwerp = (
        f"XGBoostV3 TOP "
        f"{len(df_top)} nieuwe selecties"
    )

    regels = [

        "XGBoostV3 — TOP nieuwe selecties",

        "",

        f"Modelversie: {MODEL_VERSIE}",

        (
            "Datum: "
            f"{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        ),

        "",
    ]

    for index, rij in df_top.iterrows():

        koers = rij.get(
            "koers"
        )

        if pd.notna(koers):

            koers_txt = (
                f"{float(koers):.2f}"
            )

        else:

            koers_txt = "-"

        ticker = str(rij["ticker"])
        ticker_url = quote(ticker.replace(" ", ""), safe=".-^=")
        yahoo_url = f"https://finance.yahoo.com/quote/{ticker_url}"

        regels.extend([

            f"{index + 1}. "
            f"{ticker}",

            f"   Horizon: "
            f"{rij['horizon']}",

            f"   Score: "
            f"{float(rij['score']):.4f}",

            f"   Koers: "
            f"{koers_txt}",

            f"   Beurs: "
            f"{rij.get('beurs', '') or '-'}",

            f"   Strategie: "
            f"{rij.get('strategieen', '') or '-'}",

            f"   Grafiek: "
            f"{yahoo_url}",

            "",
        ])

    body = "\n".join(
        regels
    )

    message = MIMEMultipart()

    message["From"] = EMAIL_USER
    message["To"] = EMAIL_RECEIVER
    message["Subject"] = onderwerp

    message.attach(
        MIMEText(
            body,
            "plain",
            "utf-8",
        )
    )

    try:

        with smtplib.SMTP(
            "smtp.gmail.com",
            587,
            timeout=20,
        ) as server:

            server.ehlo()

            server.starttls()

            server.ehlo()

            server.login(
                EMAIL_USER,
                EMAIL_PASS,
            )

            server.send_message(
                message
            )

        print(
            "✅ E-mail verzonden."
        )

        return True

    except Exception as exc:

        print(
            f"❌ E-mail verzenden mislukt: "
            f"{type(exc).__name__}: {exc}"
        )

        return False


def toon_samenvatting(
    modellen: Dict[str, object],
    df_selecties: pd.DataFrame,
    resultaten: List[Dict],
    opgeslagen: int,
    df_top: pd.DataFrame,
    *,
    print_header,
) -> None:
    print_header(
        "EINDRESULTAAT"
    )

    print(
        "Beschikbare modellen : "
        + ", ".join(
            modellen.keys()
        )
    )

    print(
        f"Selecties gevonden   : "
        f"{len(df_selecties)}"
    )

    print(
        f"Nieuwe scores        : "
        f"{len(resultaten)}"
    )

    print(
        f"Scores opgeslagen    : "
        f"{opgeslagen}"
    )

    print(
        f"TOP_N                : "
        f"{len(df_top)}"
    )

    if not df_top.empty:

        print("")
        print(
            "TOP RESULTATEN:"
        )

        for index, rij in df_top.iterrows():

            print(
                f"  {index + 1:2d}. "
                f"{str(rij['ticker']):12s} "
                f"{str(rij['horizon']):4s} "
                f"score="
                f"{float(rij['score']):.4f}"
            )

    else:

        print("")
        print(
            "Geen TOP-resultaten beschikbaar."
        )
