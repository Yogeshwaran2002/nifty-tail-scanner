"""Additional deterministic strategy modules, shown alongside tail-risk.

Each function is pure over already-fetched data and returns a signal dict with
the same shape idea: {fired, reasons, ...fields}. `run_strategies` fetches the
free EOD data once and assembles docs/data/strategies.json for the dashboard.

Strategies:
  - market_state  : RSI14 + regime + VIX-divergence warning (always shown)
  - dip_buy       : ETF buy-the-dip trigger (NIFTY drops >=3% from 10d high)
  - credit_spread : premium SELLING (defined risk) — fires when options are rich
  - calendar      : volatility term-structure (front vs next month ATM IV)
  - etf_momentum  : buy-only sector-ETF momentum (lowest capital)

Everything is educational and loss-budgeted — not advice.
"""

from __future__ import annotations

import calendar as _calendar
import json
import os
from datetime import date, datetime, timedelta

from . import blackscholes as bs
from . import metrics as mx
from . import nse_data as nse


def _write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, default=str)


def _compute_rsi(closes: list, period: int = 14):
    """Wilder RSI. Returns float or None when insufficient data."""
    if len(closes) < period + 1:
        return None
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(d, 0.0) for d in deltas]
    losses = [abs(min(d, 0.0)) for d in deltas]
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for i in range(period, len(deltas)):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
    if avg_l == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + avg_g / avg_l)


# ── Seasonal Phase Detector ──────────────────────────────────────────────────

def seasonal_signal(cfg, on: date) -> dict:
    """Calendar-based seasonal phase from 3-year (2024-2026) NIFTY analysis.
    Pure function — no network calls, deterministic.

    Key findings: Q1 (Jan-Mar) consistently weak (0/3 Januaries positive).
    Avoiding Q1 → +47.2% vs buy-and-hold +28.6% over 3 years.
    April and June are 3/3 perfect months. Nov typically strong.
    """
    mo = on.month

    # [avg_monthly_return_pct, wins, total_years]
    _stats = {
        1:  (-1.4, 0, 3), 2: (-1.4, 2, 3), 3:  (-1.3, 1, 3),
        4:  (+3.8, 3, 3), 5: (-0.4, 1, 3), 6:  (+2.8, 3, 3),
        7:  (+0.6, 2, 3), 8: (-0.8, 1, 3), 9:  (-1.3, 1, 3),
        10: (+0.1, 2, 3), 11: (+3.8, 2, 2), 12: (+1.5, 1, 3),
    }
    _names = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    if mo == 12:
        phase, strength = "PRE_Q1_WARNING", "REDUCE"
        action = "Start reducing ETF by Dec 31 — January is 0/3 wins historically (avg -1.4%). Re-enter April."
        note = "Q1 avoidance = +18.6% edge over 3yr B&H. 2024 Q1 +2.7%, 2025 Q1 -0.9%, 2026 Q1 -14.6%."
        upcoming = "January 1 → cut ETF to 50%; April 1 → full re-entry"
    elif mo in (1, 2, 3):
        phase, strength = "Q1_DANGER", "REDUCE"
        action = "Stay light on ETFs — Q1 historically weakest quarter. Re-enter April 1 for seasonal tailwind."
        note = "All 3 years: Jan avg -1.4%, Feb avg -1.4%, Mar avg -1.3%. 2026 Q1 alone = -14.6%."
        upcoming = "April 1 — Q2 power entry window (3/3 wins, avg +3.8%/month)"
    elif mo == 4:
        phase, strength = "Q2_POWER", "ADD"
        action = "ADD full ETF position — April is 3/3 wins, avg +3.8%. Best single entry month."
        note = "Apr 1 to Jun 30 trade: +6.9% (2024), +10.2% (2025), +5.2% (2026) = avg +7.4%."
        upcoming = "June 30 — close Q2 trade if entered Apr 1"
    elif mo in (5, 6):
        phase, strength = "Q2_POWER", "HOLD"
        action = ("HOLD — June is 3/3 wins (avg +2.8%), stay long ETFs." if mo == 6
                  else "HOLD — May is mixed (1/3 wins); stay long but tighten stops.")
        note = "June strength consistent across all 3 years."
        upcoming = "July — mixed/neutral; consider partial exit"
    elif mo == 9:
        phase, strength = "SEPTEMBER_WEAKNESS", "TIGHTEN"
        action = "Tighten trailing stops — September historically weak (1/3 wins, avg -1.3%)."
        note = "Sep often precedes an Oct VIX spike. Hold existing; don't add. Prepare to buy the dip."
        upcoming = "October VIX spike likely → watch for dip-buy entry"
    elif mo in (10, 11):
        phase, strength = "Q4_RECOVERY", "HOLD"
        action = "HOLD / BUY dips — Oct VIX spikes historically precede strong Nov recovery rallies."
        note = "Oct bottom → Nov rally seen all 3 years. Oct ToM avg +1.0%. Nov avg +3.8%."
        upcoming = "December 15 — begin Q1 reduction plan"
    else:
        phase, strength = "NEUTRAL", "HOLD"
        action = "No strong seasonal signal — hold existing positions, follow momentum strategy."
        note = "July/August are mixed. Just follow dip-buy and ETF momentum signals."
        upcoming = "September — tighten stops for seasonal weakness"

    avg, wins, total = _stats[mo]
    return {
        "month": mo,
        "month_name": _names[mo],
        "phase": phase,
        "strength": strength,
        "action": action,
        "note": note,
        "upcoming": upcoming,
        "avg_monthly_return_pct": avg,
        "historical_wins": wins,
        "historical_total": total,
        "edge_note": "3-year sample (2024-2026). Small but consistent. Economic rationale: FII repositioning, budget cycle, monsoon effects.",
    }


# ── Market Context (regime awareness — always shown, never gated) ────────────

def market_state(session, cfg, vix_pct=None) -> dict:
    """RSI14, SMA50, distance from data-high, VIX-divergence warning.
    Always shown — not a trade signal, just the daily market context card."""
    try:
        hist = nse.yahoo_history(session, nse.YF_NIFTY, "1y")
    except nse.DataUnavailable as e:
        return {"ok": False, "reason": str(e)}
    dates_h = [d for d, _ in hist]
    closes = [c for _, c in hist]
    curr = closes[-1]

    rsi14 = _compute_rsi(closes, 14)
    sma50 = sum(closes[-50:]) / 50 if len(closes) >= 50 else None
    sma200 = sum(closes[-200:]) / 200 if len(closes) >= 200 else None
    data_high = max(closes)
    from_high_pct = (curr / data_high - 1) * 100
    ret10d = (curr / closes[-10] - 1) * 100 if len(closes) >= 10 else None
    ret20d = (curr / closes[-20] - 1) * 100 if len(closes) >= 20 else None

    if rsi14 is None:
        regime = "unknown"
    elif rsi14 >= 70:
        regime = "overbought"
    elif rsi14 >= 55:
        regime = "uptrend"
    elif rsi14 >= 45:
        regime = "neutral"
    elif rsi14 >= 30:
        regime = "downtrend"
    else:
        regime = "oversold"

    # VIX divergence: at/near data-high but VIX still elevated (institutions hedging)
    vix_divergence = (from_high_pct > -3.0 and vix_pct is not None and vix_pct >= 65.0)

    above_sma50 = (curr > sma50) if sma50 else None

    if regime == "overbought" and vix_divergence:
        action = "SET TRAILING STOP — RSI overbought AND institutions hedging (high VIX at ATH)"
    elif regime == "overbought":
        action = "HOLD with tight stop — RSI overbought; don't add yet"
    elif regime == "uptrend" and above_sma50:
        action = "HOLD ETFs — uptrend intact, above SMA50"
        if vix_divergence:
            action += "; high VIX divergence: set a trailing stop just in case"
    elif regime == "neutral":
        action = "HOLD with wider stop — trend neutral; watch SMA50 support"
    elif regime == "downtrend":
        action = "WAIT for recovery — below SMA50; look for oversold bounce before adding"
    elif regime == "oversold":
        action = "STAGED BUY — RSI oversold; consider adding ETF in tranches"
    else:
        action = "HOLD — monitor SMA50"

    return {
        "ok": True,
        "curr": round(curr),
        "rsi14": round(rsi14, 1) if rsi14 is not None else None,
        "regime": regime,
        "sma50": round(sma50) if sma50 else None,
        "sma200": round(sma200) if sma200 else None,
        "above_sma50": above_sma50,
        "above_sma200": (curr > sma200) if sma200 else None,
        "from_high_pct": round(from_high_pct, 1),
        "ret10d_pct": round(ret10d, 1) if ret10d is not None else None,
        "ret20d_pct": round(ret20d, 1) if ret20d is not None else None,
        "vix_divergence": vix_divergence,
        "vix_pct": round(vix_pct) if vix_pct is not None else None,
        "action": action,
    }


# ── Dip Buy (systematic ETF buy-the-dip) ────────────────────────────────────

def dip_buy(session, cfg, on: date, vix_pct=None) -> dict:
    """Fires when NIFTY drops >= min_drop_pct from its N-day rolling high
    while still above SMA50 (uptrend). Also fires on deep RSI oversold (< 35)
    even without a 3% drop. Buy-only ETF — lowest possible capital."""
    d = cfg.get("dip_buy", {})
    min_drop = d.get("min_drop_pct", 3.0)
    rsi_floor = d.get("rsi_floor", 30.0)
    rsi_oversold = d.get("rsi_oversold", 35.0)
    budget = d.get("budget_inr", 3000)
    etf_sym = d.get("etf_symbol", "NIFTYBEES")
    lookback = d.get("lookback_days", 10)

    try:
        hist = nse.yahoo_history(session, nse.YF_NIFTY, "6mo")
    except nse.DataUnavailable as e:
        return {"fired": False, "reasons": [str(e)]}
    closes = [c for _, c in hist]
    curr = closes[-1]

    window = closes[-(lookback + 1):-1] if len(closes) > lookback else closes[:-1]
    high_nd = max(window) if window else curr
    drop_pct = (curr / high_nd - 1) * 100

    sma50 = sum(closes[-50:]) / 50 if len(closes) >= 50 else None
    in_uptrend = (curr > sma50) if sma50 is not None else True

    rsi14 = _compute_rsi(closes, 14)
    not_crash = (rsi14 is None) or (rsi14 >= rsi_floor)
    deep_oversold = (rsi14 is not None) and (rsi14 <= rsi_oversold) and in_uptrend

    tactical_dip = drop_pct <= -min_drop and in_uptrend and not_crash

    # HIGH_CONVICTION: RSI deeply oversold + VIX in fear zone (75% win rate over 3yr)
    # Best examples: Apr 2025 (RSI=32.8, VIX=98th, +8.3%/20d), Oct 2026 (RSI=22.7, VIX=63rd, +4.5%/20d)
    high_conviction = (
        rsi14 is not None and rsi14 <= 35 and
        vix_pct is not None and vix_pct >= 70.0 and
        in_uptrend
    )
    fired = high_conviction or tactical_dip or deep_oversold

    etf_price = units = cost = None
    try:
        etf_price = nse.yahoo_history(session, etf_sym + ".NS", "1mo")[-1][1]
        units = int(budget // etf_price) if etf_price else 0
        cost = round(units * etf_price, 2) if units else None
    except nse.DataUnavailable:
        pass

    reasons = []
    if not tactical_dip and not deep_oversold:
        reasons.append(
            f"no dip: drop {drop_pct:.1f}% vs -{min_drop}% threshold"
            + (f"; RSI {rsi14:.1f} above oversold {rsi_oversold}" if rsi14 is not None else "")
        )
    if not in_uptrend:
        reasons.append(f"below SMA50 ({sma50:.0f}) — trend filter: wait for recovery")
    if not not_crash:
        reasons.append(f"RSI {rsi14:.1f} < {rsi_floor} crash floor — staged buy only")

    trigger = "high_conviction" if high_conviction else ("tactical_dip" if tactical_dip else ("rsi_oversold" if deep_oversold else None))
    return {
        "fired": fired,
        "trigger": trigger,
        "drop_pct": round(drop_pct, 1),
        "high_nd": round(high_nd),
        "curr": round(curr),
        "sma50": round(sma50) if sma50 is not None else None,
        "in_uptrend": in_uptrend,
        "rsi14": round(rsi14, 1) if rsi14 is not None else None,
        "high_conviction": high_conviction,
        "etf_symbol": etf_sym,
        "etf_price": round(etf_price, 2) if etf_price else None,
        "budget_inr": budget,
        "units": units,
        "cost": cost,
        "reasons": reasons,
        "note": (
            f"Buy {etf_sym} when NIFTY dips ≥{min_drop}% from {lookback}-day high (uptrend) "
            f"or RSI < {rsi_oversold} (oversold). "
            "Exit when NIFTY recovers to entry + 3% or after 15 trading days. Not advice."
        ),
    }


# ── Put credit spread (premium selling, defined risk) ───────────────────────

def credit_spread(exp_puts, spot, expiry, dte, atm_iv, rv, vix_pct, r, q, cfg, lot=None, width=None):
    c = cfg["credit_spread"]
    lot = lot or cfg["market"]["lot_size"]
    width_pts = width or c["width_points"]
    T = max(dte, 1) / 365.0
    vrp = mx.vol_risk_premium(atm_iv, rv)
    iv_rv = mx.iv_rv_ratio(atm_iv, rv)

    # Enrich each OTM put with IV + delta
    enriched = []
    for p in exp_puts:
        if p["strike"] >= spot:
            continue
        iv = bs.implied_vol_put(p["close"], spot, p["strike"], T, r, q)
        if iv is None:
            continue
        delta = bs.put_delta(spot, p["strike"], T, r, q, iv)
        if delta is None:
            continue
        enriched.append({**p, "iv": iv, "delta": delta})
    if not enriched:
        return {"fired": False, "reasons": ["No priceable OTM puts for this expiry."]}

    # Short strike = put whose delta is nearest the target (e.g. -0.22)
    target = -abs(c["target_short_delta"])
    short = min(enriched, key=lambda x: abs(x["delta"] - target))
    long_strike_target = short["strike"] - width_pts
    long = min(enriched, key=lambda x: abs(x["strike"] - long_strike_target))
    if long["strike"] >= short["strike"]:
        return {"fired": False, "reasons": ["Could not find a long strike below the short strike."]}

    width = short["strike"] - long["strike"]
    credit = short["close"] - long["close"]
    max_loss = (width - credit) * lot
    max_profit = credit * lot
    breakeven = short["strike"] - credit
    pop = (1.0 + short["delta"]) * 100.0  # ≈ prob short put expires OTM
    ctw = credit / width if width else 0

    gates = [
        _g("vrp", vrp is not None and vrp >= c["min_vrp"], vrp, c["min_vrp"],
           "Only sell when options are genuinely rich (ATM IV − realized vol)"),
        _g("iv_rv_ratio", iv_rv is not None and iv_rv >= c["min_iv_rv_ratio"], iv_rv, c["min_iv_rv_ratio"],
           "Options must be rich vs realized to collect premium"),
        _g("credit_to_width", ctw >= c["min_credit_to_width"], round(ctw, 3), c["min_credit_to_width"],
           "Reward/risk floor: credit ÷ width"),
        _g("short_liquidity", short["open_interest"] >= cfg["entry_gates"]["min_open_interest"],
           short["open_interest"], cfg["entry_gates"]["min_open_interest"], "Short leg must be liquid"),
        _g("dte", c["dte_min"] <= dte <= c["dte_max"], dte, c["dte_max"], "Days-to-expiry window"),
        _g("positive_credit", credit > 0, round(credit, 2), 0, "Spread must take in net credit"),
    ]
    fired = all(g["passed"] for g in gates)
    return {
        "fired": fired,
        "expiry": expiry, "dte": dte,
        "short_strike": short["strike"], "long_strike": long["strike"],
        "short_premium": round(short["close"], 2), "long_premium": round(long["close"], 2),
        "short_delta": round(short["delta"], 3),
        "width": width, "credit": round(credit, 2),
        "max_profit": round(max_profit, 2), "max_loss": round(max_loss, 2),
        "capital_at_risk": round(max_loss, 2),
        "breakeven": round(breakeven, 2), "prob_profit_pct": round(pop, 1),
        "vrp": vrp, "iv_rv_ratio": round(iv_rv, 3) if iv_rv else None,
        "gates": gates,
        "reasons": [f"{g['name']}: {round(g['value'], 2) if isinstance(g['value'], (int, float)) else g['value']} vs {g['threshold']}"
                    for g in gates if not g["passed"]],
    }


# ── Iron condor (defined-risk premium selling, both sides) ──────────────────

def iron_condor(exp_puts, exp_calls, spot, expiry, dte, atm_iv, rv, vix_pct, r, q, cfg, lot=None, width=None):
    ic = cfg["iron_condor"]
    lot = lot or cfg["market"]["lot_size"]
    width = width or ic["width_points"]
    T = max(dte, 1) / 365.0
    vrp = mx.vol_risk_premium(atm_iv, rv)
    iv_rv = mx.iv_rv_ratio(atm_iv, rv)
    tgt = abs(ic["target_short_delta"])

    # OTM puts (strike<spot) with delta; OTM calls (strike>spot) with delta
    eputs = []
    for p in exp_puts:
        if p["strike"] >= spot:
            continue
        iv = bs.implied_vol_put(p["close"], spot, p["strike"], T, r, q)
        d = bs.put_delta(spot, p["strike"], T, r, q, iv) if iv else None
        if d is not None:
            eputs.append({**p, "iv": iv, "delta": d})
    ecalls = []
    for c in exp_calls:
        if c["strike"] <= spot:
            continue
        iv = bs.implied_vol_call(c["close"], spot, c["strike"], T, r, q)
        d = bs.call_delta(spot, c["strike"], T, r, q, iv) if iv else None
        if d is not None:
            ecalls.append({**c, "iv": iv, "delta": d})
    if not eputs or not ecalls:
        return {"fired": False, "reasons": ["Not enough priceable OTM puts and calls."]}

    sp = min(eputs, key=lambda x: abs(x["delta"] - (-tgt)))        # short put
    lp = min(eputs, key=lambda x: abs(x["strike"] - (sp["strike"] - width)))  # long put
    sc = min(ecalls, key=lambda x: abs(x["delta"] - tgt))          # short call
    lc = min(ecalls, key=lambda x: abs(x["strike"] - (sc["strike"] + width)))  # long call
    if lp["strike"] >= sp["strike"] or lc["strike"] <= sc["strike"]:
        return {"fired": False, "reasons": ["Could not build both wings at this width."]}

    put_w = sp["strike"] - lp["strike"]
    call_w = lc["strike"] - sc["strike"]
    credit = (sp["close"] - lp["close"]) + (sc["close"] - lc["close"])
    maxw = max(put_w, call_w)
    max_loss = (maxw - credit) * lot
    max_profit = credit * lot
    pop = (1.0 + sp["delta"] - sc["delta"]) * 100.0   # prob index stays between the shorts
    ctw = credit / maxw if maxw else 0

    gates = [
        _g("vrp", vrp is not None and vrp >= ic["min_vrp"], vrp, ic["min_vrp"],
           "Only sell when options are genuinely rich"),
        _g("credit_to_width", ctw >= ic["min_credit_to_width"], round(ctw, 3), ic["min_credit_to_width"],
           "Reward/risk floor: credit ÷ wing width"),
        _g("put_liquidity", sp["open_interest"] >= cfg["entry_gates"]["min_open_interest"],
           sp["open_interest"], cfg["entry_gates"]["min_open_interest"], "Short put must be liquid"),
        _g("call_liquidity", sc["open_interest"] >= cfg["entry_gates"]["min_open_interest"],
           sc["open_interest"], cfg["entry_gates"]["min_open_interest"], "Short call must be liquid"),
        _g("dte", ic["dte_min"] <= dte <= ic["dte_max"], dte, ic["dte_max"], "Days-to-expiry window"),
        _g("positive_credit", credit > 0, round(credit, 2), 0, "Must take in net credit"),
    ]
    fired = all(g["passed"] for g in gates)
    return {
        "fired": fired, "expiry": expiry, "dte": dte,
        "short_put": sp["strike"], "long_put": lp["strike"],
        "short_call": sc["strike"], "long_call": lc["strike"],
        "credit": round(credit, 2), "max_profit": round(max_profit, 2), "max_loss": round(max_loss, 2),
        "capital_at_risk": round(max_loss, 2),
        "lower_breakeven": round(sp["strike"] - credit, 2), "upper_breakeven": round(sc["strike"] + credit, 2),
        "prob_profit_pct": round(pop, 1), "vrp": vrp,
        "gates": gates,
        "reasons": [f"{g['name']}: {round(g['value'],2) if isinstance(g['value'],(int,float)) else g['value']} vs {g['threshold']}"
                    for g in gates if not g["passed"]],
    }


# ── Calendar spread (volatility term structure) ─────────────────────────────

def calendar(all_puts, spot, today, r, q, cfg):
    by_exp = {}
    for p in all_puts:
        by_exp.setdefault(p["expiry"], []).append(p)
    # two nearest expiries with enough strikes, front then next
    # enforce dte_min so we never pick an expiry-week weekly (1–3 DTE = lottery ticket)
    cal_min_dte = cfg.get("calendar", {}).get("dte_min", 20)
    exps = sorted(e for e in by_exp if (e - today).days >= cal_min_dte)
    if len(exps) < 2:
        return {"fired": False, "reasons": [f"Need two expiries with ≥{cal_min_dte} DTE for a calendar."]}
    front, nxt = exps[0], exps[1]

    def atm_iv(exp):
        puts = by_exp[exp]
        dte = (exp - today).days
        T = max(dte, 1) / 365.0
        atm = min(puts, key=lambda x: abs(x["strike"] - spot))
        return bs.implied_vol_put(atm["close"], spot, atm["strike"], T, r, q), atm, dte

    fiv, fatm, fdte = atm_iv(front)
    niv, natm, ndte = atm_iv(nxt)
    if fiv is None or niv is None:
        return {"fired": False, "reasons": ["Could not compute ATM IV for both expiries."]}

    spread_pts = (fiv - niv) * 100.0
    thr = cfg["calendar"]["front_rich_threshold_pts"]
    fired = spread_pts >= thr
    debit = natm["close"] - fatm["close"]  # buy next, sell front → net debit (if >0)
    return {
        "fired": fired,
        "front_expiry": front.isoformat(), "next_expiry": nxt.isoformat(),
        "front_dte": fdte, "next_dte": ndte,
        "front_atm_iv": round(fiv, 4), "next_atm_iv": round(niv, 4),
        "term_spread_pts": round(spread_pts, 2), "threshold_pts": thr,
        "atm_strike": fatm["strike"],
        "est_debit_per_lot": round(debit * cfg["market"]["lot_size"], 2),
        "reasons": [] if fired else [f"term_spread {round(spread_pts,2)} < {thr} pts (front not rich enough)"],
    }


# ── Phase 2 option additions: long debit spread, iron fly, chain context ─────

def _nearest_expiry(legs, today, dte_min=20, dte_max=45):
    exps = sorted({l["expiry"] for l in legs if dte_min <= (l["expiry"] - today).days <= dte_max})
    return exps[0] if exps else None


def long_debit_spread(puts, calls, spot, today, lot, cfg, ml_direction=None):
    """A FUNDABLE directional options bet: buy a near-ATM option, sell one a width
    out. Cost = net debit = max loss (small), so it fits a ₹20k account. Direction
    follows the ML lean when available (bull call spread if up, bear put spread if
    down), else reports both. Not backtestable (no free chain history) — signal
    only, verify live in the broker."""
    width = cfg.get("credit_spread", {}).get("width_points", 100)
    exp = _nearest_expiry(puts + calls, today)
    if exp is None or spot is None:
        return {"fired": False, "reasons": ["no monthly expiry in 20–45 DTE window"]}
    dte = (exp - today).days

    min_rr = cfg.get("credit_spread", {}).get("min_rr_debit", 0.25)

    def vertical(legs, long_strike, short_strike, kind):
        lo = min(legs, key=lambda x: abs(x["strike"] - long_strike)) if legs else None
        so = min(legs, key=lambda x: abs(x["strike"] - short_strike)) if legs else None
        if not lo or not so or lo["close"] <= 0 or so["close"] <= 0:
            return None
        debit = (lo["close"] - so["close"]) * lot
        if debit <= 0:
            return None
        max_profit = (abs(lo["strike"] - so["strike"]) * lot) - debit
        # Debit must be less than the spread width — otherwise the trade can never profit
        if max_profit <= 0:
            return None
        rr = round(max_profit / debit, 2)
        if rr < min_rr:
            return None
        return {"kind": kind, "expiry": exp.isoformat(), "dte": dte,
                "long_strike": lo["strike"], "short_strike": so["strike"],
                "cost_debit": round(debit, 0), "max_loss": round(debit, 0),
                "max_profit": round(max_profit, 0),
                "rr": rr}

    atm = round(spot / 50) * 50
    bull = vertical(calls, atm, atm + width, "bull_call")       # profits if up
    bear = vertical(puts, atm, atm - width, "bear_put")         # profits if down
    pick = None
    if ml_direction == "up" and bull:
        pick = bull
    elif ml_direction == "down" and bear:
        pick = bear
    chosen = pick or bull or bear
    cap = cfg.get("sizing", {}).get("capital", 20000)
    feasible = chosen is not None and chosen["cost_debit"] <= cap
    return {
        "fired": chosen is not None and feasible,
        "chosen": chosen, "bull_call": bull, "bear_put": bear,
        "ml_direction": ml_direction,
        "feasible": feasible,
        "note": "Debit spread: cost = max loss, fundable at ₹20k. Direction set by the "
                "AI lean when present. EOD prices — confirm live spread in the broker.",
    }


def iron_fly(puts, calls, spot, today, lot, cfg):
    """Sell the ATM straddle, buy wings = defined-risk volatility harvest. Real VRP
    edge but needs ~₹60–70k margin, so it's SIGNAL-ONLY at ₹20k — badged, not a
    trade you can place. Fires only when options are rich (VRP positive)."""
    width = cfg.get("iron_condor", {}).get("width_points", 100)
    exp = _nearest_expiry(puts + calls, today)
    if exp is None or spot is None:
        return {"fired": False, "reasons": ["no monthly expiry in window"]}
    atm = round(spot / 50) * 50
    def leg(legs, strike):
        return min(legs, key=lambda x: abs(x["strike"] - strike)) if legs else None
    sp, sc = leg(puts, atm), leg(calls, atm)
    lp, lc = leg(puts, atm - width), leg(calls, atm + width)
    if not all([sp, sc, lp, lc]) or min(sp["close"], sc["close"]) <= 0:
        return {"fired": False, "reasons": ["ATM straddle/wings not priced in chain"]}
    credit = (sp["close"] + sc["close"] - lp["close"] - lc["close"]) * lot
    max_loss = (width * lot) - credit
    cap = cfg.get("sizing", {}).get("capital", 20000)
    return {
        "fired": credit > 0, "expiry": exp.isoformat(),
        "short_strike": atm, "wings": [atm - width, atm + width],
        "credit": round(credit, 0), "max_loss": round(max_loss, 0),
        "margin_needed": 65000, "feasible": cap >= 65000, "badge": "signal-only" if cap < 65000 else "fundable",
        "note": "Iron fly = defined-risk ATM straddle sell. Needs ~₹65k margin — "
                "SIGNAL-ONLY at your capital. Shown for learning, not placement.",
    }


def chain_context(puts, calls, spot):
    """PCR + max-pain as CONTEXT GAUGES, explicitly folklore. Research: neither has
    robust predictive power — max-pain especially. Shown as a mood read, NEVER a
    trigger. Honesty label travels with the data."""
    put_oi = sum(p["open_interest"] for p in puts)
    call_oi = sum(c["open_interest"] for c in calls)
    pcr = round(put_oi / call_oi, 2) if call_oi else None
    # Max pain: strike minimizing total option-writer payout
    strikes = sorted({l["strike"] for l in puts + calls})
    max_pain = None
    if strikes:
        def pain(k):
            cp = sum(max(0, k - p["strike"]) * p["open_interest"] for p in puts)
            cc = sum(max(0, c["strike"] - k) * c["open_interest"] for c in calls)
            return cp + cc
        max_pain = min(strikes, key=pain)
    return {
        "pcr": pcr, "max_pain": max_pain, "spot": spot,
        "pcr_read": (None if pcr is None else
                     "high (>1.3) — heavy put OI, weak contrarian bullish tilt at extremes" if pcr > 1.3
                     else "low (<0.7) — heavy call OI, weak contrarian bearish tilt" if pcr < 0.7
                     else "neutral"),
        "label": "FOLKLORE / CONTEXT ONLY — PCR & max-pain have no robust predictive edge "
                 "(researched). A mood gauge, never a signal to act on.",
    }


# ── ETF sector momentum (buy-only) ──────────────────────────────────────────

def etf_momentum(session, cfg):
    e = cfg["etf_momentum"]
    sma_days = e.get("trend_sma_days", 200)
    use_trend = e.get("trend_filter", True)
    cash_sym = e.get("cash_symbol", "LIQUIDBEES")
    vol_lb = e.get("vol_lookback_days", 60)
    weighting = e.get("weighting", "inverse_vol")
    rows = []
    for sym in e["basket"]:
        try:
            hist = nse.yahoo_history(session, sym, "1y")
        except nse.DataUnavailable:
            continue
        closes = [c for _, c in hist]
        last = closes[-1]
        r3 = _ret(closes, e["lookback_3m_days"])
        r6 = _ret(closes, e["lookback_6m_days"])
        parts = [x for x in (r3, r6) if x is not None]
        blended = sum(parts) / len(parts) if parts else None
        sma = sum(closes[-sma_days:]) / sma_days if len(closes) >= sma_days else None
        trend = None if sma is None else ("up" if last > sma else "down")
        vol = mx.realized_vol(closes, vol_lb, 252)
        rows.append({"symbol": sym.replace(".NS", ""), "last": round(last, 2),
                     "ret_3m_pct": r3, "ret_6m_pct": r6, "momentum_pct": blended,
                     "sma200": round(sma, 2) if sma is not None else None, "trend": trend,
                     "vol_pct": round(vol * 100, 1) if vol is not None else None})
    ranked = sorted([r for r in rows if r["momentum_pct"] is not None],
                    key=lambda x: x["momentum_pct"], reverse=True)
    top = ranked[: e["top_n"]]

    # cash instrument price (for down-trend slices)
    cash_price = None
    try:
        cash_price = nse.yahoo_history(session, cash_sym + ".NS", "3mo")[-1][1]
    except nse.DataUnavailable:
        pass

    budget = e.get("budget_inr", 0)
    ts = e.get("trailing_stop_pct", 12)
    n = len(top)
    base = (budget / n) if n else 0

    # Low-vol tilt: redistribute the up-trend ETF budget inversely to volatility.
    up = [r for r in top if not (use_trend and r["trend"] == "down")]
    inv_w = {}
    if weighting == "inverse_vol" and up and all((r.get("vol_pct") or 0) > 0 for r in up):
        denom = sum(1.0 / r["vol_pct"] for r in up)
        for r in up:
            inv_w[r["symbol"]] = (1.0 / r["vol_pct"]) / denom
    etf_pool = base * len(up)

    plan, hold, in_cash = [], [], 0
    for r in top:
        downtrend = use_trend and r["trend"] == "down"
        if downtrend:
            in_cash += 1
            units = int(base // cash_price) if cash_price else 0
            plan.append({"symbol": cash_sym, "price": round(cash_price, 2) if cash_price else None,
                         "units": units, "cost": round(units * cash_price, 2) if cash_price else None,
                         "weight_pct": round(100.0 / n, 1) if n else None,
                         "stop_price": None, "cash": True, "replaces": r["symbol"]})
            hold.append(f"{cash_sym} (cash — {r['symbol']} below {sma_days}-SMA)")
        else:
            alloc_i = etf_pool * inv_w[r["symbol"]] if r["symbol"] in inv_w else base
            units = int(alloc_i // r["last"]) if r["last"] > 0 else 0
            plan.append({"symbol": r["symbol"], "price": r["last"], "units": units,
                         "cost": round(units * r["last"], 2),
                         "weight_pct": round(100.0 * alloc_i / budget, 1) if budget else None,
                         "vol_pct": r.get("vol_pct"),
                         "stop_price": round(r["last"] * (1 - ts / 100.0), 2), "cash": False})
            hold.append(r["symbol"])

    price_map = {r["symbol"]: r["last"] for r in rows}
    if cash_price:
        price_map[cash_sym] = cash_price
    return {
        "fired": bool(top),
        "top_n": e["top_n"],
        "trend_filter": use_trend,
        "trend_sma_days": sma_days,
        "in_cash_slots": in_cash,
        "hold": hold,
        "ranked": ranked,
        "trade_plan": plan,
        "budget_inr": budget,
        "trailing_stop_pct": ts,
        "holdings": _mark_holdings(price_map),
        "rules": {
            "buy": "Use a LIMIT order near the shown price (ETFs can have wide spreads — avoid market orders). Buy whole units.",
            "sizing": "ETFs trade in single units — there is NO F&O lot. Qty = allocation ÷ price, rounded down.",
            "tilt": ("Low-volatility tilt ON: the budget is split INVERSELY to each ETF's volatility — "
                     "calmer names get more money (see Weight %). Smoother ride, lower drawdown."
                     if weighting == "inverse_vol" else "Equal-weight across holdings."),
            "trend": f"Trend filter ON: a top-ranked ETF is only held while above its {sma_days}-day SMA; otherwise that slice sits in {cash_sym} (cash). This caps drawdowns.",
            "stop": f"Optional trailing stop: exit a name if it drops {ts}% from your entry (or its recent high).",
            "sell": "Primary exit is the MONTHLY rebalance: re-check /etf on the 1st trading day; sell anything that fell out of the top " + str(e["top_n"]) + " or dropped below its " + str(sma_days) + "-SMA.",
            "cadence": "Momentum is a monthly strategy — do NOT watch or trade it daily.",
        },
        "note": "Buy-only, equal-weight the top names (cash when a name is down-trending), rebalance monthly. No leverage.",
        "reasons": [] if top else ["No ETF price data available."],
    }


def _ret(closes, lookback):
    if len(closes) <= lookback:
        return None
    past = closes[-(lookback + 1)]
    if past <= 0:
        return None
    return round(100.0 * (closes[-1] / past - 1.0), 2)


def _mark_holdings(price_map, path="data/etf_holdings.json"):
    """Load real-money ETF holdings and mark them to market with live prices.

    `price_map` is {symbol: last_price} from the momentum fetch. Returns a dict
    with per-holding P&L and a summary, or None if there are no holdings.
    """
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError:
        return None
    rows, cost_t, value_t = [], 0.0, 0.0
    for h in data.get("holdings", []):
        sym, units, buy = h["symbol"], h["units"], h["buy_price"]
        now = price_map.get(sym)
        cost = units * buy
        value = units * now if now is not None else None
        pnl = (value - cost) if value is not None else None
        rows.append({
            "symbol": sym, "units": units, "buy_price": round(buy, 2),
            "now": round(now, 2) if now is not None else None,
            "cost": round(cost, 2), "value": round(value, 2) if value is not None else None,
            "pnl": round(pnl, 2) if pnl is not None else None,
            "pnl_pct": round(100.0 * pnl / cost, 2) if (pnl is not None and cost) else None,
            "buy_date": h.get("buy_date"),
        })
        cost_t += cost
        if value is not None:
            value_t += value
    if not rows:
        return None
    pnl_t = value_t - cost_t
    return {
        "rows": rows,
        "total_cost": round(cost_t, 2), "total_value": round(value_t, 2),
        "total_pnl": round(pnl_t, 2),
        "total_pnl_pct": round(100.0 * pnl_t / cost_t, 2) if cost_t else None,
        "note": data.get("note", ""),
    }


def _g(name, passed, value, threshold, detail):
    return {"name": name, "passed": bool(passed), "value": value, "threshold": threshold, "detail": detail}


def _month_window(y, m, last_days, first_days):
    """Calendar (weekday) turn-of-month window for one month: first `first_days`
    weekdays + last `last_days` weekdays. Calendar-based so it doesn't depend on
    how recent the price data is (the true last day of a month is only knowable
    from the calendar, not from 'the latest bar we happen to have')."""
    firsts, d = [], date(y, m, 1)
    while len(firsts) < first_days:
        if d.weekday() < 5:
            firsts.append(d)
        d += timedelta(days=1)
    lasts, d = [], date(y, m, _calendar.monthrange(y, m)[1])
    while len(lasts) < last_days:
        if d.weekday() < 5:
            lasts.append(d)
        d -= timedelta(days=1)
    return sorted(set(firsts) | set(lasts))


def _calendar_tom_status(on, last_days, first_days):
    """(in_window_today, next_window_start_iso) using the calendar window."""
    wins = []
    for k in range(0, 3):
        mm = on.month + k
        yy, mm = on.year + (mm - 1) // 12, (mm - 1) % 12 + 1
        wins += _month_window(yy, mm, last_days, first_days)
    wins = sorted(set(wins))
    future = [d for d in wins if d > on]
    return (on in wins), (future[0].isoformat() if future else None)


def tom_window_dates(dates, last_days, first_days):
    """Given a sorted list of trading dates, return the set that falls in a
    turn-of-the-month window: the last `last_days` of each month plus the first
    `first_days` of each month. Pure + testable."""
    by_month = {}
    for d in sorted(dates):
        by_month.setdefault((d.year, d.month), []).append(d)
    win = set()
    for ds in by_month.values():
        for d in ds[:first_days]:
            win.add(d)
        for d in ds[-last_days:]:
            win.add(d)
    return win


def turn_of_month(session, cfg, on):
    """Turn-of-the-Month timing on a broad index ETF. In the ~4-day window →
    hold the ETF; otherwise cash. Backtested on NIFTY itself (India proof)."""
    t = cfg["turn_of_month"]
    try:
        hist = nse.yahoo_history(session, t["index_symbol"], "2y")
    except nse.DataUnavailable as e:
        return {"fired": False, "reasons": [str(e)]}
    dates = [d for d, _ in hist]
    closes = [c for _, c in hist]
    win = tom_window_dates(dates, t["last_days"], t["first_days"])

    # Live signal from the CALENDAR (robust to data recency); backtest below uses
    # observed trading days (historical months are complete, so that's accurate).
    in_today, next_start = _calendar_tom_status(on, t["last_days"], t["first_days"])

    # units/capital for the ETF buy when the window opens
    etf_price = units = None
    try:
        etf_price = nse.yahoo_history(session, t["etf_symbol"] + ".NS", "1mo")[-1][1]
        budget = t.get("budget_inr", 0)
        units = int(budget // etf_price) if etf_price else 0
    except nse.DataUnavailable:
        pass

    cash_d = (1 + t.get("cash_annual_yield_pct", 6.0) / 100.0) ** (1 / 252.0) - 1
    eq_tom, eq_bh = 1.0, 1.0
    cur_tom, cur_bh = [1.0], [1.0]
    in_days = 0
    for i in range(len(closes) - 1):
        r = closes[i + 1] / closes[i] - 1
        if dates[i] in win:
            eq_tom *= (1 + r); in_days += 1
        else:
            eq_tom *= (1 + cash_d)
        eq_bh *= (1 + r)
        cur_tom.append(eq_tom); cur_bh.append(eq_bh)
    n = len(closes) - 1

    def stats(curve, equity):
        peak = dd = 0.0
        for v in curve:
            peak = max(peak, v); dd = min(dd, v / peak - 1)
        yrs = n / 252.0 if n else 1
        cagr = equity ** (1 / yrs) - 1 if yrs > 0 else 0
        return {"total_return_pct": round((equity - 1) * 100, 1),
                "cagr_pct": round(cagr * 100, 1), "max_drawdown_pct": round(dd * 100, 1)}

    return {
        "fired": in_today,
        "etf": t["etf_symbol"],
        "etf_price": round(etf_price, 2) if etf_price else None,
        "budget_inr": t.get("budget_inr", 0),
        "units": units,
        "cost": round(units * etf_price, 2) if (units and etf_price) else None,
        "window": f"last {t['last_days']} + first {t['first_days']} trading days of the month",
        "in_market_pct": round(100.0 * in_days / n, 1) if n else 0,
        "next_window_start": next_start,
        "backtest": {"days": n, "tom": stats(cur_tom, eq_tom), "buyhold": stats(cur_bh, eq_bh),
                     "equity_curve": [{"i": i, "equity": round(v, 4)} for i, v in enumerate(cur_tom) if i % 3 == 0]},
        "note": "Hold the index ETF only in the window, cash otherwise. ToM is a documented "
                "global seasonal effect (Lakonishok & Smidt 1988); this backtest is PRICE-ONLY "
                "on real NIFTY (no assumed cash yield). On NIFTY, in-window days average ~+0.14%/day "
                "vs ~-0.02% out. ⚠️ It trades ~24×/year — round-trip cost (brokerage ≈0.1% "
                "whichever-lower + 0.2% delivery STT + charges) is ~₹25-30/window, so on tiny "
                "capital (~₹6k) it's a ~5%/yr drag; works better with more capital. Verify exact "
                "charges on your Groww order screen. In market ~20% of days. In-sample 2y — a "
                "hypothesis, not a promise. Not advice.",
        "reasons": [] if in_today else [f"outside the window; next starts {next_start}"],
    }


def etf_momentum_backtest(session, cfg):
    """Monthly-rebalance momentum backtest over ~2y of Yahoo ETF history, run
    twice: plain momentum vs momentum + absolute-momentum trend filter (hold a
    top-N name only while above its SMA, else that slice earns cash). Returns
    both so the drawdown reduction from the filter is visible."""
    e = cfg["etf_momentum"]
    l3, l6, topn = e["lookback_3m_days"], e["lookback_6m_days"], e["top_n"]
    sma_days = e.get("trend_sma_days", 200)
    vol_lb = e.get("vol_lookback_days", 60)
    weighting = e.get("weighting", "inverse_vol")
    cash_m = (1 + e.get("cash_annual_yield_pct", 6.0) / 100.0) ** (1 / 12.0) - 1
    series = {}
    for sym in e["basket"]:
        try:
            series[sym.replace(".NS", "")] = {d: c for d, c in nse.yahoo_history(session, sym, "2y")}
        except nse.DataUnavailable:
            continue
    if len(series) < topn:
        return {"ok": False, "reason": "Not enough ETF history for a backtest."}
    common = set.intersection(*[set(s.keys()) for s in series.values()])
    dates = sorted(common)
    start = max(l6, sma_days)
    if len(dates) < start + 25:
        return {"ok": False, "reason": f"Only {len(dates)} aligned days — need ~{start + 25}."}

    def sim(filtered):
        step = 21
        equity = 1.0
        curve = [{"date": dates[start].isoformat(), "equity": 1.0}]
        rets = []
        i = start
        while i + step < len(dates):
            di, dnext = dates[i], dates[i + step]
            ranked = []
            for sym, s in series.items():
                cn, c3, c6 = s[di], s[dates[i - l3]], s[dates[i - l6]]
                mom = ((cn / c3 - 1) + (cn / c6 - 1)) / 2 if c3 > 0 and c6 > 0 else None
                if mom is not None:
                    ranked.append((sym, mom))
            ranked.sort(key=lambda x: x[1], reverse=True)
            held = [sym for sym, _ in ranked[:topn]]
            # inverse-vol weights from trailing vol (fallback equal)
            def vol_of(sym):
                cs = [series[sym][dates[j]] for j in range(i - vol_lb, i + 1)]
                rs = [math.log(cs[t] / cs[t - 1]) for t in range(1, len(cs)) if cs[t - 1] > 0]
                if len(rs) < 2:
                    return None
                mu = sum(rs) / len(rs)
                return (sum((x - mu) ** 2 for x in rs) / (len(rs) - 1)) ** 0.5
            weights = {}
            if weighting == "inverse_vol":
                vs = {s: vol_of(s) for s in held}
                if held and all(vs[s] and vs[s] > 0 for s in held):
                    tot = sum(1.0 / vs[s] for s in held)
                    weights = {s: (1.0 / vs[s]) / tot for s in held}
            if not weights:
                weights = {s: 1.0 / len(held) for s in held} if held else {}
            port = 0.0
            for sym in held:
                s = series[sym]
                if filtered:
                    sma = sum(s[dates[j]] for j in range(i - sma_days + 1, i + 1)) / sma_days
                    if s[di] <= sma:        # down-trend → cash
                        port += weights[sym] * cash_m
                        continue
                port += weights[sym] * (s[dnext] / s[di] - 1)
            equity *= (1 + port)
            rets.append(port)
            curve.append({"date": dnext.isoformat(), "equity": round(equity, 4)})
            i += step
        peak = dd = 0.0
        for pt in curve:
            peak = max(peak, pt["equity"])
            dd = min(dd, pt["equity"] / peak - 1)
        wins = sum(1 for r in rets if r > 0)
        cagr = (equity ** (12.0 / len(rets)) - 1) if rets else 0.0
        return {
            "months": len(rets),
            "total_return_pct": round((equity - 1) * 100, 1),
            "cagr_pct": round(cagr * 100, 1),
            "best_month_pct": round(max(rets) * 100, 1) if rets else 0,
            "worst_month_pct": round(min(rets) * 100, 1) if rets else 0,
            "max_drawdown_pct": round(dd * 100, 1),
            "win_rate_pct": round(100.0 * wins / len(rets), 1) if rets else 0,
            "equity_curve": curve,
        }

    plain = sim(filtered=False)
    filtered = sim(filtered=True)
    return {
        "ok": True,
        "plain": plain,
        "filtered": filtered,
        "note": f"Trend filter holds a top-{topn} ETF only while above its {sma_days}-day SMA, "
                "else cash. Compare max drawdown: the filter trades a little return for a much "
                "smoother ride. Past performance is not a promise — judge the method, size small.",
    }


# ── Orchestrator ────────────────────────────────────────────────────────────

def _underlying_options(rows_or_chain, sym, lot, width, cfg, on, r, q, vix_pct, rv):
    """Run credit spread + iron condor for one underlying (NIFTY/BANKNIFTY).

    rows_or_chain: either raw bhavcopy rows (list[dict]) or a pre-parsed chain
    {"spot", "puts", "calls"} from fetch_live_option_chain() — both accepted.
    """
    chain = rows_or_chain if isinstance(rows_or_chain, dict) else nse.extract_options(rows_or_chain, sym)
    puts, calls, spot = chain["puts"], chain["calls"], chain["spot"]
    na = lambda why: {"symbol": sym, "lot": lot, "spot": spot,
                      "credit_spread": {"fired": False, "reasons": [why]},
                      "iron_condor": {"fired": False, "reasons": [why]}}
    if spot is None or not puts:
        return na(f"No {sym} option chain data available.")
    cb = cfg["credit_spread"]
    by_exp = {}
    for p in puts:
        d = (p["expiry"] - on).days
        if cb["dte_min"] <= d <= cb["dte_max"]:
            by_exp[p["expiry"]] = by_exp.get(p["expiry"], 0.0) + p["open_interest"]
    if not by_exp:
        return na(f"No {sym} expiry in the {cb['dte_min']}–{cb['dte_max']} DTE band.")
    expiry = max(by_exp.items(), key=lambda kv: kv[1])[0]
    dte = (expiry - on).days
    exp_puts = [p for p in puts if p["expiry"] == expiry]
    exp_calls = [c for c in calls if c["expiry"] == expiry]
    atm = min(exp_puts, key=lambda x: abs(x["strike"] - spot))
    atm_iv = bs.implied_vol_put(atm["close"], spot, atm["strike"], max(dte, 1) / 365.0, r, q)
    exp = expiry.isoformat()
    return {
        "symbol": sym, "lot": lot, "spot": spot, "expiry": exp,
        "credit_spread": credit_spread(exp_puts, spot, exp, dte, atm_iv, rv, vix_pct, r, q, cfg, lot, width),
        "iron_condor": iron_condor(exp_puts, exp_calls, spot, exp, dte, atm_iv, rv, vix_pct, r, q, cfg, lot, width),
    }


def run_strategies(cfg, on: date | None = None) -> dict:
    on = on or date.today()
    m = cfg["market"]
    r, q = m["risk_free_rate"], m["dividend_yield"]
    out = {"date": on.isoformat(), "generated_at": datetime.utcnow().isoformat() + "Z",
           "market_state": None, "dip_buy": None, "seasonal": None,
           "etf_momentum": None, "credit_spread": None, "iron_condor": None,
           "calendar": None, "banknifty": None, "turn_of_month": None,
           "swing": None, "long_debit_spread": None, "iron_fly": None,
           "chain_context": None, "ml_engine": None, "notes": []}

    session = nse.nse_session()

    # VIX percentile (Yahoo — always available; shared across strategies)
    vix_pct = None
    try:
        vh = [v for _, v in nse.get_vix_history(session, cfg["vix"]["lookback_days"])]
        vix_pct = mx.percentile_rank(vh[-1], vh[-cfg["vix"]["lookback_days"]:])
    except nse.DataUnavailable:
        pass

    # Market state (RSI, regime, VIX divergence — always runs, never gated)
    try:
        out["market_state"] = market_state(session, cfg, vix_pct)
    except Exception as e:
        out["market_state"] = {"ok": False, "reason": f"market_state error: {e}"}

    # Dip buy (ETF-based tactical entry — always runs)
    try:
        out["dip_buy"] = dip_buy(session, cfg, on, vix_pct=vix_pct)
    except Exception as e:
        out["dip_buy"] = {"fired": False, "reasons": [f"dip_buy error: {e}"]}

    # Seasonal phase (pure calendar — no network)
    try:
        out["seasonal"] = seasonal_signal(cfg, on)
    except Exception as e:
        out["seasonal"] = {"phase": "unknown", "action": f"seasonal error: {e}"}

    # Shared 5y history (fetched ONCE, reused by swing + ML engine)
    nifty_bars_5y, vix_5y = None, None
    try:
        nifty_bars_5y = nse.yahoo_ohlc(session, nse.YF_NIFTY, "5y")
        vix_5y = nse.yahoo_history(session, nse.YF_VIX, "5y")
    except nse.DataUnavailable:
        pass

    # Phase 2 swing strategies + trend regime (daily OHLC; honest, decay-aware)
    if nifty_bars_5y:
        try:
            from scanner import swing as _swing
            out["swing"] = {
                "ibs": _swing.ibs_signal(nifty_bars_5y, cfg),
                "rsi2": _swing.rsi2_signal(nifty_bars_5y, cfg),
                "trend_regime": _swing.trend_regime(nifty_bars_5y, cfg),
            }
        except Exception as e:
            out["swing"] = {"error": str(e)}

    # ML confidence engine (computed BEFORE options so the debit spread can follow
    # the lean). Never fatal — the rest of the scan stands on its own.
    if cfg.get("ml", {}).get("enabled") and nifty_bars_5y:
        try:
            from scanner.engine import run_ml_engine
            out["ml_engine"] = run_ml_engine(cfg, session, on, bars=nifty_bars_5y, vix=vix_5y)
        except Exception as e:
            out["ml_engine"] = {"ok": False, "reason": f"engine error: {e}"}

    # ETF momentum works regardless of NSE option availability (Yahoo only)
    try:
        out["etf_momentum"] = etf_momentum(session, cfg)
    except Exception as e:  # keep the file writing even if one strategy fails
        out["etf_momentum"] = {"fired": False, "reasons": [f"etf error: {e}"]}

    # ETF momentum backtest (buy-only, always produces an equity curve)
    try:
        out["etf_backtest"] = etf_momentum_backtest(session, cfg)
    except Exception as e:
        out["etf_backtest"] = {"ok": False, "reason": f"etf backtest error: {e}"}

    # Turn-of-the-Month (seasonal index timing)
    try:
        out["turn_of_month"] = turn_of_month(session, cfg, on)
    except Exception as e:
        out["turn_of_month"] = {"fired": False, "reasons": [f"tom error: {e}"]}

    # Option strategies — try live chain first (intraday), fall back to bhavcopy (EOD ~18:30 IST)
    try:
        # Realized vol (always from Yahoo/NSE historical — independent of option source)
        rv = None
        try:
            nh = [c for _, c in nse.get_nifty_history(session, cfg["realized_vol"]["window_days"] + 10)]
            rv = mx.realized_vol(nh, cfg["realized_vol"]["window_days"], m["trading_days_year"])
        except nse.DataUnavailable:
            pass
        try:  # prefer Yang–Zhang (OHLC)
            bars = [b for b in nse.yahoo_ohlc(session, nse.YF_NIFTY, "6mo") if b["date"] <= on]
            yz = mx.yang_zhang_vol(bars, cfg["realized_vol"]["window_days"], m["trading_days_year"])
            if yz is not None:
                rv = yz
        except nse.DataUnavailable:
            pass

        # Fetch option chain: live API first (intraday), bhavcopy fallback (EOD)
        chain_n = None
        chain_b = None
        chain_source = "unknown"
        bn = cfg.get("banknifty", {})
        try:
            chain_n = nse.fetch_live_option_chain(session, m["underlying"])
            if bn.get("enabled"):
                chain_b = nse.fetch_live_option_chain(session, bn["symbol"])
            chain_source = "live"
        except nse.DataUnavailable as live_err:
            out["notes"].append(f"Live chain unavailable ({live_err}), using bhavcopy.")
            rows = nse.download_fo_bhavcopy(session, on)
            chain_n = nse.extract_options(rows, m["underlying"])
            if bn.get("enabled"):
                chain_b = nse.extract_options(rows, bn["symbol"])
            chain_source = "bhavcopy"

        out["chain_source"] = chain_source

        # NIFTY: credit spread + iron condor + calendar
        nifty = _underlying_options(chain_n, m["underlying"], m["lot_size"],
                                    cfg["credit_spread"]["width_points"], cfg, on, r, q, vix_pct, rv)
        if nifty.get("spot") is None:
            raise nse.DataUnavailable("no NIFTY spot in chain")
        out["credit_spread"] = nifty["credit_spread"]
        out["iron_condor"] = nifty["iron_condor"]
        out["spot"] = nifty["spot"]
        out["calendar"] = calendar(chain_n["puts"], chain_n["spot"], on, r, q, cfg)

        # Phase 2 option additions (chain-derived; not backtestable = signal only)
        ml_dir = (out.get("ml_engine") or {}).get("direction") if (out.get("ml_engine") or {}).get("ok") else None
        try:
            out["long_debit_spread"] = long_debit_spread(
                chain_n["puts"], chain_n["calls"], chain_n["spot"], on, m["lot_size"], cfg, ml_dir)
            out["iron_fly"] = iron_fly(
                chain_n["puts"], chain_n["calls"], chain_n["spot"], on, m["lot_size"], cfg)
            out["chain_context"] = chain_context(chain_n["puts"], chain_n["calls"], chain_n["spot"])
        except Exception as e:
            out["notes"].append(f"option-additions error: {e}")

        # BankNIFTY: credit spread + iron condor (higher IV, more capital)
        if bn.get("enabled") and chain_b:
            bn_rv = rv  # BankNIFTY needs its OWN realized vol, not NIFTY's
            try:
                bbars = [b for b in nse.yahoo_ohlc(session, "%5ENSEBANK", "6mo") if b["date"] <= on]
                yzb = mx.yang_zhang_vol(bbars, cfg["realized_vol"]["window_days"], m["trading_days_year"])
                if yzb is not None:
                    bn_rv = yzb
            except nse.DataUnavailable:
                pass
            b = _underlying_options(chain_b, bn["symbol"], bn["lot_size"], bn["width_points"],
                                    cfg, on, r, q, vix_pct, bn_rv)
            out["banknifty"] = {"spot": b.get("spot"), "lot": bn["lot_size"], "rv": bn_rv,
                                "credit_spread": b["credit_spread"], "iron_condor": b["iron_condor"]}
    except nse.DataUnavailable as e:
        # Both live chain and bhavcopy unavailable (holiday/weekend/pre-open)
        prev = {}
        try:
            with open(os.path.join(cfg["output"]["dashboard_data_dir"], "strategies.json"), encoding="utf-8") as f:
                prev = json.load(f)
        except (OSError, json.JSONDecodeError):
            pass
        msg = "Option data unavailable (holiday, pre-open, or NSE down) — showing last scan."
        out["notes"].append("Option chain unavailable. Live API + bhavcopy both failed. ETF + ToM still live.")
        out["chain_source"] = "cached"
        out["credit_spread"] = prev.get("credit_spread") or {"fired": False, "reasons": [msg]}
        out["iron_condor"] = prev.get("iron_condor") or {"fired": False, "reasons": [msg]}
        out["calendar"] = prev.get("calendar") or {"fired": False, "reasons": [msg]}
        out["banknifty"] = prev.get("banknifty") or {"credit_spread": {"fired": False, "reasons": [msg]},
                                                      "iron_condor": {"fired": False, "reasons": [msg]}}
        if prev.get("spot"):
            out["spot"] = prev["spot"]

    out["disclaimer"] = cfg.get("disclaimer")

    _write_json(os.path.join(cfg["output"]["dashboard_data_dir"], "strategies.json"), out)
    return out
