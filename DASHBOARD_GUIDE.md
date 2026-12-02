# How to Read the Dashboard

A panel-by-panel field guide to [the dashboard](https://yogeshwaran2002.github.io/nifty-tail-scanner/),
in the order things appear top-to-bottom. For running the system day to day see
[DOCS.md](DOCS.md); for setup see [README.md](README.md).

> **Read this once.** Nothing here is a prediction that can't lose. SEBI FY26:
> ~87.7% of F&O traders lost money, option *buyers* lost most. The engine's job is
> to tell you *how sure it is* and *how small to size* — not to promise profit.
> Every signal is a hypothesis to verify in Groww, not an order.

---

## Three golden rules (so you don't fool yourself)

1. **Green ≠ "buy now".** A card going ACT means the *rule* fired, not that it's a
   good trade for *your* capital. Check the margin badge and the AI lean first.
2. **Low confidence / down-lean → do nothing.** Sitting in cash is a position. The
   engine sizing to ₹0 is it working, not failing.
3. **Trust the scoreboard over the backtest.** A backtest is a hope; the live
   scoreboard is the scoreboard. If live accuracy drifts below the backtest, the
   engine shrinks sizing automatically — let it.

---

## The header strip

`as of 2026-12-02  🟢 LIVE · 3m ago`

- **🟢 LIVE** — option data is intraday-fresh from NSE (market hours).
- **📋 EOD** — final end-of-day bhavcopy (most accurate; after ~6:30 PM IST).
- **⚠️ CACHED** — showing the last good scan (holiday / pre-open / NSE down). Don't
  act on option prices when it says CACHED.
- The "Xm ago" is how stale the scan is.

## 1. Today's playbook

The at-a-glance grid. Each card = one strategy, with an **ACT / WAIT** chip, the
action, and its **exit rule**. Read the exit *before* you enter — it's the whole
discipline. REDUCE/ADD chips on the seasonal card are stance nudges, not trades.

## 2. Market context

- **RSI regime** — overbought / uptrend / neutral / downtrend / oversold.
- **VIX divergence warning** — market near highs *and* VIX elevated = institutions
  hedging; set a trailing stop, don't add aggressively.
- **Dip-buy** — fires on a ≥3% dip or RSI oversold; HIGH-CONVICTION (red) when RSI
  is low *and* VIX is in its fear zone (the 75%-historically setup).

## 3. AI engine — the confidence layer

- **LEAN UP/DOWN XX%** + confidence chip. A *down* lean on a long-only account
  means "hold cash / don't add" — **never** "go short".
- **Verdict** — the one line that tells you what to actually do.
- **Suggested deploy** — the ₹ amount (half-Kelly × confidence × live-trust). ₹0 is
  a valid, common answer.
- **Honest scorecard** — out-of-sample backtest: accuracy vs 50% coin-flip, AUC
  (0.5 = no skill), Brier (0.25 = useless, lower better). These numbers are
  *deliberately* shown warts-and-all. ~52–55% is the real ceiling.
- **Live scoreboard** — once predictions mature (after 5 trading days), live
  accuracy vs backtest + the **trust multiplier** that scales sizing.

> The AI is a *lean*, not a prophecy. Its value is sizing discipline and filtering
> — not standalone calls.

## 4. Seasonal phases

12-month strip, current month highlighted. Each cell: avg monthly return + win-rate
dots. Red = Q1 danger (Jan–Mar), green = Q2 power (Apr/Jun), amber = Dec warning.
The edge: **avoiding Q1 beat buy-and-hold by ~18.6% over 3 years**, and **April 1 is
the single highest-edge entry of the year.**

## 5. Swing & regime

- **Trend regime** — trending-up / range / trending-down from ADX + 200-SMA. Tells
  you *which family fits now*: trends favour momentum/ETF; ranges favour
  mean-reversion.
- **RSI-2** — the one mean-reversion signal with a real (if modest) edge. Act only
  when it fires (green).
- **IBS** — shown greyed on purpose: the backtest proves it's **dead on NIFTY**.
  Informational, not actionable.
- **Decay table** — full vs first-half vs second-half returns. This is here so you
  can *see* an edge fading rather than trust a single pretty number.

## 6. More options

- **Debit spread** — the one options play fundable at ₹20k (cost = max loss).
  Follows the AI lean. "fundable ✓" badge = you can actually place it.
- **Iron fly** — real volatility-premium edge but needs ~₹65k margin, so it's
  badged **SIGNAL-ONLY**. Educational; don't try to place it at your size.
- **Chain context (PCR / max-pain)** — in the dashed box: **folklore, context
  only.** No robust predictive edge. A mood gauge, never a trigger.

## 7. Positions & P&L

Your real ETF holdings with live P&L, the options *paper* journal, and the loss
budget bar. Log real trades with the "Log a trade" button or
`python -m scripts.holdings buy|sell|set|list`.

## 8. Market snapshot & detail panels

Tiles (spot, VIX, VIX percentile, realized vol, ATM IV, VRP) and the deep panels —
tail-risk candidates, the volatility smile/skew curve, the premium-selling
strategies, BankNIFTY, ETF momentum with its 2-year backtest, turn-of-month, and the
archived tail-risk backtest. Reference detail; the playbook up top is the summary.

---

**If you only look at three things each day:** the AI engine verdict, the playbook
ACT cards, and — once it's populated — the live scoreboard. Everything else is
context for those.
