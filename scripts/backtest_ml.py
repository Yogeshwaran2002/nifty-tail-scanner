"""Prove (or disprove) the ML confidence layer with an honest walk-forward backtest.

    python -m scripts.backtest_ml

Fetches ~5y of real NIFTY OHLC + India VIX from Yahoo, builds features +
triple-barrier labels, and runs expanding-window walk-forward with an embargo.
Prints ONLY out-of-sample numbers. If the edge isn't real, this is where we find
out — before any of it touches a sizing decision.
"""

from __future__ import annotations

import sys

from scanner import nse_data as nse
from scanner.features import build_feature_frame, label_triple_barrier
from scanner.ml_signal import walk_forward_eval, train_and_predict_latest

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def main() -> int:
    s = nse.nse_session()
    print("Fetching 5y NIFTY OHLC + India VIX from Yahoo…")
    bars = nse.yahoo_ohlc(s, nse.YF_NIFTY, "5y")
    vix = nse.yahoo_history(s, nse.YF_VIX, "5y")
    print(f"  NIFTY bars: {len(bars)}  ({bars[0]['date']} → {bars[-1]['date']})")
    print(f"  VIX points: {len(vix)}")

    feat = build_feature_frame(bars, vix)
    print(f"  feature rows after warmup: {len(feat)}")

    for H, mult in ((5, 1.0), (10, 1.0)):
        labels = label_triple_barrier(feat, horizon=H, vol_mult=mult)
        res = walk_forward_eval(feat, labels, min_train=252, step=21, embargo=H)
        print(f"\n=== Walk-forward OOS — horizon {H}d, barrier ×{mult} ===")
        if not res.get("ok"):
            print("  FAILED:", res.get("reason"))
            continue
        print(f"  OOS predictions : {res['n_oos']}")
        print(f"  Accuracy        : {res['accuracy']:.3f}   (coin-flip 0.500)")
        print(f"  Base rate (up)  : {res['base_rate_up']:.3f}   (always-majority baseline)")
        print(f"  Edge vs flip    : {res['edge_vs_coinflip']:+.3f}")
        print(f"  Edge vs base    : {res['edge_vs_base_rate']:+.3f}")
        print(f"  AUC             : {res['auc']}")
        print(f"  Brier           : {res['brier']}   (lower better; 0.25 = useless)")
        print("  Reliability (predicted → realized up-rate):")
        for b in res["reliability"]:
            print(f"    {b['bucket']}  n={b['n']:4d}  pred={b['pred_mean']:.3f}  realized={b['realized_up']:.3f}")

    # Latest live-style prediction (trains on everything, predicts the last row)
    labels5 = label_triple_barrier(feat, horizon=5, vol_mult=1.0)
    live = train_and_predict_latest(feat, labels5)
    print("\n=== Latest live-style prediction (horizon 5d) ===")
    for k, v in live.items():
        print(f"  {k}: {v}")

    # Cache the 5d walk-forward metrics for the live engine to read (trust calc).
    res5 = walk_forward_eval(feat, labels5, min_train=252, step=21, embargo=5)
    if res5.get("ok"):
        import json
        from datetime import date as _date
        cache = {
            "as_of": _date.today().isoformat(),
            "horizon": 5,
            "n_oos": res5["n_oos"],
            "accuracy": res5["accuracy"],
            "auc": res5["auc"],
            "brier": res5["brier"],
            "edge_vs_coinflip": res5["edge_vs_coinflip"],
            "edge_vs_base_rate": res5["edge_vs_base_rate"],
            "reliability": res5["reliability"],
        }
        with open("docs/data/ml_backtest.json", "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2)
        print("\nWrote docs/data/ml_backtest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
