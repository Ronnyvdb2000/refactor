"""Positiegrootte, transactiekosten en sizing-tekst.

Centrale constanten en functies die in alle bots terugkwamen. Eén versie,
zodat een wijziging aan het kostenmodel overal tegelijk doorkomt.
"""
import math

TRADE_COST_FIXED = 15.0
TRADE_COST_PCT = 0.0035
SLIPPAGE_PCT = 0.001
RISICO_PCT_DEFAULT = 0.05


def trade_cost(amount: float) -> float:
    """Totale transactiekost voor een bepaald bedrag."""
    return max(TRADE_COST_FIXED, amount * TRADE_COST_PCT) if amount > 0 else 0.0


def _positive_finite(*values):
    try:
        return all(math.isfinite(value) and value > 0 for value in values)
    except (TypeError, ValueError, OverflowError):
        return False


def _shares_for_stop_risk(portfolio_waarde, stop_afstand, risico_pct):
    if not _positive_finite(portfolio_waarde, stop_afstand, risico_pct) or risico_pct > 1:
        return 0, 0.0
    aantal = portfolio_waarde * risico_pct / stop_afstand
    if not math.isfinite(aantal):
        return 0, 0.0
    aandelen = int(aantal)
    return aandelen, round(stop_afstand * aandelen, 2)


def bereken_positie(portfolio_waarde: float, entry_prijs: float,
                    stop_prijs: float,
                    risico_pct: float = RISICO_PCT_DEFAULT):
    """Whole shares within stop-distance risk; costs and cash checks are separate.

    Invalid inputs or a budget below one share return no position.
    """
    if not _positive_finite(entry_prijs, stop_prijs):
        return 0, 0.0
    stop_afstand = entry_prijs - stop_prijs
    return _shares_for_stop_risk(portfolio_waarde, stop_afstand, risico_pct)


def bereken_atr_positie(portfolio_waarde: float, entry_prijs: float,
                        atr: float, sl_mult: float = 2.0,
                        risico_pct: float = RISICO_PCT_DEFAULT):
    """Zoals bereken_positie, maar stop = entry - sl_mult * atr."""
    if not _positive_finite(entry_prijs, atr, sl_mult):
        return 0, entry_prijs, 0.0
    stop_afstand = sl_mult * atr
    stop_loss = entry_prijs - stop_afstand
    if not _positive_finite(stop_afstand, stop_loss):
        return 0, entry_prijs, 0.0
    aandelen, max_verlies = _shares_for_stop_risk(portfolio_waarde, stop_afstand, risico_pct)
    return aandelen, stop_loss, max_verlies


def sizing_tekst(entry: float, stop: float, tp: float,
                 portfolio_waarde: float,
                 risico_pct: float = RISICO_PCT_DEFAULT) -> str:
    """Kant-en-klare tekst voor Telegram/email met sizing-details."""
    aandelen, max_verlies = bereken_positie(portfolio_waarde, entry, stop,
                                             risico_pct)
    investering = round(entry * aandelen, 2)
    kosten = round(trade_cost(investering), 2)
    rr = ((tp - entry) / (entry - stop)) if (entry - stop) > 0 else 0
    return (f"  Entry: {entry:.2f} | Stop: {stop:.2f} | TP: {tp:.2f}\n"
            f"  R/R: {rr:.1f}:1 | {aandelen} stuks | {investering:,.2f}\n"
            f"  Max verlies: {max_verlies:,.2f} | Kosten: {kosten:.2f}")
