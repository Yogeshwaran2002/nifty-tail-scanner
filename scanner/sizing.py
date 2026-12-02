"""Position sizing & risk — the layer that actually protects the account.

Entry signals get all the attention; sizing is what separates the retail traders
who survive from the 87.7% who don't (SEBI FY26). Three jobs:

  1. Kelly-fraction sizing from the ML probability — bet more when the (calibrated)
     edge is larger, but HALF-Kelly capped, because full Kelly is too volatile and
     our probabilities are noisy.
  2. Margin feasibility — tell the truth about what a given capital can actually
     fund (a ₹20k account cannot sell a NIFTY option; pretending otherwise is a
     lie by omission).
  3. Drawdown / trust guard — shrink size when the model's LIVE accuracy is
     decaying (fed by the scoreboard). This is the responsible version of "learn
     from failure": down-weight, don't double-down.
"""

from __future__ import annotations

# Rough per-lot margin reality for Indian index derivatives (₹). Order-of-magnitude
# — brokers vary and SPAN changes daily; used only to badge feasibility, not to
# place orders. Verify live in the broker before trading.
MARGIN_HINTS = {
    "etf_buy": 0,            # cash product — cost = price × units, no margin
    "long_debit_spread": 6000,   # net debit ≈ max loss; small
    "credit_spread": 60000,      # defined-risk sell, SPAN+exposure
    "iron_condor": 70000,
    "iron_fly": 65000,
    "short_strangle": 140000,    # undefined risk — big margin
    "futures": 130000,
}


def kelly_fraction(prob_up: float, payoff_ratio: float = 1.0) -> float:
    """Full-Kelly fraction for a binary bet. f* = (p·b − q) / b.

    prob_up: calibrated P(win). payoff_ratio b: avg win / avg loss (1.0 = symmetric).
    Returns 0 when there's no edge (never go short-of-zero here; direction is the
    caller's concern).
    """
    p = max(0.0, min(1.0, prob_up))
    q = 1.0 - p
    if payoff_ratio <= 0:
        return 0.0
    f = (p * payoff_ratio - q) / payoff_ratio
    return max(0.0, f)


def position_size(prob_up: float, capital: float, cfg: dict, *,
                  payoff_ratio: float = 1.0, confidence: str = "low",
                  trust: float = 1.0) -> dict:
    """Translate a probability into a ₹ position, honestly bounded.

    size = capital × halfKelly × confidence_mult × trust × (hard cap)
      - halfKelly   : half of the Kelly fraction (noisy probs → bet smaller)
      - confidence  : low/med/high from the model → 0.3 / 0.6 / 1.0 multiplier
      - trust       : scoreboard live-performance multiplier (≤1; <1 when decaying)
      - hard cap    : never risk more than cfg.sizing.max_fraction of capital
    """
    sz = cfg.get("sizing", {})
    max_frac = sz.get("max_fraction", 0.25)
    kelly_mult = sz.get("kelly_mult", 0.5)         # half-Kelly
    conf_mult = {"low": 0.3, "medium": 0.6, "high": 1.0}.get(confidence, 0.3)

    f_kelly = kelly_fraction(prob_up, payoff_ratio) * kelly_mult
    frac = f_kelly * conf_mult * max(0.0, min(1.0, trust))
    frac = min(frac, max_frac)
    rupees = round(capital * frac, 0)
    return {
        "fraction": round(frac, 4),
        "rupees": rupees,
        "kelly_full": round(kelly_fraction(prob_up, payoff_ratio), 4),
        "capped_at": max_frac,
        "inputs": {"prob_up": round(prob_up, 4), "confidence": confidence,
                   "trust": round(trust, 3), "payoff_ratio": payoff_ratio},
        "note": "Half-Kelly × confidence × live-trust, capped. Noisy edge ⇒ small size by design.",
    }


def margin_feasible(strategy: str, capital: float) -> dict:
    """Can this capital fund this strategy? Returns a badge + the gap."""
    need = MARGIN_HINTS.get(strategy, 0)
    ok = capital >= need
    return {
        "strategy": strategy,
        "margin_needed": need,
        "capital": capital,
        "feasible": ok,
        "badge": "fundable" if ok else "signal-only",
        "shortfall": 0 if ok else round(need - capital, 0),
    }
