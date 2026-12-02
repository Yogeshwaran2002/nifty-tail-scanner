"""Honest backtest of the Phase-2 swing strategies (IBS, RSI-2) on real data.

    python -m scripts.backtest_swing

Splits the window in half so edge DECAY is visible — if the second half is dead,
that's the whole point of showing it. Also prints the current trend regime.
"""

from __future__ import annotations

import sys

import yaml

from scanner import nse_data as nse
from scanner import swing

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def main() -> int:
    with open("config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    s = nse.nse_session()
    print("Fetching 5y NIFTY OHLC…")
    bars = nse.yahoo_ohlc(s, nse.YF_NIFTY, "5y")
    print(f"  bars: {len(bars)} ({bars[0]['date']} → {bars[-1]['date']})\n")

    bt = swing.backtest(bars, cfg)
    if not bt.get("ok"):
        print("backtest failed:", bt.get("reason"))
        return 1
    print(f"Window: {bt['window']}  ({bt['rows']} rows)\n")
    for name in ("ibs", "rsi2"):
        b = bt[name]
        print(f"=== {name.upper()} mean-reversion ===")
        for seg in ("full", "first_half", "second_half"):
            r = b[seg]
            if r.get("trades", 0) == 0:
                print(f"  {seg:12s}: no trades")
                continue
            print(f"  {seg:12s}: {r['trades']:3d} trades · win {r['win_rate_pct']:4.1f}% · "
                  f"avg {r['avg_trade_pct']:+.2f}% · total {r['total_return_pct']:+.1f}% "
                  f"(B&H {r['buy_hold_pct']:+.1f}%)")
        print()

    reg = swing.trend_regime(bars, cfg)
    print("=== Current trend regime ===")
    print(f"  {reg['regime'].upper()} · ADX {reg.get('adx')} · "
          f"close {reg.get('close')} vs 200-SMA {reg.get('sma200')}")
    print(f"  {reg.get('action')}")

    print("\n=== Current swing signals ===")
    print("  IBS :", swing.ibs_signal(bars, cfg).get("action"))
    print("  RSI2:", swing.rsi2_signal(bars, cfg).get("action"))

    # Cache for the dashboard (decay table + current regime)
    import json
    from datetime import date as _date
    cache = {"as_of": _date.today().isoformat(), **bt,
             "trend_regime": reg,
             "ibs_signal": swing.ibs_signal(bars, cfg),
             "rsi2_signal": swing.rsi2_signal(bars, cfg)}
    with open("docs/data/swing_backtest.json", "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2, default=str)
    print("\nWrote docs/data/swing_backtest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
