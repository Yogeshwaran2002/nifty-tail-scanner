"""Telegram push alerts.

Push-only: the daily GitHub Action POSTs to the Bot API's sendMessage — no
server, no polling, fully free. Interactive commands (/today, /why, /journal)
need a running host and come in a later phase.

Credentials come from env (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID), set as GitHub
Secrets. If unset, messages print to stdout so the scan still works end-to-end.
"""

from __future__ import annotations

import os
import requests

API = "https://api.telegram.org/bot{token}/sendMessage"


def send(text: str) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("[telegram] not configured — message below:\n" + text)
        return False
    try:
        r = requests.post(
            API.format(token=token),
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                  "disable_web_page_preview": True},
            timeout=20,
        )
        if r.status_code != 200:
            print(f"[telegram] send failed HTTP {r.status_code}: {r.text[:200]}")
            return False
        return True
    except requests.RequestException as e:
        print(f"[telegram] send error: {e}")
        return False


def _fmt(x, nd=2, suffix=""):
    return "n/a" if x is None else f"{x:.{nd}f}{suffix}"


def format_playbook(sig: dict, st: dict | None) -> str:
    """Full daily playbook. Leads with an ACTION banner when any strategy is live,
    and spells out buy/sell, capital, and risk (max loss) on each ACT line."""
    st = st or {}
    cs, ic, cal = st.get("credit_spread") or {}, st.get("iron_condor") or {}, st.get("calendar") or {}
    tom = st.get("turn_of_month") or {}
    bn = st.get("banknifty") or {}
    bcs, bic = bn.get("credit_spread") or {}, bn.get("iron_condor") or {}
    ms = st.get("market_state") or {}
    db = st.get("dip_buy") or {}
    acts = sum(1 for f in [sig.get("fired"), cs.get("fired"), ic.get("fired"), cal.get("fired"),
                           tom.get("fired"), bcs.get("fired"), bic.get("fired"),
                           db.get("fired")] if f)

    L = []
    if acts:
        L.append(f"🔔 <b>ACTION — {acts} setup(s) live</b> · {sig.get('date')}")
    else:
        L.append(f"<b>Playbook — all waiting</b> · {sig.get('date')}")
    L.append(f"Spot {_fmt(sig.get('spot') or ms.get('curr'), 0)} | VIX {_fmt(sig.get('vix'))} "
             f"(pctile {_fmt(sig.get('vix_percentile') or ms.get('vix_pct'), 0)}) | RV {_fmt((sig.get('realized_vol') or 0) * 100, 1)}%")

    # Market state (always shown — regime + action)
    if ms.get("ok"):
        regime_icon = {"overbought": "🔴", "uptrend": "🟢", "neutral": "🟡",
                       "downtrend": "🟠", "oversold": "🟣"}.get(ms.get("regime", ""), "⚪")
        L.append(f"\n{regime_icon} <b>Market</b> RSI14={_fmt(ms.get('rsi14'), 1)} "
                 f"({ms.get('regime', '?').upper()}) | "
                 f"SMA50={_fmt(ms.get('sma50'), 0)} ({'above ✓' if ms.get('above_sma50') else 'below ✗'})")
        L.append(f"   {ms.get('action', '')}")
        if ms.get("vix_divergence"):
            L.append(f"   ⚠️ VIX DIVERGENCE: market near ATH but VIX at {_fmt(ms.get('vix_pct'), 0)}th pctile "
                     f"— institutions hedging. Set a 5% trailing stop.")

    # Seasonal phase
    ss = st.get("seasonal") or {}
    if ss.get("phase"):
        s_icon = {"Q2_POWER": "🌱", "Q4_RECOVERY": "🍂", "Q1_DANGER": "❄️",
                  "PRE_Q1_WARNING": "⚠️", "SEPTEMBER_WEAKNESS": "🍃", "NEUTRAL": "☀️"}.get(ss["phase"], "📅")
        win_str = f"{ss.get('historical_wins','?')}/{ss.get('historical_total','?')} wins" if ss.get("historical_total") else ""
        avg_str = f"avg {ss.get('avg_monthly_return_pct', 0):+.1f}%/mo" if ss.get("avg_monthly_return_pct") is not None else ""
        L.append(f"\n{s_icon} <b>Seasonal — {ss.get('month_name','')} [{ss.get('phase','').replace('_',' ')}]</b> "
                 f"{win_str} · {avg_str}")
        L.append(f"   {ss.get('action','')}")
        if ss.get("upcoming"):
            L.append(f"   Next: {ss.get('upcoming')}")

    # AI engine (ML confidence lean)
    me = st.get("ml_engine") or {}
    if me.get("ok"):
        bt = me.get("backtest") or {}
        acc = bt.get("accuracy")
        acc_str = f"{acc*100:.0f}%" if acc is not None else "n/a"
        L.append(f"\n🤖 <b>AI lean — {me.get('direction','?').upper()} {me.get('lean_pct','?')}%</b> "
                 f"({me.get('confidence','?')} conf) · backtest acc {acc_str} / Brier {_fmt(bt.get('brier'), 3)}")
        L.append(f"   {me.get('verdict','')}")

    # Phase 2: trend regime + RSI-2 swing + debit spread (concise, guarded)
    sw = st.get("swing") or {}
    tr = sw.get("trend_regime") or {}
    if tr.get("regime") and tr.get("regime") != "unknown":
        first_clause = (tr.get("action", "").split("—")[0]).strip()
        L.append(f"📈 <b>Trend {tr.get('regime','').replace('_',' ')}</b> ADX {_fmt(tr.get('adx'), 0)} · {first_clause}")
    r2 = sw.get("rsi2") or {}
    if r2.get("fired"):
        L.append(f"🟢 <b>RSI-2 swing — BUY</b> {r2.get('action','')}")
    lds = st.get("long_debit_spread") or {}
    if lds.get("fired") and lds.get("feasible") and lds.get("chosen"):
        c = lds["chosen"]
        L.append(f"🎯 <b>Debit spread</b> {c.get('kind','')} {c.get('long_strike','?'):.0f}/{c.get('short_strike','?'):.0f} "
                 f"· cost=maxloss ₹{_fmt(c.get('cost_debit'), 0)} · R:R {c.get('rr','?')}")
    L.append("")

    # Tail-risk (buy)
    if sig.get("fired") and sig.get("candidates"):
        c = sig["candidates"][0]
        L.append(f"🟢 <b>Tail-risk — BUY</b> {c['strike']:.0f} PE {c['expiry']}\n"
                 f"   ≈ ₹{_fmt(c['premium'])}/unit · capital ₹{_fmt(c.get('cost_per_lot'), 0)}/lot · "
                 f"risk = premium paid (max loss ₹{_fmt(c.get('cost_per_lot'), 0)})\n"
                 f"   exit: 3× / VIX spike / ~2wk before expiry")
    else:
        L.append("⚪ Tail-risk: wait")

    def sell_line(name, b):
        if not b:
            return f"⚪ {name}: n/a"
        if not b.get("fired"):
            return f"⚪ {name}: wait"
        if b.get("short_put") and b.get("short_call"):   # iron condor
            legs = f"shorts {b['short_put']:.0f}P / {b['short_call']:.0f}C"
        else:                                             # credit spread
            legs = f"SELL {b['short_strike']:.0f}/buy {b['long_strike']:.0f} PE"
        return (f"🟢 <b>{name} — SELL</b> {legs}\n"
                f"   credit ₹{_fmt(b.get('max_profit'), 0)} · <b>risk (max loss) ₹{_fmt(b.get('max_loss'), 0)}</b> · "
                f"PoP {_fmt(b.get('prob_profit_pct'), 0)}%\n"
                f"   exit: buy back ~50% of credit; never into expiry")

    L.append(sell_line("Credit spread", cs))
    L.append(sell_line("Iron condor", ic))
    if cal.get("fired"):
        L.append(f"🟢 <b>Calendar — SELL</b> {cal.get('atm_strike', 0):.0f} PE {cal.get('front_expiry', '')} / BUY {cal.get('next_expiry', '')}\n"
                 f"   debit ≈ ₹{_fmt(cal.get('est_debit_per_lot'), 0)} · spread {_fmt(cal.get('term_spread_pts'), 1)} vol pts\n"
                 f"   exit: close ~1 week before {cal.get('front_expiry', '')} expiry")
    else:
        L.append(f"⚪ Calendar: wait (spread {_fmt(cal.get('term_spread_pts'), 1)} of {_fmt(cal.get('threshold_pts'), 1)} needed · front {cal.get('front_dte', '?')}d)")

    # Dip Buy
    if db.get("fired"):
        trigger = db.get("trigger", "")
        if trigger == "high_conviction":
            why = f"HIGH CONVICTION: RSI {_fmt(db.get('rsi14'), 1)} + VIX {_fmt(db.get('vix_pct'), 0)}th pctile (fear zone)"
            L.append(f"🔴 <b>Dip Buy — HIGH CONVICTION BUY</b> {db.get('units')} {db.get('etf_symbol')} ≈ ₹{_fmt(db.get('cost'), 0)}\n"
                     f"   {why}\n"
                     f"   75% win rate · avg +8%/60d on this signal · exit +3-5% recovery or 20 days")
        elif trigger == "rsi_oversold":
            why = f"RSI14 {_fmt(db.get('rsi14'), 1)} (oversold < 35)"
            L.append(f"🟢 <b>Dip Buy — BUY</b> {db.get('units')} {db.get('etf_symbol')} ≈ ₹{_fmt(db.get('cost'), 0)}\n"
                     f"   trigger: {why}\n"
                     f"   exit when NIFTY recovers entry +3% or after 15 trading days")
        else:
            why = f"dip {_fmt(db.get('drop_pct'), 1)}% from {_fmt(db.get('high_nd'), 0)} high"
            L.append(f"🟢 <b>Dip Buy — BUY</b> {db.get('units')} {db.get('etf_symbol')} ≈ ₹{_fmt(db.get('cost'), 0)}\n"
                     f"   trigger: {why} | RSI {_fmt(db.get('rsi14'), 1)}\n"
                     f"   exit when NIFTY recovers entry +3% or after 15 trading days")
    else:
        L.append(f"⚪ Dip Buy: no dip (NIFTY {_fmt(db.get('drop_pct'), 1)}% from {_fmt(db.get('high_nd'), 0)} high · RSI {db.get('rsi14')})")

    # ETF momentum (always a standing hold)
    e = st.get("etf_momentum") or {}
    if e.get("trade_plan"):
        holds = ", ".join(f"{p['symbol']} {_fmt(p.get('weight_pct'), 0)}%" for p in e["trade_plan"])
        L.append(f"🟢 <b>ETF momentum — HOLD</b> {holds}\n"
                 f"   risk control: −{e.get('trailing_stop_pct', 12)}% trailing stop · rebalance monthly")

    # Turn-of-the-Month
    if tom.get("backtest"):
        if tom.get("fired"):
            L.append(f"🟢 <b>Turn-of-Month — BUY</b> {tom.get('units')} {tom.get('etf')} ≈ ₹{_fmt(tom.get('cost'), 0)}\n"
                     f"   capital ₹{_fmt(tom.get('budget_inr'), 0)} · sell after first ~3 trading days of next month")
        else:
            L.append(f"⚪ Turn-of-Month: cash (next window {tom.get('next_window_start')})")

    # BankNIFTY
    if bic or bcs:
        if bic.get("fired"):
            L.append(f"🟢 <b>BankNIFTY condor — SELL</b> shorts {bic['short_put']:.0f}P/{bic['short_call']:.0f}C\n"
                     f"   credit ₹{_fmt(bic.get('max_profit'), 0)} · <b>risk ₹{_fmt(bic.get('max_loss'), 0)}</b> · PoP {_fmt(bic.get('prob_profit_pct'), 0)}%")
        elif bcs.get("fired"):
            L.append(f"🟢 <b>BankNIFTY credit — SELL</b> {bcs['short_strike']:.0f}/buy {bcs['long_strike']:.0f} PE\n"
                     f"   credit ₹{_fmt(bcs.get('max_profit'), 0)} · <b>risk ₹{_fmt(bcs.get('max_loss'), 0)}</b>")
        else:
            L.append("⚪ BankNIFTY: wait")

    h = e.get("holdings") or {}
    if h.get("rows"):
        L.append(f"\n<b>Your ETF holdings</b>: invested ₹{_fmt(h.get('total_cost'), 0)} → "
                 f"₹{_fmt(h.get('total_value'), 0)} ({_fmt(h.get('total_pnl'), 0)} / {_fmt(h.get('total_pnl_pct'), 1)}%)")

    L.append("\n⚠️ EOD data, no live spread — check Groww before any order.")
    L.append("<i>Educational only. Not advice. Risk = defined max loss shown.</i>")
    return "\n".join(L)


def strategy_signature(sig: dict, st: dict | None) -> str:
    """A compact signature of which strategies are ACT today — the push fires
    when this changes (new setup goes live), plus once per new date."""
    st = st or {}
    fired = []
    if sig.get("fired"):
        fired.append("tail")
    ss = st.get("seasonal") or {}
    if ss.get("strength") in ("REDUCE", "ADD"):
        fired.append(f"seasonal_{ss['strength'].lower()}")
    for k in ("credit_spread", "iron_condor", "calendar", "turn_of_month", "dip_buy"):
        if (st.get(k) or {}).get("fired"):
            fired.append(k)
    bn = st.get("banknifty") or {}
    if (bn.get("credit_spread") or {}).get("fired"):
        fired.append("bn_credit")
    if (bn.get("iron_condor") or {}).get("fired"):
        fired.append("bn_condor")
    return f"{sig.get('date')}|{','.join(sorted(fired))}"


def format_signal(signal: dict) -> str:
    """Build the rich alert body from a scan signal dict."""
    d = signal["date"]
    vix = signal.get("vix")
    vixp = signal.get("vix_percentile")
    lines = [f"<b>NIFTY Tail-Risk Scan — {d}</b>",
             f"Spot {_fmt(signal.get('spot'), 0)}  |  VIX {_fmt(vix)} "
             f"(pctile {_fmt(vixp, 0)})  |  RV {_fmt((signal.get('realized_vol') or 0)*100,1,'%')}"]

    cands = signal.get("candidates", [])
    if signal.get("fired") and cands:
        lines.append(f"\n🟢 <b>{len(cands)} candidate(s) passed all gates</b>")
        for c in cands[:3]:
            lines.append(
                f"\n• {c['strike']:.0f} PE exp {c['expiry']} ({c['dte']}d)"
                f"\n   premium ₹{_fmt(c['premium'])}  cost/lot ₹{_fmt(c['cost_per_lot'],0)}"
                f"\n   IV {_fmt((c['iv'] or 0)*100,1,'%')}  skew {_fmt(c['skew'],1)}pts  "
                f"IV/RV {_fmt(c['iv_rv_ratio'])}"
                f"\n   breakeven {c['breakeven']:.0f} ({c['breakeven_move_pct']:.1f}% move)"
            )
        lines.append("\n⚠️ EOD data has NO live spread. Check the live bid-ask in Groww "
                     "before you click buy.")
    else:
        lines.append("\n⚪ <b>No trade today.</b> Failed gates:")
        for r in signal.get("reasons", [])[:6]:
            lines.append(f"   ✗ {r}")

    exits = signal.get("exit_signals", [])
    if exits:
        lines.append("\n🔴 <b>Exit signals on open paper trades:</b>")
        for e in exits:
            lines.append(f"   • #{e['id']} {e['strike']:.0f}PE → {e['action']}: {e['reason']}")

    b = signal.get("budget", {})
    if b:
        state = "LOCKED" if b.get("locked") else "open"
        lines.append(f"\nPaper budget: ₹{_fmt(b.get('remaining'),0)} left of "
                     f"₹{_fmt(b.get('budget'),0)} ({state})")

    lines.append("\n<i>Educational only. Not advice. Option buyers lose most (SEBI FY26).</i>")
    return "\n".join(lines)
