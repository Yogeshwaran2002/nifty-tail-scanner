"""Feature engineering for the ML confidence layer.

ONE code path builds features for BOTH training (historical matrix) and the live
scan (latest row), so there is never a train/live mismatch. Every feature is
strictly backward-looking: the feature row for day i uses only bars[0..i]. Labels
(which look forward) live in a separate function and are used only in training.

HONEST SCOPE: we deliberately use only features reconstructable from free daily
history (NIFTY OHLC + India VIX). Option-chain features (OI, skew, term spread)
have NO free history, so training on them would create a train/live mismatch and
an un-backtestable model. They stay in the rule layer, out of the trained model.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# The model's feature columns, in a fixed order. Keep this small vs ~750 rows of
# history — overfit risk grows with feature count (López de Prado).
FEATURE_COLS = [
    "rsi14", "rsi2", "rv20", "ret5", "mom63", "mom126",
    "dist_sma50", "dist_sma200", "dist_high20", "dist_high252",
    "ibs", "vix", "vix_pctile", "vix_chg5", "month_sin", "month_cos",
]


def _rsi(close: pd.Series, period: int) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    # Wilder smoothing via EWM with alpha = 1/period
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - 100.0 / (1.0 + rs)
    rsi = rsi.where(avg_loss != 0.0, 100.0)  # all-gains window → RSI 100
    return rsi


def build_feature_frame(nifty_bars: list[dict], vix_series: list[tuple]) -> pd.DataFrame:
    """Build the full per-day feature matrix.

    nifty_bars: ordered [{date, open, high, low, close}, ...]
    vix_series: ordered [(date, close), ...]  (India VIX daily closes)

    Returns a DataFrame indexed by date with FEATURE_COLS (plus raw close/high/low
    for labeling). Rows with insufficient history (NaN features) are dropped.
    """
    if not nifty_bars:
        return pd.DataFrame()
    df = pd.DataFrame(nifty_bars)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").set_index("date")

    vdf = pd.DataFrame(vix_series, columns=["date", "vix"]) if vix_series else pd.DataFrame(columns=["date", "vix"])
    if not vdf.empty:
        vdf["date"] = pd.to_datetime(vdf["date"])
        vdf = vdf.sort_values("date").set_index("date")
        df = df.join(vdf, how="left")
        df["vix"] = df["vix"].ffill()
    else:
        df["vix"] = np.nan

    c, h, l = df["close"], df["high"], df["low"]

    df["rsi14"] = _rsi(c, 14)
    df["rsi2"] = _rsi(c, 2)

    logret = np.log(c / c.shift(1))
    df["rv20"] = logret.rolling(20).std() * np.sqrt(252)   # annualized fraction

    df["ret5"] = c.pct_change(5) * 100.0
    df["mom63"] = c.pct_change(63) * 100.0
    df["mom126"] = c.pct_change(126) * 100.0

    df["dist_sma50"] = (c / c.rolling(50).mean() - 1.0) * 100.0
    df["dist_sma200"] = (c / c.rolling(200).mean() - 1.0) * 100.0
    df["dist_high20"] = (c / c.rolling(20).max() - 1.0) * 100.0
    df["dist_high252"] = (c / c.rolling(252).max() - 1.0) * 100.0

    rng = (h - l).replace(0.0, np.nan)
    df["ibs"] = ((c - l) / rng).clip(0.0, 1.0)

    # VIX 1-year rolling percentile rank (backward-looking) and 5-day change
    df["vix_pctile"] = df["vix"].rolling(252, min_periods=30).apply(
        lambda w: 100.0 * (w <= w.iloc[-1]).sum() / len(w), raw=False)
    df["vix_chg5"] = df["vix"].diff(5)

    mo = df.index.month
    df["month_sin"] = np.sin(2 * np.pi * mo / 12.0)
    df["month_cos"] = np.cos(2 * np.pi * mo / 12.0)

    keep = FEATURE_COLS + ["close", "high", "low"]
    out = df[keep].dropna(subset=FEATURE_COLS)
    return out


def label_triple_barrier(df: pd.DataFrame, horizon: int = 5, vol_mult: float = 1.0) -> pd.Series:
    """Triple-barrier label (López de Prado).

    For each day, set an upper/lower price barrier at ± vol_mult × (recent daily
    vol × √horizon) and a vertical barrier `horizon` days out. Label:
      1 if the UPPER barrier is touched first (or vertical touched with ret > 0)
      0 if the LOWER barrier is touched first (or vertical touched with ret ≤ 0)

    This yields realistic, tradeable labels (did an up-move of a sane size happen
    before a down-move of the same size) instead of naive "close up tomorrow".
    Returns a Series aligned to df.index; the last `horizon` rows are NaN (no
    forward data) and must be dropped before training.
    """
    close = df["close"].to_numpy()
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    # daily vol proxy from the annualized rv20 feature
    daily_vol = (df["rv20"].to_numpy() / np.sqrt(252)) * np.sqrt(horizon) * vol_mult
    n = len(close)
    labels = np.full(n, np.nan)
    for i in range(n - horizon):
        up = close[i] * (1.0 + daily_vol[i])
        dn = close[i] * (1.0 - daily_vol[i])
        lab = None
        for j in range(i + 1, i + horizon + 1):
            if high[j] >= up:
                lab = 1
                break
            if low[j] <= dn:
                lab = 0
                break
        if lab is None:  # vertical barrier: label by realized direction
            lab = 1 if close[i + horizon] > close[i] else 0
        labels[i] = lab
    return pd.Series(labels, index=df.index, name="label")
