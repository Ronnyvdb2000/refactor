#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analyse_parameter_correlatie.py — WELKE PARAMETER ZEGT IETS? v3.0

Refactor: gebruikt nu common/ voor alle gedeelde bouwstenen.
Belangrijkste wijziging t.o.v. v2.3: Newey-West HAC-correctie op de
t-toets van de IC-reeks. Dit is een benadering voor autocorrelatie door
overlappende forward returns, geen garantie bij korte of onregelmatige reeksen.
Een mislukte HAC-berekening geeft geen vervangende gewone standaardfout.
"""
from common.project_db import connect as project_connect
from common.horizons import SUPPORTED_HORIZONS

from common.sel_par_inputs import sel_par_query

import os
import sys
import argparse
from typing import List, Optional, Tuple

import psycopg2
import psycopg2.extras
import pandas as pd
import numpy as np
import statsmodels.api as sm
from scipy import stats
import requests

from common import (
    today_str, safe_float, esc,
    send_telegram, send_email
)

from common.features import ANALYSE_WHITELIST

SUPABASE_DB_URL = os.environ.get("SUPABASE_DB_URL")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
FDR_ALPHA = float(os.environ.get("FDR_ALPHA", "0.05"))

HORIZONS = list(SUPPORTED_HORIZONS)
PRIMAIRE_HORIZON = 10
DEFAULT_MIN_DAGEN = 10
DEFAULT_MIN_PER_DATUM = 15
DEFAULT_MIN_STRATEGIEEN = 1

UITGESLOTEN_KOLOMMEN = {
    "id", "ticker", "datum", "strategie", "beurs", "koers",
    "parameters", "grafiek", "rsi_label", "macd_label",
}
NUMERIEKE_TYPES = {"double precision", "integer", "numeric", "real", "bigint", "smallint"}
BOOLEAN_TYPES = {"boolean"}

GENERIEKE_TECHNICALS_KOLOMMEN = [
    "atr14", "atr14_pct", "rsi14", "ibs", "ma50", "ma200",
    "pct_from_ma50", "pct_from_ma200", "vol_ratio_20d", "high52w", "pct_from_high52w",
]

def bh_correctie(p_waarden: List[float], alpha: float) -> List[bool]:
    m = len(p_waarden)
    if m == 0:
        return []
    volgorde = sorted(range(m), key=lambda i: p_waarden[i])
    laatste_significante_rank = -1
    for rang, idx in enumerate(volgorde, start=1):
        if p_waarden[idx] <= (rang / m) * alpha:
            laatste_significante_rank = rang
    mask = [False] * m
    if laatste_significante_rank >= 0:
        for rang, idx in enumerate(volgorde, start=1):
            if rang <= laatste_significante_rank:
                mask[idx] = True
    return mask

def haal_feature_kolommen(conn) -> Tuple[List[str], List[str]]:
    from common.sel_par_inputs import SCHEMAS
    rows = SCHEMAS['selecties']

    numeriek, boolean = [], []
    for naam, dtype in rows:
        if naam in UITGESLOTEN_KOLOMMEN:
            continue
        if dtype in NUMERIEKE_TYPES:
            numeriek.append(naam)
        elif dtype in BOOLEAN_TYPES:
            boolean.append(naam)
    return sorted(numeriek), sorted(boolean)

def haal_gelabelde_data(conn, kolommen: List[str]) -> pd.DataFrame:
    s_kolommen = [k for k in kolommen if k not in GENERIEKE_TECHNICALS_KOLOMMEN]
    g_kolommen = [k for k in kolommen if k in GENERIEKE_TECHNICALS_KOLOMMEN]

    s_lijst = ", ".join(f"s.{k}" for k in s_kolommen)
    g_lijst = ("," + ", ".join(f"g.{k}" for k in g_kolommen)) if g_kolommen else ""

    query = f"""
        SELECT s.datum, s.strategie, {s_lijst}{g_lijst},
               f.fwd_ret_5d, f.fwd_ret_10d, f.fwd_ret_20d, f.fwd_ret_30d, f.fwd_ret_60d
        FROM selecties s
        JOIN forward_returns f
          ON s.ticker = f.ticker AND s.datum = f.datum AND s.strategie = f.strategie
        LEFT JOIN generieke_technicals g
          ON s.ticker = g.ticker AND s.datum = g.datum;
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sel_par_query(query))
        rows = cur.fetchall()
    return pd.DataFrame(rows)

class HACUnavailable(RuntimeError):
    """Robust inference failed; ordinary OLS is not a substitute."""


def _t_toets_newey_west(waarden: np.ndarray, min_dagen: int, horizon: int) -> Optional[Tuple[float, float, float]]:
    """
    Voert een t-toets uit op de reeks IC's, maar gebruikt de Newey-West
    HAC-covariantiematrix om te corrigeren voor autocorrelatie (overlappende
    forward returns). De lag-lengte is gebaseerd op de horizon: bij een
    10-daagse horizon overlappen 10 opeenvolgende dagen elkaar, dus maxlags=10.
    """
    n = len(waarden)
    if n < min_dagen:
        return None
    
    # Newey-West maxlags: minimaal de horizon, of een vuistregel (n^(1/4))
    maxlags = max(horizon, int(np.floor(n ** (1/4))))
    
    # We regresseren de IC-reeks op een constante (intercept-only model).
    # De coëfficiënt van de constante is dan het gemiddelde van de IC's.
    X = np.ones(n)
    y = waarden
    
    if not np.isfinite(y).all():
        raise HACUnavailable('Niet-eindige waarden in de HAC-invoer')
    try:
        model = sm.OLS(y, X).fit()
        # HAC-covariantie met Bartlett-kernel (Newey-West)
        hac_cov = sm.stats.sandwich_covariance.cov_hac(model, nlags=maxlags)
        variance = float(np.diag(hac_cov)[0])
        mean_ic = float(model.params[0])
    except Exception as error:
        raise HACUnavailable('HAC-berekening mislukt ('+type(error).__name__+')') from error
        
    if not np.isfinite(variance) or variance <= 0 or not np.isfinite(mean_ic):
        raise HACUnavailable('HAC-variantie of gemiddelde is ongeldig')
    se = np.sqrt(variance)
        
    t_stat = mean_ic / se
    p_val = 2 * stats.t.sf(abs(t_stat), df=n - 1)
    if not np.isfinite(t_stat) or not np.isfinite(p_val):
        raise HACUnavailable('HAC-toets gaf geen eindige toetsuitkomst')
    
    return float(mean_ic), float(t_stat), float(p_val)


def _series_result(values, n_obs, min_dagen, horizon):
    try:
        toets = _t_toets_newey_west(np.array(values), min_dagen, horizon)
    except HACUnavailable as error:
        print('WAARSCHUWING: '+str(error)+'; geen significantieclaim', flush=True)
        return dict(coefficient=float(np.mean(values)), t_stat=float('nan'),
                    p_waarde=float('nan'), n_dagen=len(values), n_obs=n_obs,
                    toets_status='niet_beschikbaar', toets_fout=str(error))
    if toets is None:
        return None
    gem, t, p = toets
    return dict(coefficient=gem, t_stat=t, p_waarde=p, n_dagen=len(values),
                n_obs=n_obs, toets_status='HAC', toets_fout='')

def cross_sectionele_ic(df: pd.DataFrame, kolom: str, ret_kolom: str, horizon: int,
                        min_per_datum: int, min_dagen: int) -> Optional[dict]:
    ics = []
    n_obs = 0
    for _, g in df.groupby("datum"):
        sub = g[[kolom, ret_kolom]].dropna()
        if len(sub) < min_per_datum or sub[kolom].nunique() < 2:
            continue
        rho, _ = stats.spearmanr(sub[kolom], sub[ret_kolom])
        if not np.isnan(rho):
            ics.append(rho)
            n_obs += len(sub)
            
    if len(ics) < min_dagen:
        return None
        
    return _series_result(ics, n_obs, min_dagen, horizon)

def cross_sectioneel_boolean_verschil(df: pd.DataFrame, kolom: str, ret_kolom: str, horizon: int,
                                      min_per_datum: int, min_dagen: int) -> Optional[dict]:
    diffs = []
    n_obs = 0
    for _, g in df.groupby("datum"):
        sub = g[[kolom, ret_kolom]].dropna()
        sub = sub[sub[kolom].notna()]
        waar = sub[sub[kolom].astype(bool)][ret_kolom]
        onwaar = sub[~sub[kolom].astype(bool)][ret_kolom]
        if len(waar) < 3 or len(onwaar) < 3:
            continue
        diffs.append(waar.median() - onwaar.median())
        n_obs += len(sub)
        
    if len(diffs) < min_dagen:
        return None
        
    return _series_result(diffs, n_obs, min_dagen, horizon)

def bereken_correlaties(df: pd.DataFrame, numeriek: List[str], boolean: List[str],
                        min_n: int, min_per_datum: int, min_dagen: int,
                        min_strategieen: int) -> pd.DataFrame:
    resultaten = []
    overgeslagen = []
    genegeerd_weinig_strat = []

    for horizon in HORIZONS:
        ret_kolom = f"fwd_ret_{horizon}d"
        if ret_kolom not in df.columns:
            overgeslagen.append(horizon)
            continue
        df_h = df[df[ret_kolom].notna()].copy()
        if df_h.empty:
            overgeslagen.append(horizon)
            continue

        n_datums = df_h["datum"].nunique()
        print(f"  horizon {horizon}d: {len(df_h)} rijen, {n_datums} unieke datums")

        per_horizon = []

        for kolom in numeriek + boolean:
            if kolom not in df_h.columns:
                continue
            niet_leeg = df_h[df_h[kolom].notna()]
            if niet_leeg.shape[0] < min_n:
                continue

            n_strat = int(niet_leeg["strategie"].nunique())
            if n_strat < min_strategieen:
                genegeerd_weinig_strat.append((horizon, kolom, n_strat))
                continue

            if kolom in numeriek:
                res = cross_sectionele_ic(df_h, kolom, ret_kolom, horizon, min_per_datum, min_dagen)
                soort = "numeriek"
            else:
                res = cross_sectioneel_boolean_verschil(df_h, kolom, ret_kolom, horizon, min_per_datum, min_dagen)
                soort = "boolean"
            if res is None:
                continue

            res.update({
                "horizon": horizon, "parameter": kolom, "type": soort,
                "n_strategieen": n_strat,
            })
            per_horizon.append(res)

        if not per_horizon:
            overgeslagen.append(horizon)
            continue

        # Keep unavailable tests in the declared family conservatively as p=1;
        # the report retains their missing p-value and explicit failure reason.
        p_waarden = [r["p_waarde"] if np.isfinite(r["p_waarde"]) else 1.0 for r in per_horizon]
        significant_mask = bh_correctie(p_waarden, FDR_ALPHA)
        for r, sig in zip(per_horizon, significant_mask):
            r["significant_fdr"] = bool(sig and np.isfinite(r["p_waarde"]))
        resultaten.extend(per_horizon)

    if genegeerd_weinig_strat:
        unieke = sorted({(p, n) for _, p, n in genegeerd_weinig_strat})
        print(f"\nParameters overgeslagen wegens < {min_strategieen} strategieën ({len(unieke)} unieke parameter(s)):")
        for naam, n in unieke:
            print(f"  {naam:<30} max {n} strategie(ën)")
    if overgeslagen:
        print(f"\nHorizonten zonder resultaten: {overgeslagen}")
    return pd.DataFrame(resultaten)

def print_rapport(stats_df: pd.DataFrame, horizon: int,
                  min_dagen: int, min_strategieen: int) -> str:
    sub = stats_df[stats_df["horizon"] == horizon].copy()
    if sub.empty:
        return f"\nGeen resultaten voor horizon {horizon}d."
    sub["abs_coef"] = sub["coefficient"].abs()
    sub = sub.sort_values("abs_coef", ascending=False)

    markering = "  * PRIMAIR" if horizon == PRIMAIRE_HORIZON else ""
    waarschuw = ""
    if min_dagen < DEFAULT_MIN_DAGEN:
        waarschuw += f" [min_dagen={min_dagen} < {DEFAULT_MIN_DAGEN}]"

    regels = [
        f"\n{'=' * 118}",
        f"HORIZON: {horizon} handelsdagen{markering}  --  cross-sectionele IC per datum"
        f" (Newey-West HAC, FDR alpha={FDR_ALPHA}, min_dagen={min_dagen}, min_strat={min_strategieen},"
        f" {len(sub)} parameters, {int(np.isfinite(sub['p_waarde']).sum())} geldige HAC-toetsen){waarschuw}",
        "=" * 118,
        f"{'parameter':<26}{'type':<10}{'#dagen':>8}{'#obs':>8}{'#strat':>8}"
        f"{'IC / dmediaan':>16}{'t-stat':>9}{'p':>10}  sig?",
    ]
    for _, r in sub.iterrows():
        vlag = "N/B" if not np.isfinite(r["p_waarde"]) else ("JA" if r["significant_fdr"] else "  ")
        label = "rho" if r["type"] == "numeriek" else "d%"
        regels.append(
            f"{r['parameter']:<26}{r['type']:<10}{int(r['n_dagen']):>8}{int(r['n_obs']):>8}"
            f"{int(r['n_strategieen']):>8}{r['coefficient']:>13.4f} {label:>2}"
            f"{r['t_stat']:>9.2f}{r['p_waarde']:>10.4f}  {vlag}"
        )
    for _, row in sub.loc[~np.isfinite(sub['p_waarde'])].iterrows():
        regels.append(f"Niet beschikbaar: {row['parameter']} — {row.get('toets_fout', 'HAC ongeldig')}")
    regels.append('BH geldt per horizon, niet gezamenlijk over alle horizons. HAC is benaderend; datums/gaten en korte historie blijven beperkingen.')
    tekst = "\n".join(regels)
    print(tekst)
    return tekst

def print_decay_curve(stats_df: pd.DataFrame) -> str:
    if stats_df.empty:
        return ""
    sig_params = stats_df.loc[stats_df["significant_fdr"], "parameter"].unique()
    if len(sig_params) == 0:
        return "\nGeen enkele parameter significant op eender welke horizon; geen decay-curve."

    regels = [
        f"\n{'=' * 118}",
        "DECAY-CURVE -- IC/dmediaan per horizon voor elke significante parameter",
        "=" * 118,
        f"{'parameter':<26}{'type':<10}{'#strat':>8}" + "".join(f"{h:>10}d" for h in HORIZONS),
    ]
    for param in sorted(sig_params):
        ptype = stats_df.loc[stats_df["parameter"] == param, "type"].iloc[0]
        max_strat = int(stats_df.loc[stats_df["parameter"] == param, "n_strategieen"].max())
        row = [f"{param:<26}{ptype:<10}{max_strat:>8}"]
        for h in HORIZONS:
            match = stats_df[(stats_df["parameter"] == param) & (stats_df["horizon"] == h)]
            if match.empty:
                row.append(f"{'--':>11}")
            else:
                c = match["coefficient"].iloc[0]
                ster = "*" if match["significant_fdr"].iloc[0] else " "
                row.append(f"{c:>+10.4f}{ster}")
        regels.append("".join(row))
    regels.append("(* = BH-markering binnen die horizon; geen gezamenlijke correctie over alle horizons)")
    tekst = "\n".join(regels)
    print(tekst)
    return tekst

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-n", type=int, default=50)
    parser.add_argument("--min-per-datum", type=int, default=DEFAULT_MIN_PER_DATUM)
    parser.add_argument("--min-dagen", type=int, default=DEFAULT_MIN_DAGEN)
    parser.add_argument("--min-strategieen", type=int, default=DEFAULT_MIN_STRATEGIEEN)
    parser.add_argument("--use-whitelist", action="store_true")
    args = parser.parse_args()

    if not SUPABASE_DB_URL:
        print("FOUT: SUPABASE_DB_URL ontbreekt.", file=sys.stderr)
        sys.exit(1)

    if args.min_dagen < DEFAULT_MIN_DAGEN:
        print(f"LET OP: --min-dagen={args.min_dagen} < {DEFAULT_MIN_DAGEN}. Resultaten zijn indicatief.\n")
    if args.min_strategieen > 1:
        print(f"Filter actief: parameters met < {args.min_strategieen} strategieën worden overgeslagen.\n")

    conn = project_connect(SUPABASE_DB_URL)
    try:
        numeriek, boolean = haal_feature_kolommen(conn)
        numeriek = sorted(set(numeriek) | set(GENERIEKE_TECHNICALS_KOLOMMEN))

        if args.use_whitelist:
            numeriek = [k for k in numeriek if k in ANALYSE_WHITELIST]
            boolean = [k for k in boolean if k in ANALYSE_WHITELIST]
            print(f"Whitelist actief: {len(numeriek)} numerieke + {len(boolean)} boolean features.")
            print(f"Features: {', '.join(numeriek + boolean)}\n")

        print(f"{len(numeriek)} numerieke kolommen + {len(boolean)} boolean-kolommen.\n")

        alle_kolommen = numeriek + boolean
        df = haal_gelabelde_data(conn, alle_kolommen)
        print(f"{len(df)} rijen opgehaald.\n")

        if df.empty:
            print("Nog geen gelabelde data beschikbaar.")
            return

        print("Data per horizon:")
        stats_df = bereken_correlaties(df, numeriek, boolean,
                                       args.min_n, args.min_per_datum, args.min_dagen,
                                       args.min_strategieen)
        if stats_df.empty:
            print(f"\nGeen enkele parameter haalt de drempels.")
            return

        for horizon in HORIZONS:
            if horizon in stats_df["horizon"].values:
                print_rapport(stats_df, horizon, args.min_dagen, args.min_strategieen)
        print_decay_curve(stats_df)

        prim = stats_df[stats_df["horizon"] == PRIMAIRE_HORIZON]
        aantal_sig = int(prim["significant_fdr"].sum()) if not prim.empty else 0
        totaal = len(prim)
        top_sig = prim[prim["significant_fdr"]].assign(abs_coef=lambda d: d["coefficient"].abs()).sort_values("abs_coef", ascending=False)
        top_namen = ", ".join(top_sig["parameter"].head(5)) if not top_sig.empty else "geen"

        extra = []
        for h in HORIZONS:
            if h == PRIMAIRE_HORIZON:
                continue
            sh = stats_df[stats_df["horizon"] == h]
            if sh.empty:
                continue
            extra.append(f"{h}d: {int(sh['significant_fdr'].sum())}/{len(sh)}")
        extra_txt = " | ".join(extra) if extra else "geen"

        waarschuwing = ""
        if args.min_dagen < DEFAULT_MIN_DAGEN:
            waarschuwing += f"\n!! min_dagen={args.min_dagen} < {DEFAULT_MIN_DAGEN} -- indicatief\n"

        n_unavailable = int((~np.isfinite(stats_df['p_waarde'])).sum())
        samenvatting = (
            f"Parameter-correlatie analyse (Newey-West HAC)\n"
            f"min_strategieen={args.min_strategieen}, min_dagen={args.min_dagen}\n"
            f"whitelist={'ja' if args.use_whitelist else 'nee'}\n"
            f"{waarschuwing}\n"
            f"Primair ({PRIMAIRE_HORIZON}d): {aantal_sig}/{totaal} significant na BH (alpha={FDR_ALPHA})\n"
            f"Sterkste: {top_namen}\n\n"
            f"Andere horizonten: {extra_txt}\n\n"
            f"HAC-toets niet beschikbaar: {n_unavailable} parameter/horizon-combinaties; geen gewone standaardfout als vervanging.\n"
            "BH geldt per horizon; andere horizons zijn verkennend. Geen bewijs van benchmarkmeerwaarde.\n"
            "Volledige tabellen + decay-curve: zie workflow-log."
        )
        send_telegram(samenvatting)
    finally:
        conn.close()

if __name__ == "__main__":
    main()

