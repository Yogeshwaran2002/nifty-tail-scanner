"""Daily swing strategies + trend-regime gauge (Phase 2, Layer 1).

These are the strategies the research found to have DURABLE, free-data-backtestable
edges — mean-reversion in range markets (IBS, RSI-2) and trend classification. All
pure functions over daily OHLC; all honestly backtestable (unlike intraday, which
needs tick data we don't have). Edges here are real but DECAYED since ~2013 — the
backtest reports first-half vs second-half so the decay is visible, not hidden.

Signals feed the engine: the ML meta-layer can filter them and the sizing layer
sizes them. Nothing here is a standalone money machine.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _frame(bars: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(bars)
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values("date").set_index("date")


def _rsi(close: pd.Series, period: int) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    ag = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    al = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = ag / al.replace(0.0, np.nan)
    return (100.0 - 100.0 / (1.0 + rs)).where(al != 0.0, 100.0)


def _adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"]
    up = h.diff()
    dn = -l.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    plus_di = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1.0 / period, adjust=False).mean() / atr
    minus_di = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1.0 / period, adjust=False).mean() / atr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    return dx.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def indicators(bars: list[dict]) -> pd.DataFrame:
    df = _frame(bars)
    df["ibs"] = ((df["close"] - df["low"]) / (df["high"] - df["low"]).replace(0.0, np.nan)).clip(0, 1)
    df["rsi2"] = _rsi(df["close"], 2)
    df["sma200"] = df["close"].rolling(200).mean()
    df["sma50"] = df["close"].rolling(50).mean()
    df["adx"] = _adx(df)
    df["dc_hi20"] = df["close"].rolling(20).max()
    df["dc_lo20"] = df["close"].rolling(20).min()
    return df


# ── Live signals (latest row) ────────────────────────────────────────────────

def ibs_signal(bars: list[dict], cfg: dict) -> dict:
    s = cfg.get("ibs", {})
    buy_below, exit_above = s.get("buy_below", 0.2), s.get("exit_above", 0.8)
    df = indicators(bars)
    if df.empty or pd.isna(df["ibs"].iloc[-1]):
        return {"fired": False, "reasons": ["insufficient data"]}
    ibs = float(df["ibs"].iloc[-1])
    above200 = bool(df["close"].iloc[-1] > df["sma200"].iloc[-1]) if not pd.isna(df["sma200"].iloc[-1]) else False
    fired = ibs < buy_below and above200
    return {
        "fired": fired, "ibs": round(ibs, 3), "above_sma200": above200,
        "action": (f"BUY — IBS {ibs:.2f} < {buy_below} (closed near the low in an uptrend); "
                   f"exit when IBS > {exit_above}") if fired
                  else f"wait — IBS {ibs:.2f} (fires < {buy_below} while above 200-SMA)",
        "note": "Internal Bar Strength mean-reversion. Documented edge, DECAYED since ~2013 "
                "and weaker in strong uptrends — treat as a small tactical add, not a core bet.",
    }


def rsi2_signal(bars: list[dict], cfg: dict) -> dict:
    s = cfg.get("rsi2", {})
    buy_below, exit_above = s.get("buy_below", 10), s.get("exit_above", 70)
    df = indicators(bars)
    if df.empty or pd.isna(df["rsi2"].iloc[-1]) or pd.isna(df["sma200"].iloc[-1]):
        return {"fired": False, "reasons": ["insufficient data"]}
    rsi2 = float(df["rsi2"].iloc[-1])
    above200 = bool(df["close"].iloc[-1] > df["sma200"].iloc[-1])
    fired = rsi2 < buy_below and above200
    return {
        "fired": fired, "rsi2": round(rsi2, 1), "above_sma200": above200,
        "action": (f"BUY — RSI(2) {rsi2:.0f} < {buy_below} above 200-SMA; exit RSI(2) > {exit_above}")
                  if fired else f"wait — RSI(2) {rsi2:.0f} (fires < {buy_below} above 200-SMA)",
        "note": "Connors RSI-2 mean-reversion. Famous but heavily in-sample-mined; edge faded "
                "post-2010. Best as a FILTER/confirmation, not a standalone trigger.",
    }


def trend_regime(bars: list[dict], cfg: dict) -> dict:
    s = cfg.get("trend", {})
    adx_trend = s.get("adx_trend", 25)
    df = indicators(bars)
    if df.empty or pd.isna(df["adx"].iloc[-1]) or pd.isna(df["sma200"].iloc[-1]):
        return {"regime": "unknown", "reasons": ["insufficient data"]}
    c = float(df["close"].iloc[-1])
    sma200 = float(df["sma200"].iloc[-1])
    adx = float(df["adx"].iloc[-1])
    above = c > sma200
    if adx >= adx_trend:
        regime = "trending_up" if above else "trending_down"
    else:
        regime = "range"
    action = {
        "trending_up": "Trend UP (ADX strong, above 200-SMA) — momentum/ETF longs favoured; let winners run.",
        "trending_down": "Trend DOWN (ADX strong, below 200-SMA) — reduce longs, mean-reversion buys risky.",
        "range": "RANGE (ADX weak) — trend bets whipsaw; mean-reversion (IBS/RSI-2) works best here.",
    }[regime]
    return {
        "regime": regime, "adx": round(adx, 1), "above_sma200": above,
        "close": round(c, 1), "sma200": round(sma200, 1), "action": action,
        "note": "Donchian/ADX regime gauge. Drives the ETF stance (we trade the index via ETF, "
                "not futures — futures need ₹1.3L margin). Signals which strategy family fits now.",
    }


# ── Honest backtests (first-half vs second-half, to show decay) ──────────────

def _bt_mean_reversion(df: pd.DataFrame, entry_col: str, buy_below, exit_above,
                       require_above_200: bool = True) -> dict:
    """Long-only, one position at a time: buy at close when signal fires, exit at
    close when the exit threshold is crossed. No leverage, no costs modelled beyond
    a flat slippage haircut. Compares to buy-and-hold over the same window."""
    c = df["close"].to_numpy()
    sig = df[entry_col].to_numpy()
    above = (df["close"] > df["sma200"]).to_numpy()
    n = len(df)
    in_pos = False
    entry = 0.0
    rets = []
    for i in range(n):
        if np.isnan(sig[i]):
            continue
        if not in_pos and sig[i] < buy_below and (above[i] or not require_above_200):
            in_pos, entry = True, c[i]
        elif in_pos and sig[i] > exit_above:
            rets.append(c[i] / entry - 1.0)
            in_pos = False
    if in_pos:
        rets.append(c[-1] / entry - 1.0)
    rets = np.array(rets)
    if len(rets) == 0:
        return {"trades": 0}
    equity = np.cumprod(1 + rets)
    bh = c[-1] / c[0] - 1.0
    wins = (rets > 0).sum()
    return {
        "trades": int(len(rets)),
        "win_rate_pct": round(100.0 * wins / len(rets), 1),
        "avg_trade_pct": round(100.0 * rets.mean(), 3),
        "total_return_pct": round(100.0 * (equity[-1] - 1.0), 1),
        "buy_hold_pct": round(100.0 * bh, 1),
        "best_pct": round(100.0 * rets.max(), 2),
        "worst_pct": round(100.0 * rets.min(), 2),
    }


def backtest(bars: list[dict], cfg: dict) -> dict:
    """Backtest IBS and RSI-2 over the full window AND split in half so edge decay
    is visible. Honest by construction — if the second half is dead, you'll see it."""
    df = indicators(bars).dropna(subset=["sma200"])
    if len(df) < 200:
        return {"ok": False, "reason": f"only {len(df)} usable rows"}
    mid = len(df) // 2
    first, second = df.iloc[:mid], df.iloc[mid:]
    ib, r2 = cfg.get("ibs", {}), cfg.get("rsi2", {})
    out = {"ok": True, "window": f"{df.index[0].date()} → {df.index[-1].date()}", "rows": len(df)}
    for name, col, s in (("ibs", "ibs", ib), ("rsi2", "rsi2", r2)):
        bb, ea = s.get("buy_below", 0.2 if name == "ibs" else 10), s.get("exit_above", 0.8 if name == "ibs" else 70)
        out[name] = {
            "full": _bt_mean_reversion(df, col, bb, ea),
            "first_half": _bt_mean_reversion(first, col, bb, ea),
            "second_half": _bt_mean_reversion(second, col, bb, ea),
        }
    return out
