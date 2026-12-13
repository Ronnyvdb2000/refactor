#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bot_00ms.py — MINERVINI SEPA ENGINE v2.1

Refactor: gebruikt nu common/ voor alle gedeelde bouwstenen.
Alle indicatoren (ATR, MA's) komen uit common.indicators.
Backtest-functionaliteit is volledig behouden.

v2.1 — wijzigingen t.o.v. v2.0
  1. RS point-in-time in de backtest (geen look-ahead meer): compute_rs_timeseries().
  2. Backtest loopt dagelijks voor exits; MAX_HOLD_DAYS telt nu echt handelsdagen
     (was: 1 per wekelijkse scan = weken). Entries blijven wekelijks (maandag).
  3. Take-profit is niet langer de 60d-hoogste slotkoers. TP = koers * (1 + target_pct),
     R/R wordt daarop berekend en gefilterd (min_rr). Het 'pivot'-veld is nu het
     echte breakout-niveau (20d hoogste slotkoers, excl. vandaag).
  4. vcp_score en rs in de trade-CSV komen nu uit het signaal op het instapmoment.
  5. (extra) Backtest-entries worden gerangschikt op total_score i.p.v. alfabetisch.
  6. (extra) Positie die vandaag instapt wordt niet dezelfde dag al op SL/TP getoetst.
  7. (extra) Kosten bij instap zijn consistent (cash en cost-basis gebruiken dezelfde kost).
  8. (extra) Ticker zonder slotkoers op de scandatum wordt niet beoordeeld (geen 'oude' koers).
  9. (nieuw, naar idee van RyanJHamby/stock-screener) Marktregimefilter: breadth per beurs
     (% aandelen in Stage 2) + optionele benchmark (close > MA200 en MA200 niet dalend).
     Live én in de backtest (point-in-time). Aan/uit via REGIME_CFG["enabled"].
 10. (nieuw) ATR-ondergrens op de stopafstand (min_risk_atr) tegen degeneratief kleine stops.
"""

from common.exports import write_csv, csv_exports_enabled
import sys
import math
from dataclasses import asdict, dataclass
from datetime import date
from typing import List, Dict, Optional, Tuple

import numpy as np
import pandas as pd

from common import (
    today_str, safe_float, yahoo_link, esc,
    download_history, load_active_tickers_from_file as load_tickers_from_file, bouw_bestandslijst, label_voor,
    compute_atr_series,
    send_email,
    bereken_positie, trade_cost,
    SLIPPAGE_PCT, RISICO_PCT_DEFAULT, TRADE_COST_FIXED, TRADE_COST_PCT
)
from common.active_tickers import historical_ticker_lists

try:
    from common.db_logger import log_selectie
except Exception as _e:
    print(f"[WARN] db_logger niet beschikbaar ({_e}) — DB-logging wordt overgeslagen")
    def log_selectie(*args, **kwargs):
        return False

# ============================================================
# CONFIG
# ============================================================

START_CAPITAL        = 50_000.0
MAX_POSITIONS        = 10
RISICO_PCT_PER_TRADE = 0.05
TAX_RATE             = 0.10
MAX_HOLD_DAYS        = 60      # v2.1: HANDELSDAGEN (v2.0: effectief weken, zie punt 2)

MS_CFG = {
    "ma_fast":             50,
    "ma_mid":              150,
    "ma_slow":             200,
    "max_from_high_pct":   25.0,
    "min_from_low_pct":    30.0,
    "rs_min":              70,
    "atr_period":          14,
    "vcp_lookback":        60,
    "vol_contraction_pct": 20.0,
    "volume_dry_pct":      30.0,
    "pivot_lookback":      20,
    "pivot_breakout_vol":  1.5,
    "stop_pct":            8.0,
    "min_score":           2,
    # --- nieuw in v2.1 ---
    "target_pct":          20.0,   # take-profit: +20% t.o.v. de koers (zelfde uitgangspunt als RyanJHamby's R/R-check)
    "min_rr":              2.0,    # signaal alleen als (target-koers)/(koers-stop) >= 2
    "min_risk_atr":        1.0,    # stop minstens 1x ATR14 onder de koers (daarna nog begrensd door stop_pct)
}

# Marktregimefilter (naar idee van RyanJHamby/stock-screener).
# Eigen invulling, NIET overgenomen uit zijn code:
#   breadth  = % van de tickers van die beurs dat in "Stage 2" staat
#              (Trend Template-punten 1-5: koers>MA150/200, MA150>MA200, MA200 stijgt, MA50>MA150/200, koers>MA50)
#   benchmark (optioneel) = benchmark-koers > MA200 en MA200 niet dalend (20d)
# Koopsignalen worden onderdrukt als breadth < breadth_min_pct of de benchmark niet ok is.
# Onbekend (te weinig data) => filter wordt niet toegepast (fail-open) met een waarschuwing.
REGIME_CFG = {
    "enabled":         True,
    "breadth_min_pct": 15.0,
    "min_tickers":     10,     # minder geldige tickers op een datum => breadth onbekend
    # {"*": "SPY"} = één benchmark voor alle beurzen; of {"<beurslabel>": "<ticker>"} per beurs.
    # Leeg = alleen breadth. Beurslabels zijn de waarden uit label_voor(...).
    "benchmarks":      {},
}

BACKTEST_START = "2021-01-01"
BACKTEST_END   = today_str()

# ============================================================
# INDICATOREN
# ============================================================

def _clean_prices(g: pd.DataFrame, required=("Close",)) -> pd.DataFrame:
    """Sorteer echte handelsrijen; vul ontbrekende koersen nooit vooruit in."""
    g = g.copy()
    g["Date"] = pd.to_datetime(g["Date"], errors="coerce")
    for col in ("Open", "High", "Low", "Close", "Volume"):
        if col in g.columns:
            g[col] = pd.to_numeric(g[col], errors="coerce").replace([np.inf, -np.inf], np.nan)
    g = g.dropna(subset=["Date", *required])
    price_cols = [col for col in required if col != "Volume"]
    g = g.loc[(g[price_cols] > 0).all(axis=1)]
    if "Volume" in required:
        g = g.loc[g["Volume"] >= 0]
    return g.sort_values("Date").drop_duplicates("Date", keep="last").reset_index(drop=True)


def add_indicators(df: pd.DataFrame, universe_rs) -> pd.DataFrame:
    """
    universe_rs:
      - Dict[str, float]  -> vaste RS per ticker (live: de RS van vandaag)
      - pd.DataFrame      -> RS per datum (index Date, kolommen Ticker), uit compute_rs_timeseries()
                             (backtest: point-in-time, geen look-ahead)
    """
    rs_is_timeseries = isinstance(universe_rs, pd.DataFrame)
    parts = []
    for ticker, group in df.groupby("Ticker", sort=False):
        g     = _clean_prices(group, ("Close", "High", "Low", "Volume"))
        if g.empty:
            continue
        close = g["Close"]
        high  = g["High"]
        low   = g["Low"]
        vol   = g["Volume"]

        g["MA50"]        = close.rolling(MS_CFG["ma_fast"]).mean()
        g["MA150"]       = close.rolling(MS_CFG["ma_mid"]).mean()
        g["MA200"]       = close.rolling(MS_CFG["ma_slow"]).mean()
        g["MA200_slope"] = g["MA200"].diff(20)

        g["ATR14"]  = compute_atr_series(high, low, close, MS_CFG["atr_period"])
        g["VolMA20"] = vol.rolling(20).mean()
        g["High52w"] = close.rolling(252).max()
        g["Low52w"]  = close.rolling(252).min()

        if rs_is_timeseries:
            if ticker in universe_rs.columns:
                g["RS"] = g["Date"].map(universe_rs[ticker])
            else:
                g["RS"] = np.nan
        else:
            g["RS"] = universe_rs.get(ticker, np.nan)   # OUD (v2.0): enige variant, ook in de backtest
        g["Ticker"]  = ticker

        # "Stage 2" = Trend Template-punten 1-5 (zelfde voorwaarden als check_trend_template).
        # NaN zolang een benodigde MA nog niet beschikbaar is; dient voor breadth + snelle pre-filter.
        stage2 = (
            (close > g["MA150"]) & (close > g["MA200"]) & (g["MA150"] > g["MA200"])
            & (g["MA200_slope"] > 0) & (g["MA50"] > g["MA150"]) & (g["MA50"] > g["MA200"])
            & (close > g["MA50"])
        ).astype(float)
        stage2[g[["MA50", "MA150", "MA200", "MA200_slope"]].isna().any(axis=1)] = np.nan
        g["Stage2"] = stage2

        parts.append(g)

    if not parts:
        return df.iloc[:0].copy()
    return pd.concat(parts).sort_values(["Ticker", "Date"]).reset_index(drop=True)

def compute_rs_ratings(df: pd.DataFrame) -> Dict[str, float]:
    """RS van NU (laatste slotkoers per ticker). Gebruikt door de live engine."""
    rs_map: Dict[str, float] = {}
    perf:   Dict[str, float] = {}
    for ticker, group in df.groupby("Ticker", sort=False):
        g = _clean_prices(group)
        if len(g) < 252:
            continue
        c_now = safe_float(g["Close"].iloc[-1])
        c_3m  = safe_float(g["Close"].iloc[-63])
        c_12m = safe_float(g["Close"].iloc[-252])
        if not all(math.isfinite(value) and value > 0 for value in (c_now, c_3m, c_12m)):
            continue
        perf[ticker] = 0.4 * (c_now - c_3m) / c_3m + 0.6 * (c_now - c_12m) / c_12m

    if not perf:
        return rs_map
    values = sorted(perf.values())
    n = len(values)
    for ticker, p in perf.items():
        rank = sum(1 for v in values if v < p)
        rs_map[ticker] = round((rank / n) * 99, 1)
    return rs_map


def compute_rs_timeseries(df: pd.DataFrame) -> pd.DataFrame:
    """
    RS per DATUM (point-in-time), zelfde formule als compute_rs_ratings:
      perf = 0.4 * (c/c[-63] - 1) + 0.6 * (c/c[-252] - 1)   [iloc[-63] = 62 rijen terug, iloc[-252] = 251 rijen terug]
      RS   = (aantal tickers met lagere perf / aantal geldige tickers) * 99, per datum over het hele universum.
    Op de laatste datum geeft dit dezelfde waarden als compute_rs_ratings (bij gelijke handelskalenders).
    Retourneert DataFrame: index Date, kolommen Ticker.
    """
    perf_cols: Dict[str, pd.Series] = {}
    for ticker, group in df.groupby("Ticker", sort=False):
        g = _clean_prices(group)
        if len(g) < 252:
            continue
        c = g.set_index("Date")["Close"]
        perf_cols[ticker] = 0.4 * (c / c.shift(62) - 1.0) + 0.6 * (c / c.shift(251) - 1.0)
    if not perf_cols:
        return pd.DataFrame()
    wide = pd.DataFrame(perf_cols).sort_index()
    wide = wide.replace([np.inf, -np.inf], np.nan)
    n_valid = wide.count(axis=1).replace(0, np.nan)
    rank = wide.rank(axis=1, method="min") - 1          # = aantal waarden strikt lager
    rs   = rank.div(n_valid, axis=0).mul(99)
    # Python-round i.p.v. numpy-round: bij een exact tiende (bv. 54.45) verschillen die en dan zou de
    # backtest-RS afwijken van compute_rs_ratings() (relevant voor de drempel RS >= 70).
    flat = [round(v, 1) if v == v else float("nan") for v in rs.to_numpy().ravel().tolist()]
    return pd.DataFrame(np.array(flat, dtype=float).reshape(rs.shape), index=rs.index, columns=rs.columns)

# ============================================================
# TREND TEMPLATE
# ============================================================

def check_trend_template(row: pd.Series) -> Tuple[bool, List[str]]:
    close  = safe_float(row.get("Close"))
    ma50   = safe_float(row.get("MA50"))
    ma150  = safe_float(row.get("MA150"))
    ma200  = safe_float(row.get("MA200"))
    ma200s = safe_float(row.get("MA200_slope"))
    h52    = safe_float(row.get("High52w"))
    l52    = safe_float(row.get("Low52w"))
    rs     = safe_float(row.get("RS"), 0.0)

    checks = []
    passed = True

    def chk(condition: bool, ok_msg: str, fail_msg: str):
        nonlocal passed
        if condition:
            checks.append(f"✓ {ok_msg}")
        else:
            checks.append(f"✗ {fail_msg}")
            passed = False

    chk(not math.isnan(close) and not math.isnan(ma150) and not math.isnan(ma200) and close > ma150 and close > ma200, "Close>MA150/MA200", "Close niet boven MA150/MA200")
    chk(not math.isnan(ma150) and not math.isnan(ma200) and ma150 > ma200, "MA150>MA200", "MA150 niet boven MA200")
    chk(not math.isnan(ma200s) and ma200s > 0, "MA200 stijgt", "MA200 daalt/vlak")
    chk(not math.isnan(ma50) and not math.isnan(ma150) and not math.isnan(ma200) and ma50 > ma150 and ma50 > ma200, "MA50>MA150/MA200", "MA50 niet boven MA150/MA200")
    chk(not math.isnan(close) and not math.isnan(ma50) and close > ma50, "Close>MA50", "Close niet boven MA50")

    if not math.isnan(h52) and h52 > 0:
        pct_from_high = (h52 - close) / h52 * 100
        chk(pct_from_high <= MS_CFG["max_from_high_pct"], f"{pct_from_high:.1f}% onder 52w high (<=25%)", f"{pct_from_high:.1f}% onder 52w high (>25%)")
    else:
        checks.append("✗ geen 52w high data")
        passed = False

    if not math.isnan(l52) and l52 > 0:
        pct_from_low = (close - l52) / l52 * 100
        chk(pct_from_low >= MS_CFG["min_from_low_pct"], f"{pct_from_low:.1f}% boven 52w low (>=30%)", f"{pct_from_low:.1f}% boven 52w low (<30%)")
    else:
        checks.append("✗ geen 52w low data")
        passed = False

    chk(rs >= MS_CFG["rs_min"], f"RS={rs:.0f} (>=70)", f"RS={rs:.0f} (<70)")

    return passed, checks

# ============================================================
# VCP DETECTIE
# ============================================================

def detect_vcp(g: pd.DataFrame) -> Tuple[int, List[str], float, float]:
    """
    Retourneert (score, details, pivot, stop).
    v2.1: 'pivot' = breakout-niveau (hoogste slotkoers van de laatste pivot_lookback dagen, excl. vandaag).
          v2.0 gaf hier de 60d-hoogste slotkoers terug en gebruikte die als take-profit.
    """
    score   = 0
    details = []
    close   = g["Close"]
    volume  = g["Volume"]
    atr     = g["ATR14"]
    vol_ma  = g["VolMA20"]

    if len(g) < MS_CFG["vcp_lookback"] + 10:
        return 0, ["onvoldoende data"], float("nan"), float("nan")

    recent      = g.iloc[-MS_CFG["vcp_lookback"]:]
    very_recent = g.iloc[-MS_CFG["pivot_lookback"]:]

    atr_now   = safe_float(atr.iloc[-1])
    atr_start = safe_float(atr.iloc[-MS_CFG["vcp_lookback"]])
    if not math.isnan(atr_now) and not math.isnan(atr_start) and atr_start > 0:
        contraction = (atr_start - atr_now) / atr_start * 100
        if contraction >= MS_CFG["vol_contraction_pct"]:
            score += 1
            details.append(f"✓ ATR contractie {contraction:.1f}%")
        else:
            details.append(f"✗ ATR contractie {contraction:.1f}% (min {MS_CFG['vol_contraction_pct']}%)")
    else:
        details.append("✗ ATR data onvoldoende")

    vol_now  = safe_float(volume.iloc[-1])
    vol_mean = safe_float(vol_ma.iloc[-1])
    if not math.isnan(vol_now) and not math.isnan(vol_mean) and vol_mean > 0:
        vol_ratio = vol_now / vol_mean * 100
        if vol_ratio <= (100 - MS_CFG["volume_dry_pct"]):
            score += 1
            details.append(f"✓ Volume droogvalt {vol_ratio:.0f}% van gem.")
        else:
            details.append(f"✗ Volume {vol_ratio:.0f}% van gem.")
    else:
        details.append("✗ Volume data onvoldoende")

    n = len(recent)
    third = n // 3
    if third >= 5:
        r1 = recent.iloc[:third]["Close"]
        r2 = recent.iloc[third:2*third]["Close"]
        r3 = recent.iloc[2*third:]["Close"]
        range1 = float(r1.max() - r1.min())
        range2 = float(r2.max() - r2.min())
        range3 = float(r3.max() - r3.min())
        if range1 > 0 and range2 < range1 and range3 < range2:
            score += 1
            details.append(f"✓ Pullbacks krimpen: {range1:.2f}->{range2:.2f}->{range3:.2f}")
        else:
            details.append(f"✗ Pullbacks krimpen niet: {range1:.2f}->{range2:.2f}->{range3:.2f}")
    else:
        details.append("✗ Onvoldoende data voor pullback analyse")

    pivot_high      = float(very_recent["Close"].iloc[:-1].max())
    current         = safe_float(close.iloc[-1])
    vol_recent_mean = safe_float(vol_ma.iloc[-MS_CFG["pivot_lookback"]])
    vol_today       = safe_float(volume.iloc[-1])

    breakout = (not math.isnan(current) and current > pivot_high and not math.isnan(vol_today) and not math.isnan(vol_recent_mean) and vol_recent_mean > 0 and vol_today >= vol_recent_mean * MS_CFG["pivot_breakout_vol"])
    if breakout:
        score += 1
        details.append(f"✓ Pivot breakout boven {pivot_high:.2f}")
    else:
        details.append(f"✗ Geen pivot breakout (pivot={pivot_high:.2f})")

    # --- stop ---
    stop_prijs  = float(very_recent["Close"].min())
    stop_max    = current * (1 - MS_CFG["stop_pct"] / 100)
    stop_prijs  = max(stop_prijs, stop_max)
    # v2.1: minimale stopafstand van min_risk_atr x ATR14 (voorkomt stop op ~0% afstand bij een
    # koers die zelf het 20d-laagste punt is), daarna opnieuw begrensd door stop_pct.
    if not math.isnan(atr_now) and atr_now > 0:
        stop_prijs = min(stop_prijs, current - MS_CFG["min_risk_atr"] * atr_now)
        stop_prijs = max(stop_prijs, stop_max)

    # OUD (v2.0): pivot_prijs = float(recent["Close"].max())  # 60d-hoogste slotkoers, werd als TP gebruikt
    pivot_prijs = pivot_high

    return score, details, pivot_prijs, stop_prijs

# ============================================================
# SEPA SIGNAAL
# ============================================================

@dataclass
class SEPASignaal:
    ticker:        str
    price:         float
    trend_passed:  bool
    trend_details: List[str]
    vcp_score:     int
    vcp_details:   List[str]
    pivot:         float      # v2.1: breakout-niveau (20d hoogste slotkoers excl. vandaag)
    stop:          float
    rs:            float
    pct_from_high: float
    pct_from_low:  float
    atr:           float
    total_score:   float
    target:        float      # v2.1: take-profit = koers * (1 + target_pct/100)
    rr:            float      # v2.1: (target - koers) / (koers - stop)

def analyse_ticker(ticker: str, g: pd.DataFrame) -> Optional[SEPASignaal]:
    try:
        g = _clean_prices(g)
        if len(g) < MS_CFG["ma_slow"] + 10:
            return None

        last = g.iloc[-1]
        current_price = safe_float(last.get("Close"))
        if current_price <= 0 or not math.isfinite(current_price):
            return None

        trend_passed, trend_details = check_trend_template(last)
        if not trend_passed:
            return None

        vcp_score, vcp_details, pivot, stop = detect_vcp(g)
        if vcp_score < MS_CFG["min_score"]:
            return None

        # v2.1: risico, doel en R/R-validatie
        risk = current_price - stop
        if not (math.isfinite(stop) and math.isfinite(pivot)) or risk <= 0:
            return None
        target = current_price * (1 + MS_CFG["target_pct"] / 100)
        rr     = (target - current_price) / risk
        if rr < MS_CFG["min_rr"]:
            return None

        h52 = safe_float(last.get("High52w"))
        l52 = safe_float(last.get("Low52w"))
        rs  = safe_float(last.get("RS"), 0.0)
        atr = safe_float(last.get("ATR14"), current_price * 0.02)

        pct_from_high = ((h52 - current_price) / h52 * 100) if h52 > 0 else 0.0
        pct_from_low  = ((current_price - l52) / l52 * 100) if l52 > 0 else 0.0
        total_score   = rs * 0.4 + vcp_score * 15 + (25 - pct_from_high) * 0.5

        return SEPASignaal(
            ticker=ticker, price=round(current_price, 2),
            trend_passed=trend_passed, trend_details=trend_details,
            vcp_score=vcp_score, vcp_details=vcp_details,
            pivot=round(pivot, 2), stop=round(stop, 2),
            rs=round(rs, 1), pct_from_high=round(pct_from_high, 1),
            pct_from_low=round(pct_from_low, 1), atr=round(atr, 4),
            total_score=round(total_score, 1),
            target=round(target, 2), rr=round(rr, 2),
        )
    except Exception as e:
        print(f"[WARN] {ticker}: fout — {e}")
        return None

# ============================================================
# MARKTREGIME (breadth + optionele benchmark)
# ============================================================

@dataclass
class Regime:
    ok:          bool
    breadth_pct: float
    bench_ok:    Optional[bool]
    reason:      str


def compute_breadth(df: pd.DataFrame, tickers: List[str]) -> pd.Series:
    """% tickers in Stage 2 per datum (index Date). NaN als minder dan min_tickers geldige waarden."""
    sub = df[df["Ticker"].isin(tickers)]
    if sub.empty:
        return pd.Series(dtype=float)
    wide = sub.pivot(index="Date", columns="Ticker", values="Stage2").sort_index()
    breadth = wide.mean(axis=1, skipna=True) * 100.0
    breadth[wide.notna().sum(axis=1) < REGIME_CFG["min_tickers"]] = np.nan
    return breadth


def compute_benchmark_ok(bdf: pd.DataFrame) -> pd.Series:
    """1.0 als close > MA200 en MA200 (20d) niet dalend; 0.0 anders; NaN zolang data ontbreekt."""
    g = _clean_prices(bdf)
    if g.empty:
        return pd.Series(dtype=float)
    c      = g.set_index("Date")["Close"]
    ma200  = c.rolling(MS_CFG["ma_slow"]).mean()
    slope  = ma200.diff(20)
    ok     = ((c > ma200) & (slope >= 0)).astype(float)
    ok[ma200.isna() | slope.isna()] = np.nan
    return ok


def load_benchmark_series(period: str) -> Dict[str, pd.Series]:
    out: Dict[str, pd.Series] = {}
    if not REGIME_CFG["enabled"]:
        return out
    wanted = sorted({t for t in REGIME_CFG["benchmarks"].values() if t})
    if not wanted:
        return out
    bdf = download_history(wanted, period=period)
    if bdf is None or bdf.empty:
        print(f"[WARN] Geen benchmarkdata ({', '.join(wanted)}) — benchmarkcheck overgeslagen")
        return out
    for t, g in bdf.groupby("Ticker", sort=False):
        s = compute_benchmark_ok(g)
        if len(s):
            out[t] = s
    missing = sorted(set(wanted) - set(out))
    if missing:
        print(f"[WARN] Geen benchmarkdata voor: {', '.join(missing)} — benchmarkcheck overgeslagen")
    return out


def _last_valid(s: Optional[pd.Series], when: Optional[pd.Timestamp] = None) -> float:
    """Laatste niet-NaN waarde (op of voor 'when'; zonder 'when': de laatste)."""
    if s is None or len(s) == 0:
        return float("nan")
    if when is None:
        v = s.dropna()
        return float(v.iloc[-1]) if len(v) else float("nan")
    v = s.asof(when)
    return float(v) if pd.notna(v) else float("nan")


def regime_at(ex_name: str, when: Optional[pd.Timestamp],
              breadth_by_ex: Dict[str, pd.Series], bench_ok_map: Dict[str, pd.Series]) -> Regime:
    if not REGIME_CFG["enabled"]:
        return Regime(True, float("nan"), None, "regimefilter uit")

    ok = True
    parts: List[str] = []

    breadth = _last_valid(breadth_by_ex.get(ex_name), when)
    if math.isnan(breadth):
        parts.append("breadth onbekend (filter niet toegepast)")
    elif breadth < REGIME_CFG["breadth_min_pct"]:
        ok = False
        parts.append(f"breadth {breadth:.0f}% < {REGIME_CFG['breadth_min_pct']:.0f}%")
    else:
        parts.append(f"breadth {breadth:.0f}%")

    bench_ok: Optional[bool] = None
    bm = REGIME_CFG["benchmarks"].get(ex_name, REGIME_CFG["benchmarks"].get("*"))
    if bm and bm in bench_ok_map:
        flag = _last_valid(bench_ok_map[bm], when)
        if math.isnan(flag):
            parts.append(f"{bm} onbekend")
        elif flag < 0.5:
            ok = False
            bench_ok = False
            parts.append(f"{bm} onder/dalend t.o.v. MA200")
        else:
            bench_ok = True
            parts.append(f"{bm} ok")

    return Regime(ok, breadth, bench_ok, " | ".join(parts))

# ============================================================
# UNIVERSUM
# ============================================================

def load_exchange_universe(verbose: bool = True) -> Dict[str, List[str]]:
    """beurslabel -> tickerlijst (zelfde bronnen als voorheen: bouw_bestandslijst / load_tickers_from_file / label_voor)."""
    exchange_tickers: Dict[str, List[str]] = {}
    for f_name in bouw_bestandslijst():
        tlist = load_tickers_from_file(f_name)
        if not tlist:
            if verbose:
                print(f"Bestand {f_name} niet gevonden of leeg, overslaan.")
            continue
        ex_name = label_voor(f_name)
        exchange_tickers[ex_name] = tlist
        if verbose:
            print(f"  {ex_name}: {len(tlist)} tickers")
    return exchange_tickers

# ============================================================
# OUTPUT
# ============================================================

def _vcp_bar(score: int) -> str:
    return "█" * score + "░" * (4 - score) + f" {score}/4"

def format_bericht(exchange_name: str, signalen: List[SEPASignaal], portfolio_waarde: float,
                   regime: Optional[Regime] = None) -> Optional[str]:
    if not signalen:
        return None

    nu      = today_str()
    max_sc  = max(s.vcp_score for s in signalen)
    toon    = [s for s in signalen if s.vcp_score == max_sc]
    top2    = signalen[:2]
    lbl     = {4: "🔥 PERFECTE VCP (4/4)", 3: "⚡ STERK (3/4)", 2: "📊 WATCHLIST (2/4)"}.get(max_sc, "📊")
    regime_txt = f" | Regime: {esc(regime.reason)}" if regime is not None else ""

    delen = [
        f"📈 *MINERVINI SEPA — {esc(exchange_name)}*",
        f"_{nu} | Stage 2 + VCP | {len(signalen)} kandidaten{regime_txt}_",
        "─────────────────────────────",
        f"🏆 *TOP 2:*",
    ]
    for s in top2:
        # OUD (v2.0): rr = (s.pivot - s.price) / (s.price - s.stop)  -> pivot was de 60d-hoogste slotkoers (vaak ~0 R/R)
        entry = s.price * (1 + SLIPPAGE_PCT)
        aandelen, max_loss = bereken_positie(portfolio_waarde, entry, s.stop)
        investering = round(entry * aandelen, 2)

        delen.append(
            f"• `{s.ticker}` VCP:{_vcp_bar(s.vcp_score)} RS:{s.rs:.0f} "
            f"EUR{s.price:.2f} {yahoo_link(s.ticker)}\n"
            f"  {s.pct_from_high:.1f}% onder high | R/R:{s.rr:.1f}:1 | Pivot: EUR{s.pivot:.2f}\n"
            f"  Entry: EUR{entry:.2f} | Stop: EUR{s.stop:.2f} | Doel: EUR{s.target:.2f} | {aandelen} stuks\n"
            f"  Investering: EUR{investering:,.2f} | Max verlies: EUR{max_loss:,.2f}"
        )

    delen += ["─────────────────────────────", f"*{lbl}:*"]
    for s in [x for x in toon if x not in top2]:
        delen.append(f"• `{s.ticker}` VCP:{_vcp_bar(s.vcp_score)} RS:{s.rs:.0f} EUR{s.price:.2f} | {s.pct_from_high:.1f}% onder high")
    delen.append(f"⚙️ _Stop max {MS_CFG['stop_pct']:.0f}% | RS>={MS_CFG['rs_min']} | Doel +{MS_CFG['target_pct']:.0f}% | R/R>={MS_CFG['min_rr']:.0f} | Risico 5% portfolio_")

    return "\n\n".join(delen)


def format_regime_bericht(exchange_name: str, n_onderdrukt: int, regime: Regime) -> str:
    return "\n\n".join([
        f"📉 *MINERVINI SEPA — {esc(exchange_name)}*",
        f"_{today_str()} | marktregime zwak — koopsignalen onderdrukt_",
        f"{n_onderdrukt} kandidaten voldeden aan Trend Template + VCP, maar: {esc(regime.reason)}",
    ])

# ============================================================
# LIVE ENGINE
# ============================================================

def run_live_engine():
    print(f"{'='*60}")
    print(f"MINERVINI SEPA — LIVE  {today_str()}")
    print(f"{'='*60}")

    exchange_tickers = load_exchange_universe()
    all_tickers: List[str] = sorted({t for tl in exchange_tickers.values() for t in tl})
    if not all_tickers:
        raise RuntimeError("Geen ticker bestanden gevonden.")

    print(f"\nTotaal: {len(all_tickers)} unieke tickers")
    print("Data downloaden (2 jaar)...")
    df = download_history(all_tickers, period="2y")
    if df.empty:
        raise RuntimeError("Geen bruikbare koersdata gedownload.")

    print(f"Data geladen: {df['Ticker'].nunique()} tickers")
    print("RS ratings berekenen...")
    rs_ratings = compute_rs_ratings(df)
    print(f"RS ratings: {len(rs_ratings)} tickers")
    if not rs_ratings:
        raise RuntimeError("Geen RS ratings berekend; controleer de koershistorie.")
    no_rs = sorted(set(df["Ticker"]) - set(rs_ratings))
    if no_rs:
        print(f"[WARN] Geen RS rating voor {len(no_rs)} tickers (minimaal 252 geldige slotkoersen): {', '.join(no_rs)}")
    print("Indicatoren berekenen...")
    df = add_indicators(df, rs_ratings)

    print("Marktregime berekenen...")
    breadth_by_ex = {ex: compute_breadth(df, tl) for ex, tl in exchange_tickers.items()}
    bench_ok_map  = load_benchmark_series("2y")

    portfolio_waarde = START_CAPITAL
    email_delen: List[str] = []
    csv_rows: List[Dict] = []
    total_analysed = 0

    for ex_name, tlist in exchange_tickers.items():
        print(f"\nAnalyseren: {ex_name} ({len(tlist)} tickers)...")
        regime = regime_at(ex_name, None, breadth_by_ex, bench_ok_map)
        print(f"  Regime: {'OK' if regime.ok else 'ZWAK'} — {regime.reason}")

        df_ex = df[df["Ticker"].isin(tlist)].copy()
        missing = sorted(set(tlist) - set(df_ex["Ticker"]))
        if missing:
            print(f"  → Geen bruikbare OHLCV-data ({len(missing)}): {', '.join(missing)}")

        signalen: List[SEPASignaal] = []
        analysed = 0
        insufficient = 0
        for ticker, group in df_ex.groupby("Ticker", sort=False):
            required = ["Close", "MA50", "MA150", "MA200", "MA200_slope", "High52w", "Low52w", "ATR14", "VolMA20", "RS"]
            if len(group) < 252 or not all(math.isfinite(safe_float(group.iloc[-1].get(col))) for col in required):
                insufficient += 1
                print(f"[WARN] {ticker}: onvoldoende koers-, indicator- of RS-data")
                continue
            analysed += 1
            sig = analyse_ticker(ticker, group)
            if sig:
                signalen.append(sig)
                print(f"  ✓ {ticker}: VCP={sig.vcp_score}/4 | RS={sig.rs:.0f} | {sig.pct_from_high:.1f}% onder high | R/R {sig.rr:.1f}")

        signalen.sort(key=lambda s: s.total_score, reverse=True)
        print(f"  → {len(signalen)} SEPA kandidaten")
        total_analysed += analysed
        print(f"  → {analysed} beoordeeld | {analysed - len(signalen)} voldoen niet aan SEPA | {insufficient} onvoldoende data | {len(missing)} zonder koersdata")

        # Regimefilter: bij een zwakke markt geen koopsignalen in rapport/DB (de CSV bevat ze wel, met regime_ok=False)
        tonen = signalen if regime.ok else []
        if signalen and not regime.ok:
            print(f"  → {len(signalen)} kandidaten onderdrukt door marktregime")

        for s in signalen:
            csv_rows.append({"datum": today_str(), "beurs": ex_name, **asdict(s),
                             "regime_ok": regime.ok, "breadth_pct": round(regime.breadth_pct, 1)})
        for s in tonen:
            log_selectie(
                ticker=s.ticker, datum=today_str(), strategie="bot_00ms",
                beurs=ex_name, koers=s.price,
                parameters={
                    "score": s.vcp_score, "total_score": s.total_score,
                    "rs": s.rs, "pivot": s.pivot, "stop": s.stop,
                    "target": s.target, "rr": s.rr,
                    "pct_from_high": s.pct_from_high, "pct_from_low": s.pct_from_low,
                    "atr": s.atr, "grafiek": yahoo_link(s.ticker),
                },
            )

        bericht = format_bericht(ex_name, tonen, portfolio_waarde, regime)
        if not bericht and signalen and not regime.ok:
            bericht = format_regime_bericht(ex_name, len(signalen), regime)
        if bericht:
            email_delen.append(bericht)
            print("  → Rapport toegevoegd aan e-mail; Telegram uitgeschakeld")
        else:
            print(f"  → Geen kandidaten voor bericht: {ex_name}")

    csv_path = f"ms_signalen_{today_str()}.csv"
    columns = ["datum", "beurs", *SEPASignaal.__dataclass_fields__, "regime_ok", "breadth_pct"]
    write_csv(pd.DataFrame(csv_rows, columns=columns), csv_path, index=False)
    if csv_exports_enabled():
        print(f"Opgeslagen: {csv_path} ({len(csv_rows)} signalen)")
    if total_analysed == 0:
        raise RuntimeError("Geen enkele ticker kon worden beoordeeld; controleer de koersdata.")
    if email_delen:
        delivered = send_email(subject=f"Minervini SEPA rapport {today_str()}", body="\n\n" + ("=" * 40 + "\n\n").join(email_delen))
        print("E-mail verstuurd" if delivered else "[WARN] E-mail niet verstuurd; controleer secrets en verzendfouten")

    print(f"\n{'='*60}")
    print("Klaar.")

# ============================================================
# BACKTEST ENGINE
# ============================================================

@dataclass
class BTPosition:
    ticker:      str
    entry_date:  date
    entry_price: float
    size:        int
    cost:        float
    sl:          Optional[float]
    tp:          Optional[float]
    atr:         float
    vcp_score:   int   = 0      # v2.1: uit het signaal bij instap (v2.0: altijd 0 in de trade-CSV)
    rs:          float = 0.0    # v2.1: RS op het instapmoment (v2.0: RS van 'nu' = look-ahead)
    rr:          float = 0.0
    exchange:    str   = ""
    last_close:  float = 0.0    # laatst bekende slotkoers (waardering open posities)
    days:        int   = 0      # v2.1: HANDELSDAGEN sinds instap

@historical_ticker_lists
def run_backtest():
    print(f"{'='*60}")
    print(f"MINERVINI SEPA BACKTEST  {BACKTEST_START} -> {BACKTEST_END}")
    print(f"{'='*60}")

    exchange_tickers = load_exchange_universe(verbose=False)
    all_tickers: List[str] = sorted({t for tl in exchange_tickers.values() for t in tl})

    if not all_tickers:
        print("[ERROR] Geen tickers gevonden.")
        return

    print(f"Tickers: {len(all_tickers)} | Data downloaden (5y)...")
    df = download_history(all_tickers, period="5y")
    if df.empty:
        print("[ERROR] Geen data.")
        return

    # v2.1: RS per datum (point-in-time). OUD (v2.0): rs_ratings = compute_rs_ratings(df) -> RS van vandaag op alle datums
    print("RS (point-in-time) en indicatoren berekenen...")
    rs_wide = compute_rs_timeseries(df)
    if rs_wide.empty:
        print("[ERROR] Geen RS-reeks berekend (minimaal 252 geldige slotkoersen per ticker nodig).")
        return
    df = add_indicators(df, rs_wide)
    if df.empty:
        print("[ERROR] Geen bruikbare data na indicatorberekening.")
        return

    breadth_by_ex = {ex: compute_breadth(df, tl) for ex, tl in exchange_tickers.items()}
    bench_ok_map  = load_benchmark_series("5y")
    ticker_ex: Dict[str, str] = {}
    for ex, tl in exchange_tickers.items():
        for t in tl:
            ticker_ex.setdefault(t, ex)

    # Per ticker: frame + datum-array (voor snel afkappen op de scandatum) + Stage2-array (pre-filter)
    by_ticker: Dict[str, Tuple[pd.DataFrame, np.ndarray, np.ndarray]] = {}
    for t, g in df.groupby("Ticker", sort=False):
        g = g.reset_index(drop=True)
        by_ticker[t] = (g, g["Date"].values, g["Stage2"].values)

    close_wide = (
        df.drop_duplicates(["Date", "Ticker"], keep="last")
          .pivot(index="Date", columns="Ticker", values="Close")
          .sort_index()
    )
    start_ts = pd.Timestamp(BACKTEST_START)
    n_scans  = 0
    blocked_scans: Dict[str, int] = {}
    print(f"Handelsdagen: {len(close_wide)} | entries wekelijks (maandag), exits dagelijks")

    cash      = START_CAPITAL
    positions: Dict[str, BTPosition] = {}
    trades:    List[Dict] = []

    for ts, closes in close_wide.iterrows():
        if ts < start_ts:
            continue
        d = ts.date()

        # ---- 1) exits, dagelijks (v2.1). Posities van vandaag bestaan nog niet. ----
        for ticker, pos in list(positions.items()):
            pos.days += 1                                  # handelsdag sinds instap
            c = closes.get(ticker, np.nan)
            if c is None or pd.isna(c):
                continue
            close = float(c)
            pos.last_close = close
            reason = None
            if close <= pos.sl:
                reason = f"SL ({pos.sl:.2f})"
            elif close >= pos.tp:
                reason = f"TP ({pos.tp:.2f})"
            elif pos.days >= MAX_HOLD_DAYS:
                reason = f"Time ({pos.days}d)"

            if reason:
                exit_slip = close * (1 - SLIPPAGE_PCT)
                gross     = exit_slip * pos.size
                cost      = trade_cost(gross)
                pnl       = gross - cost - (pos.entry_price * pos.size + pos.cost)
                tax       = pnl * TAX_RATE if pnl > 0 else 0.0
                cash     += gross - cost - tax
                trades.append({
                    "entry_date": pos.entry_date.isoformat(),
                    "exit_date":  d.isoformat(),
                    "ticker": ticker, "beurs": pos.exchange,
                    "vcp_score": pos.vcp_score, "rs": pos.rs, "rr": pos.rr,
                    "entry_price": pos.entry_price, "exit_price": round(exit_slip, 4),
                    "size": pos.size, "pnl": round(pnl, 2),
                    "tax": round(tax, 2), "net": round(pnl - tax, 2),
                    "reason": reason, "days": pos.days,
                })
                del positions[ticker]

        # ---- 2) entries, alleen op maandag ----
        if ts.weekday() != 0:
            continue
        n_scans += 1
        if len(positions) >= MAX_POSITIONS:
            continue

        regimes: Dict[str, Regime] = {}
        candidates: List[Tuple[SEPASignaal, str]] = []
        ts64 = ts.to_datetime64()
        for ticker, (g_all, dates, stage2) in by_ticker.items():
            if ticker in positions:
                continue
            ex = ticker_ex.get(ticker, "")
            if ex not in regimes:
                regimes[ex] = regime_at(ex, ts, breadth_by_ex, bench_ok_map)
                if not regimes[ex].ok:
                    blocked_scans[ex] = blocked_scans.get(ex, 0) + 1
            if not regimes[ex].ok:
                continue
            n = int(np.searchsorted(dates, ts64, side="right"))
            if n < MS_CFG["ma_slow"] + 10:
                continue
            if dates[n - 1] != ts64:                       # geen slotkoers op de scandatum -> niet beoordelen
                continue
            if not stage2[n - 1] == 1.0:                   # Stage 2 is een deelverzameling van het Trend Template
                continue
            sig = analyse_ticker(ticker, g_all.iloc[:n])
            if sig:
                candidates.append((sig, ex))

        # v2.1: beste signalen eerst (v2.0: alfabetisch, dus de eerste tickers pakten de vrije slots)
        candidates.sort(key=lambda x: x[0].total_score, reverse=True)
        for sig, ex in candidates:
            if len(positions) >= MAX_POSITIONS:
                break
            entry        = sig.price * (1 + SLIPPAGE_PCT)
            total_waarde = cash + sum(p.last_close * p.size for p in positions.values())
            aandelen, _  = bereken_positie(total_waarde, entry, sig.stop)
            if aandelen <= 0:
                continue
            koopsom     = entry * aandelen
            cost_in     = trade_cost(koopsom)              # v2.1: dezelfde kost voor cash én cost-basis
            investering = koopsom + cost_in                # OUD (v2.0): cost = trade_cost(investering)
            if investering > cash:
                continue
            cash -= investering
            positions[sig.ticker] = BTPosition(
                ticker=sig.ticker, entry_date=d, entry_price=round(entry, 4),
                size=aandelen, cost=cost_in,
                sl=sig.stop, tp=sig.target,                # v2.1: TP = koers * (1 + target_pct) (v2.0: 60d-high)
                atr=sig.atr, vcp_score=sig.vcp_score, rs=sig.rs, rr=sig.rr,
                exchange=ex, last_close=sig.price, days=0,
            )

    final_val = cash + sum(p.last_close * p.size for p in positions.values())

    if blocked_scans:
        print("Scans zonder koopsignalen door marktregime: " +
              ", ".join(f"{ex or '?'} {n}/{n_scans}" for ex, n in sorted(blocked_scans.items())))

    if trades:
        tdf  = pd.DataFrame(trades)
        write_csv(tdf, "ms_backtest_trades.csv", index=False)
        n    = len(tdf)
        nwin = (tdf["net"] > 0).sum()
        pf   = abs(tdf.loc[tdf["net"] > 0, "net"].sum()) / max(abs(tdf.loc[tdf["net"] <= 0, "net"].sum()), 1e-9)
        print(f"\n{'='*60}")
        print(f"Startkapitaal    : EUR{START_CAPITAL:>12,.2f}")
        print(f"Eindkapitaal     : EUR{final_val:>12,.2f}")
        print(f"Totaal rendement : {(final_val-START_CAPITAL)/START_CAPITAL*100:>+.1f}%")
        print(f"Trades           : {n} | Winnaars: {nwin} ({nwin/n*100:.1f}%)")
        print(f"Profit Factor    : {pf:.2f}")
        print(f"Belasting betaald: EUR{tdf['tax'].sum():,.2f}")
        print(f"Gem. houdduur    : {tdf['days'].mean():.1f} handelsdagen")
        print(f"Open posities    : {len(positions)}")
        print(f"{'='*60}")
        if csv_exports_enabled():
            print(f"Opgeslagen: ms_backtest_trades.csv")
    else:
        print("Geen trades gegenereerd.")

# ============================================================
# ENTRYPOINT
# ============================================================

if __name__ == "__main__":
    mode = sys.argv[1].lower() if len(sys.argv) > 1 else "live"
    if mode == "backtest":
        run_backtest()
    else:
        run_live_engine()
