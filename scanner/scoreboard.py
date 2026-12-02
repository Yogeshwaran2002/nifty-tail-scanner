"""Prediction scoreboard — the honest "learn from failure" loop.

Every ML prediction is logged with its horizon. Once enough days pass that the
outcome is known, we resolve it against actual prices and keep a rolling tally of
LIVE accuracy and Brier score. That live number is compared to the backtest
number; when live performance decays, `trust_multiplier()` shrinks — and the
sizing layer automatically bets smaller. No self-modifying black box, no RL agent
betting the account: just measure, compare, and down-weight.

Storage is a plain JSONL file (append-only log) + a derived summary dict.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime


def log_prediction(path: str, on: date, prob_up: float, horizon: int, spot: float) -> None:
    """Append today's prediction. Idempotent per (date, horizon) — re-running the
    scan on the same day overwrites that day's row rather than duplicating it."""
    rows = _read(path)
    key = (on.isoformat(), horizon)
    rows = [r for r in rows if (r.get("date"), r.get("horizon")) != key]
    rows.append({
        "date": on.isoformat(), "horizon": horizon,
        "prob_up": round(float(prob_up), 4), "spot_at_pred": float(spot),
        "logged_at": datetime.utcnow().isoformat() + "Z",
        "resolved": False, "outcome_up": None, "spot_at_resolve": None,
    })
    _write(path, rows)


def resolve(path: str, price_history: list[tuple]) -> None:
    """Resolve any prediction whose horizon has elapsed, using actual closes.

    price_history: [(date, close), ...] ascending. A prediction made on day D with
    horizon H resolves against the close H trading days after D.
    """
    rows = _read(path)
    if not rows or not price_history:
        return
    dates = [d if isinstance(d, str) else d.isoformat() for d, _ in price_history]
    closes = [c for _, c in price_history]
    pos = {d: i for i, d in enumerate(dates)}
    changed = False
    for r in rows:
        if r.get("resolved"):
            continue
        i = pos.get(r["date"])
        if i is None:
            continue
        j = i + r["horizon"]
        if j < len(closes):
            r["resolved"] = True
            r["spot_at_resolve"] = closes[j]
            r["outcome_up"] = 1 if closes[j] > r["spot_at_pred"] else 0
            changed = True
    if changed:
        _write(path, rows)


def summary(path: str, backtest_brier: float | None = None, window: int = 60) -> dict:
    """Rolling live performance over the last `window` resolved predictions."""
    rows = [r for r in _read(path) if r.get("resolved")]
    if not rows:
        return {"ok": False, "reason": "no resolved predictions yet", "n": 0}
    rows = rows[-window:]
    n = len(rows)
    preds = [1 if r["prob_up"] >= 0.5 else 0 for r in rows]
    ys = [r["outcome_up"] for r in rows]
    acc = sum(1 for p, y in zip(preds, ys) if p == y) / n
    brier = sum((r["prob_up"] - r["outcome_up"]) ** 2 for r in rows) / n
    return {
        "ok": True, "n": n,
        "live_accuracy": round(acc, 4),
        "live_brier": round(brier, 4),
        "backtest_brier": backtest_brier,
        "trust": trust_multiplier(brier, backtest_brier),
    }


def trust_multiplier(live_brier: float | None, backtest_brier: float | None) -> float:
    """≤1.0 multiplier for the sizing layer. 1.0 while live Brier is at or better
    than backtest; decays toward a floor as live performance degrades. A coin flip
    is Brier 0.25, so that's the hard 'model is worthless' anchor."""
    if live_brier is None:
        return 1.0
    ref = backtest_brier if backtest_brier else 0.25
    if live_brier <= ref:
        return 1.0
    # linear decay between backtest level (trust 1.0) and coinflip 0.25 (trust 0.3)
    span = max(0.25 - ref, 1e-6)
    decayed = 1.0 - 0.7 * min(1.0, (live_brier - ref) / span)
    return round(max(0.3, decayed), 3)


def _read(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError):
        return []


def _write(path: str, rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
