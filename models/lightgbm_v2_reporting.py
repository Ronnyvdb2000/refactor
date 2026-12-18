"""Lightgbm v2 reporting.

Runtime settings and collaborators are explicit keyword dependencies.
The original entry module supplies these to retain its public API.
"""

import datetime as dt
import html
import os
import smtplib
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import numpy as np
import requests

def write_summary(results, args, *, MODEL_VERSIE, RESULTS_DIR, safe_float):
    filename = os.path.join(
        RESULTS_DIR,
        f"{MODEL_VERSIE}_summary.txt",
    )

    with open(
        filename,
        "w",
        encoding="utf-8",
    ) as f:
        f.write(
            "LIGHTGBMV2 TRAINING SUMMARY\n"
        )

        f.write(
            "=" * 70 + "\n\n"
        )

        f.write(
            f"Run: {dt.datetime.now().isoformat()}\n"
        )

        f.write(
            f"Target: {args.target}\n"
        )

        f.write(
            f"Embargo: {not args.geen_embargo}\n"
        )

        f.write(
            f"Uitgesloten strategieen: "
            f"{args.exclude_strategie or '-'}\n\n"
        )

        for result in results:
            f.write(
                f"HORIZON: {result['horizon']}\n"
            )

            for sleutel, waarde in result.items():
                if sleutel == "horizon":
                    continue

                if isinstance(
                    waarde,
                    (float, np.floating),
                ):
                    waarde = safe_float(waarde)

                f.write(
                    f"  {sleutel}: {waarde}\n"
                )

            f.write("\n")

    return filename


def _esc(s):
    return html.escape(str(s))


def _status_emoji(result, *, AUC_ALARM, AUC_GOED, is_nan):
    if result["status"] != "getraind":
        return "⏭️", "overgeslagen"

    auc = result.get("auc")

    if is_nan(auc):
        return (
            "⚠️",
            "getraind (AUC onbekend)",
        )

    auc = float(auc)

    if auc >= AUC_GOED:
        return "🟢", "getraind"

    if auc >= AUC_ALARM:
        return "🟡", "getraind (zwak)"

    return (
        "🔴",
        "getraind (AUC < 0.50)",
    )


def maak_telegram_bericht(
    results,
    args,
    *,
    _esc,
    _status_emoji,
    fmt,
    is_nan,
    pct_return,
):
    vandaag = dt.datetime.now().strftime(
        "%Y-%m-%d"
    )

    n_ok = sum(
        1
        for r in results
        if r["status"] == "getraind"
    )

    n_tot = len(results)

    run_url = os.environ.get(
        "RUN_URL",
        "",
    )

    artifact_url = os.environ.get(
        "ARTIFACT_URL",
        "",
    )

    lijnen = [
        "🤖🤖🤖 <b>LIGHTGBM V2 — TRAININGSRAPPORT</b> 🤖🤖🤖",
        f"<i>{vandaag}</i>",
        "",
        (
            f"✅ <b>{n_ok}/{n_tot}</b> "
            f"horizons getraind  "
            f"<i>(target={_esc(args.target)})</i>"
        ),
    ]

    for r in results:
        naam = _esc(r["horizon"])

        emoji, kort = _status_emoji(r)

        lijnen.append("")

        lijnen.append(
            f"{emoji} <b>{naam}</b> "
            f"— {_esc(kort)}"
        )

        if r["status"] == "getraind":
            auc = fmt(
                r.get("auc")
            )

            auc_d = fmt(
                r.get("auc_datum")
            )

            ic_d = fmt(
                r.get("ic_datum")
            )

            ctrl = fmt(
                r.get("control_auc")
            )

            lijnen.append(
                f"  📊 AUC: <b>{_esc(auc)}</b>  "
                f"(per datum: {_esc(auc_d)})"
            )

            lijnen.append(
                f"  📈 IC/datum: "
                f"<b>{_esc(ic_d)}</b>"
            )

            lijnen.append(
                f"  🎯 Controle AUC: "
                f"{_esc(ctrl)}"
            )

            # ================================================
            # VERBETERING 4: RENDEMENTEN TELEGRAM
            # ================================================

            top_gem = pct_return(
                r.get("top_model_gem")
            )

            base_gem = pct_return(
                r.get("top_baseline_gem")
            )

            test_gem = pct_return(
                r.get("test_gem")
            )

            lijnen.append(
                f"  🥇 Top-20%: "
                f"<b>{_esc(top_gem)}</b>  "
                f"(baseline: {_esc(base_gem)}, "
                f"testset: {_esc(test_gem)})"
            )

            if r.get("auc_waarschuwing"):
                lijnen.append(
                    "  ⚠️ <i>AUC-verschil t.o.v. "
                    "controlemodel groot — "
                    "model leunt mogelijk op "
                    "prijsniveau i.p.v. signaal</i>"
                )

            test_gem_f = r.get("test_gem")

            if (
                not is_nan(test_gem_f)
                and float(test_gem_f) < 0
            ):
                lijnen.append(
                    "  🔻 <i>Testset gem. "
                    "rendement negatief</i>"
                )

        else:
            reden = _esc(
                r.get("reden", "")
            )

            if len(reden) > 100:
                reden = reden[:97] + "..."

            lijnen.append(
                f"  <i>{reden}</i>"
            )

    if run_url:
        lijnen.append("")

        lijnen.append(
            f'🔗 <a href="{_esc(run_url)}">'
            f'Bekijk volledige run</a>'
        )

    if artifact_url:
        lijnen.append(
            f'📦 <a href="{_esc(artifact_url)}">'
            f'Download artifact</a>'
        )

    return "\n".join(lijnen)


def stuur_telegram(tekst):
    token = os.environ.get(
        "TELEGRAM_TOKEN"
    )

    chat_id = os.environ.get(
        "TELEGRAM_CHAT_ID"
    )

    if not token or not chat_id:
        print(
            "Telegram-secrets ontbreken, overslaan.",
            file=sys.stderr,
        )

        return False

    url = (
        f"https://api.telegram.org/"
        f"bot{token}/sendMessage"
    )

    payload = {
        "chat_id": chat_id,
        "text": tekst,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }

    try:
        resp = requests.post(
            url,
            json=payload,
            timeout=30,
        )

        if not resp.ok:
            print(
                f"Telegram-fout: "
                f"{resp.status_code} "
                f"{resp.text}",
                file=sys.stderr,
            )

            return False

        print("Telegram verzonden.")

        return True

    except Exception as e:
        print(
            f"Telegram-exception: {e}",
            file=sys.stderr,
        )

        return False


def _horizon_blok_html(
    r,
    *,
    AUC_ALARM,
    AUC_GOED,
    _status_emoji,
    fmt,
    is_nan,
    pct,
    pct_return,
):
    naam = r["horizon"]

    emoji, kort = _status_emoji(r)

    if r["status"] != "getraind":
        reden = r.get(
            "reden",
            "onbekende reden",
        )

        return f"""
        <div style="background:#f5f5f5; border-left:6px solid #999;
                    border-radius:6px; padding:14px; margin-bottom:12px;">
          <h3 style="margin:0 0 6px 0;">{emoji} {naam} — {kort}</h3>
          <p style="margin:0; color:#555;">{reden}</p>
        </div>
        """

    auc = r.get("auc")

    if is_nan(auc):
        kleur = "#999"

    elif float(auc) >= AUC_GOED:
        kleur = "#2e7d32"

    elif float(auc) >= AUC_ALARM:
        kleur = "#f9a825"

    else:
        kleur = "#c62828"

    # ========================================================
    # VERBETERING 5: RENDEMENTEN IN HTML-E-MAIL
    # ========================================================

    rijen = [
        (
            "AUC (target)",
            fmt(r.get("auc")),
        ),
        (
            "AUC per datum",
            fmt(r.get("auc_datum")),
        ),
        (
            "IC per datum",
            fmt(r.get("ic_datum")),
        ),
        (
            "Controle AUC",
            fmt(r.get("control_auc")),
        ),
        (
            "AUC-verschil",
            fmt(r.get("auc_delta")),
        ),
        (
            "Accuracy",
            pct(r.get("accuracy"), 1),
        ),
        (
            "Train / Test",
            f"{r.get('n_train')} / {r.get('n_test')}",
        ),
        (
            "Tickers",
            r.get("n_tickers"),
        ),
        (
            "Split-datum",
            r.get("split_date"),
        ),
        (
            "Top-20% gem.",
            pct_return(r.get("top_model_gem")),
        ),
        (
            "Top-20% mediaan",
            pct_return(r.get("top_model_med")),
        ),
        (
            "Baseline gem.",
            pct_return(r.get("top_baseline_gem")),
        ),
        (
            "Testset gem.",
            pct_return(r.get("test_gem")),
        ),
    ]

    rijen_html = "".join(
        f"<tr>"
        f"<td style='padding:4px 10px; color:#555;'>"
        f"{k}</td>"
        f"<td style='padding:4px 10px;'>"
        f"<b>{v}</b></td>"
        f"</tr>"
        for k, v in rijen
    )

    waarschuwing_html = ""

    if (
        not is_nan(auc)
        and float(auc) < AUC_ALARM
    ):
        waarschuwing_html = (
            "<p style='color:#c62828; margin:8px 0 0 0;'>"
            "⚠️ AUC onder 0.50 — model presteert "
            "slechter dan willekeurig. "
            "Controleer features, target-definitie "
            "en embargo."
            "</p>"
        )

    if r.get("auc_waarschuwing"):
        waarschuwing_html += (
            "<p style='color:#e65100; margin:8px 0 0 0;'>"
            "⚠️ Groot AUC-verschil met controlemodel "
            "— mogelijk overfit op absolute prijsniveaus."
            "</p>"
        )

    return f"""
    <div style="background:#fff; border-left:6px solid {kleur};
                border-radius:6px; padding:16px; margin-bottom:16px;
                box-shadow:0 1px 3px rgba(0,0,0,0.08);">
      <h3 style="margin:0 0 10px 0;">{emoji} {naam} — {kort}</h3>
      <table style="border-collapse:collapse; font-family:Arial,sans-serif;
                    font-size:14px;">{rijen_html}</table>
      {waarschuwing_html}
    </div>
    """


def maak_email_html(results, args, *, _horizon_blok_html):
    vandaag = dt.datetime.now().strftime(
        "%Y-%m-%d"
    )

    n_ok = sum(
        1
        for r in results
        if r["status"] == "getraind"
    )

    n_tot = len(results)

    run_url = os.environ.get(
        "RUN_URL",
        "",
    )

    artifact_url = os.environ.get(
        "ARTIFACT_URL",
        "",
    )

    blokken = "".join(
        _horizon_blok_html(r)
        for r in results
    )

    run_html = (
        f'<p><a href="{run_url}">'
        f'🔗 Bekijk run op GitHub</a></p>'
        if run_url
        else ""
    )

    artifact_html = (
        f'<p><a href="{artifact_url}">'
        f'📦 Download artifact</a></p>'
        if artifact_url
        else ""
    )

    return f"""
    <html>
      <body style="font-family:Arial,sans-serif; background:#fafafa; padding:20px;">
        <div style="max-width:680px; margin:0 auto;">
          <div style="background:#e3f2fd; border:3px solid #1976d2;
                      border-radius:10px; padding:20px; margin-bottom:20px;">
            <h1 style="color:#0d47a1; margin-top:0;">🤖 LIGHTGBM V2</h1>
            <p style="color:#555; margin:0;">{vandaag} — target={args.target}</p>
            <p style="font-size:18px; margin:10px 0 0 0;">
              ✅ <b>{n_ok}/{n_tot}</b> horizons getraind
            </p>
          </div>
          {blokken}
          {run_html}
          {artifact_html}
        </div>
      </body>
    </html>
    """


def stuur_email(html_body, heeft_modellen):
    user = os.environ.get(
        "EMAIL_USER"
    )

    password = os.environ.get(
        "EMAIL_PASS"
    )

    receiver = os.environ.get(
        "EMAIL_RECEIVER"
    )

    if not user or not password or not receiver:
        print(
            "Email-secrets ontbreken, overslaan.",
            file=sys.stderr,
        )

        return False

    onderwerp = (
        "🤖 LightGBM V2 — trainingsrapport"
        if heeft_modellen
        else "⚠️ LightGBM V2 — geen resultaten"
    )

    msg = MIMEMultipart(
        "alternative"
    )

    msg["Subject"] = onderwerp
    msg["From"] = user
    msg["To"] = receiver

    msg.attach(
        MIMEText(
            html_body,
            "html",
        )
    )

    try:
        with smtplib.SMTP(
            "smtp.gmail.com",
            587,
        ) as server:
            server.starttls()

            server.login(
                user,
                password,
            )

            server.sendmail(
                user,
                receiver,
                msg.as_string(),
            )

        print(
            f"E-mail verzonden naar {receiver}."
        )

        return True

    except Exception as e:
        print(
            f"Email-exception: {e}",
            file=sys.stderr,
        )

        return False
