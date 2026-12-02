# NIFTY Tail-Risk Scanner

A free, deterministic scanner that looks for **tail-risk option-buying setups on
the NIFTY 50** — the Cornwall Capital / *Big Short* idea ("buy cheap insurance
against events the bell curve calls impossible") adapted to Indian retail with
**manual execution**. It runs once a day on NSE end-of-day data, publishes a
dashboard, and pushes a Telegram alert when (and only when) a setup passes every
gate.

> 📘 **New here? Read the step-by-step [Operator Guide (DOCS.md)](DOCS.md)** —
> architecture, every strategy, what to check where, and your daily/monthly routine.
>
> 🧭 **Reading the dashboard? See [How to Read the Dashboard (DASHBOARD_GUIDE.md)](DASHBOARD_GUIDE.md)** —
> a panel-by-panel field guide to the AI engine, swing/regime, and every card.

## ⭐ My routine (what to do each day)

Most days the honest answer is **"do nothing"** — and that's the strategy working.

**Every evening (2 min, after ~6:35 PM IST)**
1. Open Telegram → read the push alert, or send **`/playbook`**.
2. Look at the 4 lines. **If all say ⚪ wait → you're done.** Waiting *is* the discipline.
3. **Only if a line says 🟢 ACT**, do that one thing (below), then stop.

**When something says 🟢 ACT**
- **ETF momentum** (live): just target holdings + weights. You already hold the right 3, so daily there's **nothing to do** — it only matters at the monthly rebalance.
- **Tail-risk put** 🟢: buy the shown PE in Groww with a **limit order**, tiny size (~₹1–3k). Exit at 3× / on a VIX spike / ~2 weeks before expiry.
- **Credit spread** 🟢: sell/buy the shown strikes; max loss is fixed (~₹5k). Close ~50% profit; never hold into expiry.
- **Calendar** 🟢: rarely fires; follow the card if it does.
- **Always** check the live bid-ask in Groww before you click (our data is end-of-day).

**Once a month (5 min, 1st trading day)**
1. Send `/etf`.
2. If any of your 3 ETFs **dropped out of the top 3** or went **below its 200-SMA (▼ down)** → sell it, buy the new leader.
3. Nudge weights toward the plan (more in the calmer ones).
4. Log it: `python -m scripts.holdings sell/buy SYMBOL UNITS PRICE` → `git push`.

**After any real trade** — log ETF buys/sells with `scripts/holdings.py` and push; the dashboard & `/holdings` then show live P&L. Options are auto-logged on paper (keep real money out of options until you trust it).

**The 4 rules that keep me safe**
1. **Size tiny** — nothing I'd hate to lose.
2. **Don't watch intraday** — evening check only; monthly for ETFs.
3. **Respect the loss budget** — if it locks, stop and review.
4. **It's an experiment, not advice** — judge each strategy over many trades, not one.

> The whole job: glance at `/playbook` each evening, act only on 🟢, rebalance ETFs once a month. Everything else runs itself.


> ### Honest framing — read this first
> This is an **educational / personal-research experiment, not investment advice.**
> SEBI's FY26 study: **~87.7% of individual F&O traders lost money**, and **option
> buyers lost the most** (options were 92% of aggregate retail losses). This
> strategy *is* option buying. The "buy puts when VIX is low" idea is a
> **hypothesis to be tested**, not a proven edge — index puts carry volatility
> **skew** (institutions constantly buy crash insurance), so far-OTM puts are
> rarely "dirt cheap". Trade **paper only** until the backtest and paper results
> earn trust, and never risk more than your loss budget. EOD data has **no live
> bid-ask spread** — always check the live spread in your broker before clicking.

## How it works

```
NSE EOD data ──► metrics ──► entry gates ──► rank ──► signal ──► dashboard + Telegram
(bhavcopy,      (IV per     (deterministic,  (cheapness          (JSON)      (push)
 VIX, index)     strike,     config-driven)   score)
                 skew,
                 realized vol)
```

**Deterministic core, no LLM in the signal path.** Same data in → same signal out,
so it is unit-tested and backtestable. A conversational layer (read-only, explains
the numbers) is a later phase — see Roadmap.

### The daily scan
1. Download the **F&O bhavcopy** (UDiFF) and extract NIFTY index puts.
2. Pick the **monthly expiry** with 30–60 days left (configurable).
3. Invert **Black-Scholes** for implied vol per strike; compute **skew**
   (OTM-put IV − ATM IV), **VIX percentile** vs its 1-year range, and **IV ÷
   realized vol** richness.
4. Run **entry gates** (all must pass): VIX calm, skew not extreme, IV not rich
   vs realized, enough OI/volume, cost per lot within cap.
5. Rank survivors by a cheapness score; emit the signal.
6. Mark open **paper trades** to market and apply **exit rules** (take-profit
   multiple, VIX-spike exit, time stop, never hold into expiry).

Gates **fail closed**: if VIX or realized vol can't be fetched, no signal fires.

## Project layout

| Path | What |
|------|------|
| `config.yaml` | Every threshold. Tune here; nothing hardcoded. |
| `scanner/blackscholes.py` | BS pricing + implied-vol inversion (pure stdlib) |
| `scanner/metrics.py` | realized vol, percentile, skew, IV/RV |
| `scanner/rules.py` | entry gates + exit rules (the deterministic heart) |
| `scanner/nse_data.py` | defensive NSE EOD downloaders |
| `scanner/scan.py` | the daily orchestrator |
| `scanner/journal.py` | paper trades + loss-budget lock |
| `scanner/backtest.py` | replay over the archived dataset |
| `scanner/alert.py` | Telegram push + message formatting |
| `scripts/run_scan.py` | daily entrypoint (used by the Action) |
| `scripts/run_backtest.py` | backtest entrypoint |
| `scripts/fetch_history.py` | best-effort archive seeding |
| `docs/` | static dashboard (GitHub Pages) |
| `worker/` | Phase 2 Telegram bot (Cloudflare Worker + free Llama) |
| `data/eod/` | archived daily snapshots — grows the backtest dataset |
| `.github/workflows/daily-scan.yml` | the free daily cron |

## Run it locally

```bash
pip install -r requirements.txt
python -m scripts.run_scan            # scan for today → writes docs/data/latest.json
python -m scripts.run_scan 2026-11-23 # or a specific completed trading day
python -m scripts.run_backtest        # replay archived days → docs/data/backtest.json
python -m pytest tests/ -q            # verify the deterministic core

# preview the dashboard
cd docs && python -m http.server 8899   # open http://localhost:8899
```

VIX and NIFTY history come from **Yahoo Finance** (keyless, datacenter-friendly);
NSE's `/api/historical/*` JSON APIs are only a fallback because they anti-bot
datacenter IPs. All history is cached under `data/` so the percentile window
grows and survives transient failures. Run a scan only for a **completed trading
day** — today's bhavcopy isn't published until after the NSE close (~18:00 IST).

## Deploy (free)

1. **Create a public repo** on github.com and push this folder (public = free
   Actions + free GitHub Pages).
2. **Enable Pages**: Settings → Pages → Source = *Deploy from a branch* →
   `main` / `/docs`. Your dashboard: `https://Yogeshwaran2002.github.io/nifty-tail-scanner/`.
3. **Telegram alerts** (optional but recommended):
   - Message **@BotFather** → `/newbot` → copy the **bot token**.
   - Message your new bot once, then open
     `https://api.telegram.org/bot<token>/getUpdates` to find your numeric
     **chat id**.
   - Repo → Settings → Secrets and variables → Actions → add
     `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
4. The workflow runs **13:00 UTC (18:30 IST), Mon–Fri**, commits the day's
   signal + archive, and pushes an alert. Trigger it once manually via
   **Actions → daily-scan → Run workflow** to seed the dashboard.

> A public repo's scheduled workflow is **auto-disabled after 60 days of no repo
> activity** — the daily commit keeps it alive, but if you pause it for weeks,
> re-enable it in the Actions tab.

## Tuning

Everything lives in [`config.yaml`](config.yaml): lot size (65), DTE band, OTM
band, every gate threshold, exit rules, costs (STT 0.15% on sell, brokerage,
slippage), and the paper loss budget. Change a value, re-run the backtest, compare.

## Roadmap

- **Phase 1 (done):** daily scanner, dashboard, Telegram **push** alerts,
  paper journal, backtest harness.
- **Phase 2 (done):** interactive Telegram bot — `/today`, `/why`, `/journal`,
  `/backtest`, `/skew`, plus free-text Q&A via a free **open-source Llama** model
  (Cloudflare Workers AI). Read-only; never advises or trades. See
  [`worker/`](worker/).
- **Advanced (done):** volatility **smile/skew curve** on the dashboard,
  **volatility risk premium** (IV − realized vol) metric + "genuinely cheap"
  flag, backtest **expectancy / payoff ratio / drawdown** analytics.
- **Multi-strategy (done):** alongside tail-risk buying, the scanner also runs
  **put credit spreads** (premium selling, defined ≈₹5–6k max loss), **calendar
  spreads** (vol term structure), and **ETF sector momentum** (buy-only, lowest
  capital) — each shown on the dashboard and in the bot (`/credit` `/calendar`
  `/etf`). Tune them in `config.yaml`.
- **Still open:** live bid-ask spread (needs a paid broker quote feed — EOD data
  has none, so every alert tells you to check Groww manually).

## Data sources

- **Option chain:** NSE F&O bhavcopy (UDiFF) — the `nsearchives` host, reliable
  everywhere.
- **India VIX + NIFTY index history:** **Yahoo Finance** chart API (`^INDIAVIX`,
  `^NSEI`) — keyless and datacenter-friendly. NSE's own `/api/historical/*` JSON
  APIs anti-bot datacenter IPs (including GitHub Actions runners), so they are
  only a fallback. Values are cached under `data/` to bridge transient failures.

## Verify before you trust a number
- Confirm the **NIFTY lot size** and **expiry calendar** on NSE (they change).
- The backtest needs history; seed with `fetch_history.py` or let the daily scan
  accumulate `data/eod/`. Tail-risk expects a **low hit rate with rare large
  wins** — judge by net P&L and payoff ratio, not win %.
