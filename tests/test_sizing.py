"""Unit tests voor sizing en kosten."""
import pytest
from common import (
    trade_cost, bereken_positie, bereken_atr_positie, sizing_tekst,
    TRADE_COST_FIXED, TRADE_COST_PCT,
)

def test_trade_cost_formule():
    assert trade_cost(1000) == pytest.approx(TRADE_COST_FIXED)
    assert trade_cost(10000) == pytest.approx(10000 * TRADE_COST_PCT)
    assert trade_cost(0) == pytest.approx(0.0)
    assert trade_cost(2500) == pytest.approx(15.0)
    assert trade_cost(15 / TRADE_COST_PCT) == pytest.approx(15.0)
    assert trade_cost(5000) == pytest.approx(17.50)

def test_trade_cost_is_per_transactie():
    # Een volledige roundtrip heeft twee afzonderlijke kostenposten.
    aankoop = 2500.0
    verkoop = 2750.0
    assert trade_cost(aankoop) + trade_cost(verkoop) == pytest.approx(30.0)
    assert trade_cost(aankoop + verkoop) == pytest.approx(18.375)

def test_positie_risico_5_procent():
    aandelen, max_verlies = bereken_positie(
        portfolio_waarde=100_000, entry_prijs=100, stop_prijs=95, risico_pct=0.05)
    assert aandelen == 1000
    assert max_verlies == pytest.approx(5000.0)

def test_positie_met_negatieve_stopafstand_geeft_nul():
    aandelen, _ = bereken_positie(100_000, 100, 105)
    assert aandelen == 0

def test_atr_positie():
    aandelen, stop, max_verlies = bereken_atr_positie(
        portfolio_waarde=100_000, entry_prijs=50, atr=1.0,
        sl_mult=2.0, risico_pct=0.05)
    assert aandelen == 2500
    assert stop == pytest.approx(48.0)
    assert max_verlies == pytest.approx(5000.0)

def test_sizing_tekst_bevat_verwachte_velden():
    tekst = sizing_tekst(entry=100, stop=95, tp=110, portfolio_waarde=50_000)
    assert "Entry" in tekst and "Stop" in tekst and "TP" in tekst
    assert "R/R" in tekst


@pytest.mark.parametrize('atr_mode', [False, True])
@pytest.mark.parametrize('capital,risk,expected', [(100, .05, 0), (200, .05, 1), (1000, .025, 2)])
def test_size_respects_stop_risk_even_below_one_share(atr_mode, capital, risk, expected):
    if atr_mode:
        shares, stop, loss = bereken_atr_positie(capital, 100, 5, 2, risk)
        assert stop == 90
    else:
        shares, loss = bereken_positie(capital, 100, 90, risk)
    assert shares == expected
    assert shares * 10 <= capital * risk
    assert loss == shares * 10


@pytest.mark.parametrize('atr_mode', [False, True])
@pytest.mark.parametrize('capital,entry,risk', [
    (0, 100, .05), (-100, 100, .05), (float('nan'), 100, .05),
    (float('inf'), 100, .05), (100, float('nan'), .05),
    (100, float('inf'), .05), (100, 100, 0), (100, 100, -.05),
    (100, 100, float('nan')), (100, 100, float('inf')), (100, 100, 1.1),
])
def test_invalid_budget_or_entry_never_recommends_a_position(atr_mode, capital, entry, risk):
    if atr_mode:
        shares, _, loss = bereken_atr_positie(capital, entry, 5, 2, risk)
    else:
        shares, loss = bereken_positie(capital, entry, 90, risk)
    assert shares == 0
    assert loss == 0


@pytest.mark.parametrize('atr,multiple', [(float('inf'), 2), (5, float('nan')),
    (5, -2), (5, 0), (60, 2), (1e308, 1e308)])
def test_invalid_atr_stop_never_recommends_a_position(atr, multiple):
    shares, _, loss = bereken_atr_positie(1000, 100, atr, multiple)
    assert shares == 0 and loss == 0


def test_no_share_is_visible_in_sizing_text():
    assert '0 stuks' in sizing_tekst(100, 90, 110, 100, .05)


def test_atr_risk_uses_original_distance_without_subtraction_roundoff():
    shares, stop, loss = bereken_atr_positie(2400, 100, 1.2, 2, .05)
    assert shares == 50
    assert stop == pytest.approx(97.6)
    assert loss == 120
