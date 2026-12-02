"""Engine orchestration: ML prediction + sizing + scoreboard, assembled for a scan.

Kept deliberately fast for the daily run: it trains the small model on history and
predicts the latest row (~1–2s), resolves/scores past predictions, and reads the
cached walk-forward backtest metrics (refreshed separately by scripts.backtest_ml,
which is heavier). The scan never blocks on the full backtest.
"""

from __future__ import annotations

import json
import os
from datetime import date

from scanner import nse_data as nse
from scanner import scoreboard, sizing
from scanner.features import build_feature_frame, label_triple_barrier
from scanner.ml_signal import train_and_predict_latest

ML_BACKTEST_PATH = "docs/data/ml_backtest.json"
SCOREBOARD_PATH = "data/ml_predictions.jsonl"


def _load_backtest() -> dict:
    if os.path.exists(ML_BACKTEST_PATH):
        try:
            with open(ML_BACKTEST_PATH, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    return {}


def run_ml_engine(cfg: dict, session, on: date, bars=None, vix=None) -> dict:
    """Produce the ML confidence + sizing block for today. Never raises — on any
    failure returns {ok: False, reason}. Honest by construction: calibrated
    probability, live-tracked, small sizing. `bars`/`vix` may be passed in to avoid
    re-fetching 5y history when the caller already has it."""
    sz = cfg.get("sizing", {})
    horizon = cfg.get("ml", {}).get("horizon", 5)
    capital = sz.get("capital", cfg.get("paper", {}).get("starting_capital", 20000))

    try:
        if bars is None:
            bars = nse.yahoo_ohlc(session, nse.YF_NIFTY, "5y")
        if vix is None:
            vix = nse.yahoo_history(session, nse.YF_VIX, "5y")
    except nse.DataUnavailable as e:
        return {"ok": False, "reason": f"history unavailable: {e}"}

    feat = build_feature_frame(bars, vix)
    if feat.empty or len(feat) < 260:
        return {"ok": False, "reason": f"insufficient feature history ({len(feat)})"}
    labels = label_triple_barrier(feat, horizon=horizon, vol_mult=1.0)

    live = train_and_predict_latest(feat, labels, min_train=252)
    if not live.get("ok"):
        return {"ok": False, "reason": live.get("reason")}

    # Scoreboard: log today's prediction, resolve matured ones, summarize live perf
    spot = float(feat["close"].iloc[-1])
    price_hist = [(d.date().isoformat(), float(c)) for d, c in feat["close"].items()]
    try:
        scoreboard.log_prediction(SCOREBOARD_PATH, on, live["prob_up"], horizon, spot)
        scoreboard.resolve(SCOREBOARD_PATH, price_hist)
    except Exception:
        pass
    bt = _load_backtest()
    bt_brier = bt.get("brier")
    sb = scoreboard.summary(SCOREBOARD_PATH, backtest_brier=bt_brier)
    trust = sb.get("trust", 1.0) if sb.get("ok") else 1.0

    pos = sizing.position_size(
        live["prob_up"], capital, cfg,
        payoff_ratio=1.0, confidence=live["confidence"], trust=trust)

    # Honest verdict (long-only account): deploy only on a confident, trusted UP
    # lean. A DOWN lean means "don't add longs / hold cash" — not "go short".
    confident = live["confidence"] in ("medium", "high") and trust >= 0.6
    act = confident and live["direction"] == "up" and pos["fraction"] > 0.02
    if live["direction"] == "down":
        verdict = (f"Lean DOWN ({live['lean_pct']}%), {live['confidence']} confidence — "
                   f"hold cash / don't add longs; a down lean is a stay-out, not a short.")
    elif act:
        verdict = (f"Lean UP ({live['lean_pct']}%), {live['confidence']} confidence — "
                   f"deploy ≈ ₹{pos['rupees']:.0f} ({pos['fraction']*100:.1f}% of ₹{capital:.0f}).")
    else:
        verdict = (f"Lean UP ({live['lean_pct']}%) but {live['confidence']} confidence / low trust — "
                   f"edge too thin to size; wait for a clearer read.")

    return {
        "ok": True,
        "as_of": live["as_of"],
        "horizon_days": horizon,
        "prob_up": live["prob_up"],
        "direction": live["direction"],
        "lean_pct": live["lean_pct"],
        "confidence": live["confidence"],
        "per_model": live["per_model"],
        "model_spread": live["model_spread"],
        "n_train": live["n_train"],
        "backtest": {
            "accuracy": bt.get("accuracy"), "auc": bt.get("auc"),
            "brier": bt.get("brier"), "n_oos": bt.get("n_oos"),
            "edge_vs_coinflip": bt.get("edge_vs_coinflip"), "as_of": bt.get("as_of"),
        },
        "scoreboard": sb,
        "sizing": pos,
        "act": act,
        "verdict": verdict,
        "note": "ML is a calibrated lean (~52–55% ceiling), not a prophecy. Size stays "
                "small by design; live-trust shrinks it if the model decays.",
    }
