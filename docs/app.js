"use strict";

const WORKER_BASE = "https://nifty-tail-bot.yogeshwaran2002.workers.dev";

function wireToolbar() {
  const msg = el("toolmsg");
  const reload = el("reloadbtn");
  const scan = el("scanbtn");
  if (reload) reload.onclick = () => location.reload();
  if (!scan) return;
  scan.onclick = async () => {
    let key = localStorage.getItem("nts_key");
    if (!key) {
      key = prompt("Enter your WEBHOOK_SECRET (set once, stored in this browser):");
      if (!key) return;
      localStorage.setItem("nts_key", key.trim());
    }
    scan.disabled = true;
    msg.textContent = "Triggering scan…";
    try {
      const r = await fetch(`${WORKER_BASE}/scan?key=${encodeURIComponent(key.trim())}`);
      const d = await r.json();
      if (d.ok) {
        msg.textContent = "✓ Scan triggered — GitHub Action is running. Hit ↻ Reload in ~1–2 min.";
      } else if (d.error === "bad key") {
        localStorage.removeItem("nts_key");
        msg.textContent = "✗ Wrong secret — click again to re-enter.";
      } else {
        msg.textContent = "✗ " + (d.error || d.detail || "could not trigger");
      }
    } catch (e) {
      msg.textContent = "✗ Could not reach the Worker (" + e.message + ")";
    } finally {
      scan.disabled = false;
    }
  };
}

const fmt = (x, nd = 2) => (x === null || x === undefined || Number.isNaN(x)) ? "n/a" : Number(x).toFixed(nd);
const inr = (x, nd = 0) => (x === null || x === undefined) ? "n/a" : "₹" + Number(x).toLocaleString("en-IN", { maximumFractionDigits: nd });
const pct = (x, nd = 1) => (x === null || x === undefined) ? "n/a" : fmt(x, nd) + "%";
const el = (id) => document.getElementById(id);

async function getJSON(path) {
  try {
    const r = await fetch(path + "?t=" + Date.now());
    if (!r.ok) return null;
    return await r.json();
  } catch { return null; }
}

function tile(big, label) {
  return `<div class="card tile"><div class="big">${big}</div><div class="label">${label}</div></div>`;
}

function renderBanner(s) {
  const b = el("banner");
  if (s.errors && s.errors.length) {
    b.className = "banner error";
    b.innerHTML = `⚠️ Data error — scan could not complete. ${s.errors.map(e => `<span>${e}</span>`).join(" ")}`;
    return;
  }
  if (s.fired) {
    b.className = "banner fired";
    b.innerHTML = `🟢 <span>${s.candidates.length} candidate(s) passed every gate. See below — then verify the live spread in Groww.</span>`;
  } else {
    b.className = "banner notrade";
    b.innerHTML = `⚪ <span>No trade today. The gates below explain why — discipline means waiting.</span>`;
  }
}

function renderTiles(s) {
  const rv = s.realized_vol ? s.realized_vol * 100 : null;
  const atmIv = (s.atm_iv !== null && s.atm_iv !== undefined) ? s.atm_iv * 100 : null;
  el("tiles").innerHTML = [
    tile(fmt(s.spot, 0), "NIFTY spot"),
    tile(fmt(s.vix, 2), "India VIX"),
    tile(s.vix_percentile === null ? "n/a" : fmt(s.vix_percentile, 0), "VIX percentile (1y)"),
    tile(rv === null ? "n/a" : pct(rv), s.rv_method === "yang-zhang" ? "Realized vol (Yang–Zhang)" : "Realized vol (annual)"),
    tile(atmIv === null ? "n/a" : pct(atmIv), "ATM implied vol"),
    tile(s.vrp === null || s.vrp === undefined ? "n/a" : fmt(s.vrp, 1) + " pts", "Vol risk premium (IV−RV)"),
  ].join("");
}

function renderVix(s) {
  const p = s.vix_percentile;
  const warn = (s.warnings || []).length ? `<div class="muted" style="font-size:12px;margin-top:6px">⚠ ${s.warnings.join("; ")}</div>` : "";
  if (p === null || p === undefined) { el("vixnote").innerHTML = "VIX percentile unavailable for this scan." + warn; return; }
  el("vixpin").style.left = Math.max(0, Math.min(100, p)) + "%";
  el("vixnote").innerHTML = `VIX ${fmt(s.vix, 2)} sits at the <b>${fmt(p, 0)}th percentile</b> of the last year. ` +
    (p <= 30 ? "Calm regime — the entry gate for VIX is open." : "Not calm enough — the VIX gate is shut.") + warn;
}

function gateChip(g) {
  const v = g.value === null ? "n/a" : Number(g.value).toFixed(2);
  return `<span class="chip ${g.passed ? "pass" : "fail"}" title="${g.detail} (limit ${g.threshold})">${g.passed ? "✓" : "✗"} ${g.name}: ${v}</span>`;
}

function renderCandidates(s) {
  const body = el("candbody");
  if (s.fired && s.candidates.length) {
    el("spreadnote").style.display = "";
    let rows = s.candidates.map(c => `
      <tr>
        <td>${fmt(c.strike, 0)} PE</td>
        <td>${c.expiry} (${c.dte}d)</td>
        <td>${inr(c.premium, 2)}</td>
        <td>${inr(c.cost_per_lot)}</td>
        <td>${pct((c.iv || 0) * 100)}</td>
        <td>${fmt(c.skew, 1)}</td>
        <td>${fmt(c.iv_rv_ratio, 2)}</td>
        <td>${fmt(c.breakeven, 0)} (${fmt(c.breakeven_move_pct, 1)}%)</td>
      </tr>`).join("");
    body.innerHTML = `<table><thead><tr>
      <th>Strike</th><th>Expiry</th><th>Premium</th><th>Cost/lot</th>
      <th>IV</th><th>Skew pts</th><th>IV/RV</th><th>Breakeven</th>
      </tr></thead><tbody>${rows}</tbody></table>`;
  } else {
    el("spreadnote").style.display = "none";
    const reasons = (s.reasons || []).map(r => `<li>${r}</li>`).join("");
    body.innerHTML = `<p class="muted">No strike passed all gates${s.expiry ? ` for expiry ${s.expiry}` : ""}.</p>` +
      (reasons ? `<ul class="muted" style="font-size:13px">${reasons}</ul>` : "");
  }
}

function renderSkew(s) {
  const curve = s.skew_curve || [];
  const note = el("skewnote");
  if (curve.length < 2) {
    el("skewchart").innerHTML = `<p class="muted" style="font-size:13px">No skew curve for this scan (needs option IVs).</p>`;
    note.textContent = "";
    return;
  }
  const W = 960, H = 240, padL = 44, padR = 20, padT = 20, padB = 34;
  const xs = curve.map(p => p.strike), ys = curve.map(p => p.iv * 100);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.max(0, Math.min(...ys) - 2), maxY = Math.max(...ys) + 2;
  const sx = v => padL + (W - padL - padR) * ((v - minX) / ((maxX - minX) || 1));
  const sy = v => H - padB - (H - padT - padB) * ((v - minY) / ((maxY - minY) || 1));
  const d = curve.map((p, i) => `${i ? "L" : "M"}${sx(p.strike).toFixed(1)},${sy(p.iv * 100).toFixed(1)}`).join(" ");
  // ATM marker
  const atm = s.atm_strike;
  const atmX = atm ? sx(atm) : null;
  const yticks = [minY, (minY + maxY) / 2, maxY].map(v =>
    `<text x="6" y="${(sy(v) + 4).toFixed(1)}" fill="var(--ink-muted)" font-size="10">${v.toFixed(0)}%</text>
     <line class="axis" x1="${padL}" y1="${sy(v).toFixed(1)}" x2="${W - padR}" y2="${sy(v).toFixed(1)}" stroke-dasharray="3 5" opacity="0.4"/>`).join("");
  const xticks = [minX, (minX + maxX) / 2, maxX].map(v =>
    `<text x="${sx(v).toFixed(1)}" y="${H - 12}" fill="var(--ink-muted)" font-size="10" text-anchor="middle">${v.toFixed(0)}</text>`).join("");
  const dots = curve.map(p =>
    `<circle class="dot" cx="${sx(p.strike).toFixed(1)}" cy="${sy(p.iv * 100).toFixed(1)}" r="2.5"><title>${p.strike} PE — IV ${(p.iv*100).toFixed(1)}% (moneyness ${(p.moneyness*100).toFixed(0)}%)</title></circle>`).join("");
  el("skewchart").innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="Implied volatility by strike">
    ${yticks}${xticks}
    ${atmX !== null ? `<line x1="${atmX.toFixed(1)}" y1="${padT}" x2="${atmX.toFixed(1)}" y2="${H - padB}" stroke="var(--ink-muted)" stroke-dasharray="4 4"/>
      <text x="${atmX.toFixed(1)}" y="${padT - 6}" fill="var(--ink-muted)" font-size="10" text-anchor="middle">ATM ${atm}</text>` : ""}
    <path class="line" d="${d}"/>${dots}
    <text x="${padL}" y="14" fill="var(--ink-muted)" font-size="11">Implied vol (%) vs strike</text>
  </svg>`;
  if (s.vrp !== null && s.vrp !== undefined) {
    note.innerHTML = `Volatility risk premium (ATM IV − realized vol) = <b>${fmt(s.vrp, 1)} vol points</b>. ` +
      (s.vrp <= 0 ? "Options look genuinely cheap vs realized moves — a real tail-buying signal."
                  : "Options price in more movement than has occurred — the usual premium buyers pay.");
  } else { note.textContent = ""; }
}

function badge(fired) {
  return fired
    ? `<span class="chip pass">● SETUP</span>`
    : `<span class="chip" style="background:var(--surface-3);color:var(--ink-2);border-color:var(--border)">○ wait</span>`;
}

function renderStrategies(st) {
  const credit = el("strat-credit"), cal = el("strat-calendar"), etf = el("strat-etf");
  if (!st) {
    credit.innerHTML = `<p class="muted">Strategy data not available yet.</p>`;
    cal.innerHTML = etf.innerHTML = "";
    return;
  }
  // Credit spread
  const c = st.credit_spread || {};
  if (c.short_strike) {
    credit.innerHTML = `
      <h2>Put credit spread ${badge(c.fired)} <span class="muted" style="font-weight:400">— sell premium, defined risk</span></h2>
      <p style="margin:0 0 10px">Sell <b>${fmt(c.short_strike,0)} PE</b> / buy <b>${fmt(c.long_strike,0)} PE</b> · expiry ${c.expiry} (${c.dte}d)</p>
      <table><tbody>
        <tr><td>Net credit (you receive)</td><td>${inr(c.max_profit)}</td></tr>
        <tr><td><b>Max loss (capital at risk)</b></td><td><b>${inr(c.max_loss)}</b></td></tr>
        <tr><td>Prob. of profit (≈)</td><td>${pct(c.prob_profit_pct)}</td></tr>
        <tr><td>Breakeven (NIFTY above)</td><td>${fmt(c.breakeven,0)}</td></tr>
        <tr><td>VRP / IV÷RV</td><td>${fmt(c.vrp,1)} pts / ${fmt(c.iv_rv_ratio,2)}</td></tr>
      </tbody></table>
      ${c.fired
        ? `<div class="warn-note" style="color:var(--good);background:var(--good-bg);border-color:var(--good)">✓ Options are rich enough to sell. Max loss is capped at ${inr(c.max_loss)} — check live prices in Groww first.</div>`
        : `<p class="muted" style="font-size:13px;margin-top:10px">Not firing — ${(c.reasons||[]).join("; ")}. (Premium isn't rich now; selling has no edge.)</p>`}`;
  } else {
    credit.innerHTML = `<h2>Put credit spread ${badge(false)}</h2><p class="muted">${(c.reasons||["unavailable"]).join("; ")}</p>`;
  }
  // Calendar
  const k = st.calendar || {};
  if (k.front_atm_iv !== undefined && k.front_atm_iv !== null) {
    cal.innerHTML = `
      <h2>Calendar spread ${badge(k.fired)} <span class="muted" style="font-weight:400">— volatility term structure</span></h2>
      <p style="margin:0">Front ${k.front_expiry} IV <b>${pct(k.front_atm_iv*100)}</b> vs next ${k.next_expiry} IV <b>${pct(k.next_atm_iv*100)}</b> → term spread <b>${fmt(k.term_spread_pts,2)} pts</b> (needs ≥ ${k.threshold_pts}).</p>
      ${k.fired
        ? `<div class="warn-note" style="color:var(--good);background:var(--good-bg);border-color:var(--good)">✓ Front month is rich — sell the ${fmt(k.atm_strike,0)} front PE, buy the next-month ${fmt(k.atm_strike,0)} PE (net debit ≈ ${inr(k.est_debit_per_lot)}).</div>`
        : `<p class="muted" style="font-size:13px;margin-top:8px">Not firing — front month isn't rich enough vs next.</p>`}`;
  } else {
    cal.innerHTML = `<h2>Calendar spread ${badge(false)}</h2><p class="muted">${(k.reasons||["unavailable"]).join("; ")}</p>`;
  }
  // ETF momentum
  const e = st.etf_momentum || {};
  if (e.ranked && e.ranked.length) {
    const rows = e.ranked.map((r,i) => {
      const tr = r.trend === "up" ? `<span style="color:var(--good)">▲ up</span>`
               : r.trend === "down" ? `<span style="color:var(--critical)">▼ down</span>` : "n/a";
      return `<tr${i < e.top_n ? ' style="font-weight:600"' : ''}>
      <td>${i < e.top_n ? "★ " : ""}${r.symbol}</td><td>${inr(r.last)}</td>
      <td>${r.ret_3m_pct===null?"n/a":fmt(r.ret_3m_pct,1)+"%"}</td>
      <td>${r.ret_6m_pct===null?"n/a":fmt(r.ret_6m_pct,1)+"%"}</td>
      <td>${fmt(r.momentum_pct,1)}%</td><td>${r.vol_pct===null?"n/a":fmt(r.vol_pct,0)+"%"}</td><td>${tr}</td></tr>`;
    }).join("");
    const plan = (e.trade_plan || []).map(p =>
      `<tr><td>${p.symbol}${p.cash ? " <span style='color:var(--ink-muted)'>(cash)</span>" : ""}</td><td>${p.price===null?"—":inr(p.price)}</td><td><b>${p.units}</b> units</td><td>${p.cost===null?"—":inr(p.cost)}</td><td>${p.weight_pct===null||p.weight_pct===undefined?"—":fmt(p.weight_pct,0)+"%"}</td><td>${p.stop_price===null?"—":inr(p.stop_price)}</td></tr>`).join("");
    const rules = e.rules || {};
    const h = e.holdings;
    const bt = st.etf_backtest;
    let btHtml = "";
    if (bt && bt.ok && bt.plain && bt.filtered) {
      const P = bt.plain, F = bt.filtered;
      btHtml = `<div style="margin-top:14px">
        <div class="muted" style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;margin-bottom:6px">2-year backtest — plain vs trend-filtered</div>
        <table><thead><tr><th>Metric</th><th>Plain momentum</th><th>+ Trend filter ★</th></tr></thead><tbody>
          <tr><td>Total return</td><td>${fmt(P.total_return_pct,1)}%</td><td>${fmt(F.total_return_pct,1)}%</td></tr>
          <tr><td>CAGR</td><td>${fmt(P.cagr_pct,1)}%</td><td>${fmt(F.cagr_pct,1)}%</td></tr>
          <tr><td>Win rate (months)</td><td>${fmt(P.win_rate_pct,0)}%</td><td>${fmt(F.win_rate_pct,0)}%</td></tr>
          <tr><td><b>Max drawdown</b></td><td style="color:var(--critical)">${fmt(P.max_drawdown_pct,1)}%</td><td style="color:var(--good)"><b>${fmt(F.max_drawdown_pct,1)}%</b></td></tr>
          <tr><td>Worst month</td><td>${fmt(P.worst_month_pct,1)}%</td><td>${fmt(F.worst_month_pct,1)}%</td></tr>
        </tbody></table>
        <div class="muted" style="font-size:12px;margin-top:8px">Trend-filtered equity (recommended):</div>
        ${etfEquitySVG(F.equity_curve)}
        <p class="muted" style="font-size:12px;margin-top:6px">${
          Math.abs(F.max_drawdown_pct - P.max_drawdown_pct) < 1
            ? "The trend filter was <b>dormant</b> this window (markets trended up), so returns are identical — it cost nothing. Its job is to move to cash and cut losses in the next sustained downturn (free downside insurance for a loss-averse plan)."
            : `The trend filter cut max drawdown from ${fmt(P.max_drawdown_pct,1)}% to ${fmt(F.max_drawdown_pct,1)}% — a smoother ride for a small return trade-off.`
        }</p>
        <p class="muted" style="font-size:12px;margin-top:4px">${bt.note}</p>
      </div>`;
    }
    let holdingsHtml = "";
    if (h && h.rows && h.rows.length) {
      const hr = h.rows.map(x => {
        const pnlColor = x.pnl === null ? "" : x.pnl >= 0 ? "color:var(--good)" : "color:var(--critical)";
        return `<tr><td>${x.symbol}</td><td>${x.units}</td><td>${inr(x.buy_price)}</td><td>${x.now===null?"n/a":inr(x.now)}</td><td>${x.value===null?"n/a":inr(x.value)}</td><td style="${pnlColor}">${x.pnl===null?"n/a":inr(x.pnl)+" ("+fmt(x.pnl_pct,1)+"%)"}</td></tr>`;
      }).join("");
      const tColor = h.total_pnl >= 0 ? "color:var(--good)" : "color:var(--critical)";
      holdingsHtml = `<div style="margin:4px 0 14px;padding:12px;border:1px solid var(--border);border-radius:8px;background:var(--surface-2)">
        <div style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--ink-muted);margin-bottom:6px">Your holdings (real money)</div>
        <table><thead><tr><th>ETF</th><th>Qty</th><th>Buy</th><th>Now</th><th>Value</th><th>P&L</th></tr></thead><tbody>${hr}</tbody></table>
        <div style="margin-top:8px;font-size:14px">Invested <b>${inr(h.total_cost)}</b> · now <b>${inr(h.total_value)}</b> · <b style="${tColor}">${inr(h.total_pnl)} (${fmt(h.total_pnl_pct,1)}%)</b></div>
      </div>`;
    }
    etf.innerHTML = `
      <h2>ETF sector momentum ${badge(e.fired)} <span class="muted" style="font-weight:400">— buy-only, lowest capital</span></h2>
      <p style="margin:0 0 10px">Hold (rebalance monthly): <b>${(e.hold||[]).join(", ")}</b></p>
      <table><thead><tr><th>ETF</th><th>Price</th><th>3m</th><th>6m</th><th>Momentum</th><th>Vol</th><th>Trend</th></tr></thead><tbody>${rows}</tbody></table>
      ${plan ? `<div style="margin-top:14px"><div class="muted" style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;margin-bottom:6px">Trade plan — ₹${e.budget_inr} budget, low-vol weighted</div>
        <table><thead><tr><th>Buy</th><th>Limit ≈</th><th>Qty</th><th>Cost</th><th>Weight</th><th>Stop (−${e.trailing_stop_pct}%)</th></tr></thead><tbody>${plan}</tbody></table></div>` : ""}
      <ul class="muted" style="font-size:13px;margin:12px 0 0;padding-left:18px">
        <li><b>Buy:</b> ${rules.buy || ""}</li>
        <li><b>Weighting:</b> ${rules.tilt || ""}</li>
        <li><b>Quantity:</b> ${rules.sizing || ""}</li>
        <li><b>Trend filter:</b> ${rules.trend || ""}</li>
        <li><b>Stop-loss:</b> ${rules.stop || ""}</li>
        <li><b>Sell:</b> ${rules.sell || ""}</li>
        <li><b>Cadence:</b> ${rules.cadence || ""}</li>
      </ul>
      ${btHtml}`;
  } else {
    etf.innerHTML = `<h2>ETF sector momentum ${badge(false)}</h2><p class="muted">${(e.reasons||["unavailable"]).join("; ")}</p>`;
  }
}

function renderBudget(s) {
  const b = s.budget;
  if (!b) { el("budget").innerHTML = ""; return; }
  const usedPct = b.budget ? Math.min(100, 100 * b.loss_used / b.budget) : 0;
  const cls = b.locked ? "critical" : usedPct > 60 ? "warning" : "good";
  el("budget").innerHTML = `
    <div style="display:flex;justify-content:space-between;font-size:13px;margin-bottom:6px">
      <span>Loss budget ${b.locked ? "<b style='color:var(--critical)'>· LOCKED</b>" : ""}</span>
      <span class="mono">${inr(b.loss_used)} used · ${inr(b.remaining)} left of ${inr(b.budget)}</span>
    </div>
    <div class="bar ${cls}"><span style="width:${usedPct}%"></span></div>
    <div class="muted" style="font-size:12px;margin-top:6px">Realized paper P&L: ${inr(b.realized_pnl)}</div>`;
}

function renderJournal(s) {
  const open = s.open_trades || [];
  if (!open.length) { el("journalbody").innerHTML = `<p class="muted" style="font-size:13px">No open paper trades.</p>`; return; }
  const rows = open.map(t => `<tr>
    <td>#${t.id}</td><td>${fmt(t.strike, 0)} PE</td><td>${t.expiry}</td>
    <td>${inr(t.entry_premium, 2)}</td><td>${t.lots}×${t.lot_size}</td><td>${inr(t.cost)}</td>
    <td>${t.open_date}</td></tr>`).join("");
  el("journalbody").innerHTML = `<table><thead><tr>
    <th>ID</th><th>Strike</th><th>Expiry</th><th>Entry</th><th>Qty</th><th>Cost</th><th>Opened</th>
    </tr></thead><tbody>${rows}</tbody></table>`;
}

function renderBacktest(bt) {
  const body = el("backtestcard");
  if (!body) return;
  if (!bt || !bt.ok) {
    body.innerHTML = `<p class="muted">${bt ? bt.reason : "No backtest yet — it grows as the daily scan archives more days."}</p>`;
    return;
  }
  body.innerHTML = `
    <div class="grid" style="margin-bottom:14px">
      ${tile(bt.days_tested, "Days tested")}
      ${tile(bt.total_trades, "Trades")}
      ${tile(pct(bt.hit_rate_pct), "Hit rate")}
      ${tile(inr(bt.net_pnl), "Net P&L")}
      ${tile(inr(bt.expectancy), "Expectancy / trade")}
      ${tile(bt.payoff_ratio === null || bt.payoff_ratio === undefined ? "n/a" : fmt(bt.payoff_ratio, 2) + "×", "Payoff ratio")}
      ${tile(inr(bt.best_trade), "Best trade")}
      ${tile(inr(bt.max_drawdown), "Max drawdown")}
    </div>
    <p class="muted" style="font-size:13px">${bt.note}</p>
    ${equitySVG(bt.equity_curve)}`;
}

function etfEquitySVG(curve) {
  if (!curve || curve.length < 2) return "";
  const W = 960, H = 160, pad = 30;
  const ys = curve.map(p => p.equity);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const sx = i => pad + (W - 2 * pad) * (i / (curve.length - 1));
  const sy = v => H - pad - (H - 2 * pad) * ((v - minY) / ((maxY - minY) || 1));
  const d = curve.map((p, i) => `${i ? "L" : "M"}${sx(i).toFixed(1)},${sy(p.equity).toFixed(1)}`).join(" ");
  const base = sy(1.0);
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="ETF momentum equity curve">
    <line class="axis" x1="${pad}" y1="${base}" x2="${W - pad}" y2="${base}" stroke-dasharray="4 4"/>
    <path class="line" d="${d}"/>
    <text x="${pad}" y="14" fill="var(--ink-muted)" font-size="11">Growth of ₹1 (dashed = starting value)</text>
  </svg>`;
}

function equitySVG(curve) {
  if (!curve || curve.length < 2) return "";
  const W = 960, H = 180, pad = 28;
  const xs = curve.map((_, i) => i), ys = curve.map(p => p.realized_pnl);
  const minY = Math.min(0, ...ys), maxY = Math.max(0, ...ys);
  const sx = i => pad + (W - 2 * pad) * (i / (curve.length - 1));
  const sy = v => H - pad - (H - 2 * pad) * ((v - minY) / ((maxY - minY) || 1));
  const d = curve.map((p, i) => `${i ? "L" : "M"}${sx(i).toFixed(1)},${sy(p.realized_pnl).toFixed(1)}`).join(" ");
  const zero = sy(0);
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="Equity curve of realized paper P&L">
    <line class="axis" x1="${pad}" y1="${zero}" x2="${W - pad}" y2="${zero}" stroke-dasharray="4 4"/>
    <path class="line" d="${d}"/>
    <text x="${pad}" y="16" fill="var(--ink-muted)" font-size="11">Realized P&L (₹) over archived days</text>
  </svg>`;
}

function pbCard(title, status, action, exitRule) {
  const chip = status === "ACT"    ? `<span class="chip pass">● ACT</span>`
    : status === "ADD"             ? `<span class="chip pass">▲ ADD</span>`
    : status === "REDUCE"          ? `<span class="chip" style="background:var(--warning-bg);color:var(--warning);border-color:var(--warning)">▼ REDUCE</span>`
    : status === "WAIT"            ? `<span class="chip wait">○ wait</span>`
    :                                `<span class="chip fail">✗ ${status}</span>`;
  return `<div class="card pb"><div class="pb-head"><span class="pb-title">${title}</span>${chip}</div>
    <div class="pb-action">${action}</div>
    <div class="muted pb-exit">Exit: ${exitRule}</div></div>`;
}

function renderPlaybook(s, st) {
  const cards = [];
  // Tail-risk
  if (s.fired && (s.candidates || []).length) {
    const c = s.candidates[0];
    cards.push(pbCard("Tail-risk put (buy)", "ACT",
      `Buy <b>${fmt(c.strike,0)} PE</b> ${c.expiry} ≈ ₹${fmt(c.premium)} · cost/lot ${inr(c.cost_per_lot)}`,
      "take profit at 3×, or sell on a VIX spike, or time-stop ~2 weeks out"));
  } else {
    cards.push(pbCard("Tail-risk put (buy)", "WAIT", (s.reasons || ["no setup"])[0], "nothing open"));
  }
  // Credit spread
  const cs = st && st.credit_spread;
  if (cs && cs.fired) {
    cards.push(pbCard("Put credit spread (sell)", "ACT",
      `Sell <b>${fmt(cs.short_strike,0)}</b>/buy <b>${fmt(cs.long_strike,0)} PE</b> · credit ${inr(cs.max_profit)}, max loss ${inr(cs.max_loss)}`,
      "buy back ~50% of credit, or manage at the short strike; never hold into expiry"));
  } else {
    cards.push(pbCard("Put credit spread (sell)", "WAIT", (cs && cs.reasons || ["premium not rich"])[0], "—"));
  }
  // Iron condor
  const ic = st && st.iron_condor;
  if (ic && ic.fired) {
    cards.push(pbCard("Iron condor (sell)", "ACT",
      `Shorts <b>${fmt(ic.short_put,0)}P / ${fmt(ic.short_call,0)}C</b> · credit ${inr(ic.max_profit)}, max loss ${inr(ic.max_loss)}`,
      "buy back ~50% of credit; defined risk both sides; never into expiry"));
  } else if (ic) {
    cards.push(pbCard("Iron condor (sell)", "WAIT", (ic.reasons || ["premium not rich"])[0], "—"));
  }
  // Calendar
  const cal = st && st.calendar;
  if (cal && cal.fired) {
    cards.push(pbCard("Calendar spread", "ACT",
      `Sell front <b>${fmt(cal.atm_strike,0)} PE</b>, buy next-month`, "close as front expiry approaches"));
  } else {
    cards.push(pbCard("Calendar spread", "WAIT", "front month not rich vs next", "—"));
  }
  // ETF momentum (buy-only, essentially always actionable)
  const e = st && st.etf_momentum;
  if (e && (e.trade_plan || []).length) {
    const act = e.trade_plan.map(p => `${p.symbol}${p.weight_pct != null ? " " + fmt(p.weight_pct,0) + "%" : ""}`).join(" · ");
    cards.push(pbCard("ETF momentum (buy)", "ACT", `Hold: <b>${act}</b>`,
      `monthly rebalance · a name below its ${e.trend_sma_days||200}-SMA → cash · −${e.trailing_stop_pct}% trailing stop`));
  } else {
    cards.push(pbCard("ETF momentum (buy)", "WAIT", "no ETF data", "—"));
  }
  // Turn-of-the-Month
  const t = st && st.turn_of_month;
  if (t && t.fired) {
    cards.push(pbCard("Turn-of-the-Month (buy)", "ACT", `Hold <b>${t.etf}</b> — in the turn-of-month window`,
      "sell after the first few trading days of next month (back to cash)"));
  } else if (t) {
    cards.push(pbCard("Turn-of-the-Month (buy)", "WAIT", `in cash — next window starts <b>${t.next_window_start || "?"}</b>`,
      "buy the index ETF when the window opens"));
  }
  // BankNIFTY options
  const bn = st && st.banknifty;
  if (bn) {
    const bic = bn.iron_condor || {}, bcs = bn.credit_spread || {};
    if (bic.fired) {
      cards.push(pbCard("BankNIFTY condor", "ACT", `Shorts <b>${fmt(bic.short_put,0)}P / ${fmt(bic.short_call,0)}C</b> · max loss ${inr(bic.max_loss)}`, "defined risk; close ~50%"));
    } else if (bcs.fired) {
      cards.push(pbCard("BankNIFTY credit", "ACT", `Sell <b>${fmt(bcs.short_strike,0)}/buy ${fmt(bcs.long_strike,0)} PE</b> · max loss ${inr(bcs.max_loss)}`, "close ~50% of credit"));
    } else {
      cards.push(pbCard("BankNIFTY options", "WAIT", "premium not rich", "—"));
    }
  }
  // Dip Buy
  const db = st && st.dip_buy;
  if (db && db.fired) {
    const isHC = db.high_conviction;
    const why = db.trigger === "high_conviction"
      ? `HIGH CONV: RSI ${db.rsi14} + VIX fear zone`
      : db.trigger === "rsi_oversold"
      ? `RSI14 ${db.rsi14} (oversold)`
      : `dip ${db.drop_pct}% from ${fmt(db.high_nd,0)} high`;
    cards.push(pbCard(isHC ? "🔴 Dip Buy — HIGH CONVICTION" : "Dip Buy (ETF)", "ACT",
      `Buy <b>${db.units} ${db.etf_symbol}</b> ≈ ${inr(db.cost)} · ${why}`,
      isHC ? "75% win rate; exit +3-5% recovery or 20 days" : "sell when NIFTY recovers entry +3% or after 15 trading days"));
  } else if (db) {
    cards.push(pbCard("Dip Buy (ETF)", "WAIT",
      `no dip yet — NIFTY ${db.drop_pct}% from ${fmt(db.high_nd,0)} rolling high · RSI ${db.rsi14}`,
      "fires on ≥3% dip from 10d high or RSI < 35 + VIX fear"));
  }
  // Seasonal action card
  const ss = st && st.seasonal;
  if (ss && ss.phase) {
    const ssIcon = {Q2_POWER:"🌱",Q4_RECOVERY:"🍂",Q1_DANGER:"❄️",PRE_Q1_WARNING:"⚠️",SEPTEMBER_WEAKNESS:"🍃",NEUTRAL:"☀️"}[ss.phase] || "📅";
    const status = ss.strength === "REDUCE" ? "REDUCE" : ss.strength === "ADD" ? "ADD" : "WAIT";
    const wins = ss.historical_total ? `${ss.historical_wins}/${ss.historical_total} wins · ` : "";
    cards.push(pbCard(
      `${ssIcon} Seasonal — ${ss.month_name}`,
      status,
      `<b>${(ss.phase||"").replace(/_/g," ")}</b> · ${wins}avg ${ss.avg_monthly_return_pct > 0 ? "+" : ""}${ss.avg_monthly_return_pct}%/mo<br>${ss.action}`,
      ss.upcoming || ss.note || "review monthly"
    ));
  }

  // AI lean card
  const m = st && st.ml_engine;
  if (m && m.ok) {
    const shortVerdict = m.direction === "up"
      ? `Lean <b>UP ${m.lean_pct}%</b> (${m.confidence})${m.sizing && m.sizing.rupees > 0 ? ` · deploy ≈ ${inr(m.sizing.rupees)}` : " · edge thin, no size"}`
      : `Lean <b>DOWN ${m.lean_pct}%</b> (${m.confidence}) · hold cash, don't add longs`;
    cards.push(pbCard("🤖 AI lean", m.act ? "ACT" : "WAIT", shortVerdict,
      "ML confidence layer · half-Kelly sizing"));
  }

  // Trend regime card
  const sw = st && st.swing;
  const tr = sw && sw.trend_regime;
  if (tr && tr.regime && tr.regime !== "unknown") {
    const regStatus = tr.regime === "range" ? "WAIT" : "ACT";
    const regLabel = {trending_up:"📈 Trend UP", trending_down:"📉 Trend DOWN", range:"📊 Range"}[tr.regime] || "📈 Trend";
    cards.push(pbCard(regLabel, regStatus,
      `ADX <b>${tr.adx}</b> · ${tr.action}`,
      "regime gauge — picks which strategy family fits now"));
  }

  // RSI-2 swing card (only when it fires — the one with a real edge)
  const r2 = sw && sw.rsi2;
  if (r2 && r2.fired) {
    cards.push(pbCard("📈 RSI-2 swing (buy)", "ACT", r2.action,
      "exit RSI(2) > 70 · modest mean-reversion edge, size small"));
  }

  // Debit spread card (only when fired AND fundable at our capital)
  const lds = st && st.long_debit_spread;
  if (lds && lds.fired && lds.feasible && lds.chosen) {
    const c = lds.chosen;
    const kind = c.kind === "bull_call" ? "Bull call" : "Bear put";
    cards.push(pbCard("🎯 Debit spread (buy)", "ACT",
      `<b>${kind}</b> ${fmt(c.long_strike,0)}/${fmt(c.short_strike,0)} ${c.expiry} · cost=max loss ${inr(c.cost_debit)} · R:R ${c.rr}`,
      "cost is your max loss · follows the AI lean · confirm live spread"));
  }

  el("playbook").innerHTML = cards.join("");
}

function condorHtml(ic, title) {
  if (!ic || !ic.short_put) return `<h2 style="margin-top:0">${title} ${badge(false)}</h2><p class="muted">${(ic && ic.reasons || ["unavailable"]).join("; ")}</p>`;
  return `<h2 style="margin-top:0">${title} ${badge(ic.fired)} <span class="muted" style="font-weight:400">— sell both sides, defined risk</span></h2>
    <p style="margin:0 0 10px">Sell <b>${fmt(ic.short_put,0)} PE</b> + <b>${fmt(ic.short_call,0)} CE</b>; buy ${fmt(ic.long_put,0)}P / ${fmt(ic.long_call,0)}C wings · expiry ${ic.expiry} (${ic.dte}d)</p>
    <table><tbody>
      <tr><td>Net credit (you receive)</td><td>${inr(ic.max_profit)}</td></tr>
      <tr><td><b>Max loss (capital at risk)</b></td><td><b>${inr(ic.max_loss)}</b></td></tr>
      <tr><td>Prob. of profit (≈ stays in range)</td><td>${pct(ic.prob_profit_pct)}</td></tr>
      <tr><td>Profit range (breakevens)</td><td>${fmt(ic.lower_breakeven,0)} – ${fmt(ic.upper_breakeven,0)}</td></tr>
      <tr><td>VRP</td><td>${fmt(ic.vrp,1)} pts</td></tr>
    </tbody></table>
    ${ic.fired
      ? `<div class="warn-note" style="color:var(--good);background:var(--good-bg);border-color:var(--good)">✓ Options rich enough. Profit if the index stays between ${fmt(ic.lower_breakeven,0)}–${fmt(ic.upper_breakeven,0)}; loss capped at ${inr(ic.max_loss)}. Check live prices in Groww.</div>`
      : `<p class="muted" style="font-size:13px;margin-top:10px">Not firing — ${(ic.reasons||[]).join("; ")}.</p>`}`;
}

function renderCondor(st) {
  el("strat-condor").innerHTML = condorHtml(st && st.iron_condor, "Iron condor (NIFTY)");
}

function renderMarketContext(st) {
  const box = el("market-context");
  if (!box) return;
  const ms = st && st.market_state;
  const db = st && st.dip_buy;

  const regimeColor = {overbought: "var(--critical)", uptrend: "var(--good)", neutral: "#b8961a",
    downtrend: "var(--warning)", oversold: "var(--good)", unknown: "var(--ink-muted)"};
  const regimeIcon = {overbought: "🔴", uptrend: "🟢", neutral: "🟡", downtrend: "🟠", oversold: "🟣"};

  let msHtml = `<p class="muted">Market state unavailable.</p>`;
  if (ms && ms.ok) {
    const r = ms.regime || "unknown";
    const divWarn = ms.vix_divergence
      ? `<div class="warn-note" style="margin-top:10px">⚠️ <b>VIX Divergence:</b> NIFTY is near its data high (${ms.from_high_pct > 0 ? "+" : ""}${ms.from_high_pct}%) but India VIX is at the <b>${ms.vix_pct}th percentile</b> — institutions are buying protection despite the rally. Classic "smart money divergence." Action: set a 5% trailing stop on existing ETF positions; don't add aggressively at this level.</div>`
      : "";
    msHtml = `
      <div style="display:flex;gap:24px;flex-wrap:wrap;align-items:flex-start">
        <div>
          <div style="font-size:28px;font-weight:700;color:${regimeColor[r]}">${regimeIcon[r] || ""} ${r.toUpperCase()}</div>
          <div class="muted" style="font-size:12px;margin-top:2px">RSI14 regime</div>
        </div>
        <table style="margin:0;min-width:220px"><tbody>
          <tr><td>RSI 14-day</td><td><b>${ms.rsi14 ?? "—"}</b></td></tr>
          <tr><td>NIFTY</td><td>${fmt(ms.curr,0)}</td></tr>
          <tr><td>SMA 50-day</td><td>${fmt(ms.sma50,0)} <span class="muted">${ms.above_sma50 ? "✓ above" : "✗ below"}</span></td></tr>
          <tr><td>From data high</td><td>${ms.from_high_pct > 0 ? "+" : ""}${ms.from_high_pct}%</td></tr>
          <tr><td>10-day return</td><td>${ms.ret10d_pct != null ? (ms.ret10d_pct > 0 ? "+" : "") + ms.ret10d_pct + "%" : "—"}</td></tr>
          ${ms.vix_pct != null ? `<tr><td>India VIX pctile</td><td>${ms.vix_pct}th</td></tr>` : ""}
        </tbody></table>
        <div style="max-width:360px"><b>Action:</b> ${ms.action}</div>
      </div>
      ${divWarn}`;
  }

  let dbHtml = "";
  if (db) {
    if (db.fired) {
      const isHC = db.high_conviction;
      const why = db.trigger === "high_conviction"
        ? `HIGH CONV: RSI ${db.rsi14} + VIX fear zone`
        : db.trigger === "rsi_oversold"
        ? `RSI14 ${db.rsi14} (oversold < 35)`
        : `dip ${db.drop_pct}% from ${fmt(db.high_nd,0)} rolling high`;
      const style = isHC
        ? "color:var(--critical);background:#3d1a1a;border-color:var(--critical)"
        : "color:var(--good);background:var(--good-bg);border-color:var(--good)";
      dbHtml = `
        <div style="border-top:1px solid var(--border);margin:14px 0 10px"></div>
        <div class="warn-note" style="${style}">
          ${isHC ? "🔴" : "🟢"} <b>Dip Buy signal — ${isHC ? "HIGH CONVICTION ACT" : "ACT"}:</b> ${why} · Buy <b>${db.units} ${db.etf_symbol}</b> ≈ ${inr(db.cost)} (RSI ${db.rsi14}).<br>
          ${isHC ? "75% win rate · avg +8%/60d on this signal · exit +3-5% recovery or 20 days" : "Exit when NIFTY recovers entry +3% or after 15 trading days."}
        </div>`;
    } else {
      dbHtml = `
        <div style="border-top:1px solid var(--border);margin:14px 0 10px"></div>
        <p style="margin:0"><span class="chip wait">○ Dip Buy: waiting</span> NIFTY is <b>${db.drop_pct}%</b> from ${fmt(db.high_nd,0)} rolling high · RSI ${db.rsi14}. Fires on ≥3% dip or RSI < 35.</p>`;
    }
  }

  const ss = st && st.seasonal;
  let ssHtml = "";
  if (ss && ss.phase) {
    const sIcon = {Q2_POWER:"🌱",Q4_RECOVERY:"🍂",Q1_DANGER:"❄️",PRE_Q1_WARNING:"⚠️",SEPTEMBER_WEAKNESS:"🍃",NEUTRAL:"☀️"}[ss.phase] || "📅";
    const sColor = {Q2_POWER:"var(--good)",Q1_DANGER:"var(--critical)",PRE_Q1_WARNING:"var(--warning)",SEPTEMBER_WEAKNESS:"var(--warning)",Q4_RECOVERY:"var(--good)",NEUTRAL:"var(--ink-muted)"}[ss.phase] || "var(--ink)";
    const winRate = ss.historical_total ? `${ss.historical_wins}/${ss.historical_total} wins · ` : "";
    ssHtml = `
      <div style="border-top:1px solid var(--border);margin:14px 0 10px"></div>
      <div style="display:flex;align-items:flex-start;gap:12px;flex-wrap:wrap">
        <div style="font-size:22px;font-weight:700;color:${sColor}">${sIcon} ${(ss.phase||"").replace(/_/g," ")}</div>
        <div>
          <div style="font-size:13px;color:${sColor};font-weight:600">${ss.month_name} — ${winRate}avg ${ss.avg_monthly_return_pct > 0 ? "+" : ""}${ss.avg_monthly_return_pct}%/mo</div>
          <div style="font-size:13px;margin-top:3px">${ss.action}</div>
          ${ss.upcoming ? `<div class="muted" style="font-size:12px;margin-top:3px">Next: ${ss.upcoming}</div>` : ""}
          <div class="muted" style="font-size:11px;margin-top:4px">${ss.note}</div>
        </div>
      </div>`;
  }

  const notes = (st && st.notes) || [];
  const notesHtml = notes.length
    ? `<div style="border-top:1px solid var(--border);margin:14px 0 0;padding-top:10px">
        ${notes.map(n => `<div class="muted" style="font-size:12px">ℹ️ ${n}</div>`).join("")}
       </div>`
    : "";

  box.innerHTML = msHtml + dbHtml + ssHtml + notesHtml;
}

function renderEngine(st) {
  const box = el("ai-engine");
  if (!box) return;
  const m = st && st.ml_engine;
  if (!m || !m.ok) {
    box.innerHTML = `<p class="muted">AI engine unavailable${m && m.reason ? " — " + m.reason : ""}.</p>`;
    return;
  }
  const up = m.direction === "up";
  const dirColor = up ? "var(--good)" : "var(--warning)";
  const arrow = up ? "▲" : "▼";
  const confChip = m.confidence === "high"
    ? `<span class="chip pass">● high confidence</span>`
    : m.confidence === "medium"
    ? `<span class="chip" style="background:var(--warning-bg);color:var(--warning);border-color:var(--warning)">● medium confidence</span>`
    : `<span class="chip" style="background:var(--surface-3);color:var(--ink-2);border-color:var(--border)">○ low confidence</span>`;

  const pm = m.per_model || {};
  const logitPct = pm.logit != null ? (pm.logit * 100).toFixed(0) + "%" : "—";
  const gbmPct = pm.gbm != null ? (pm.gbm * 100).toFixed(0) + "%" : "—";

  const bt = m.backtest || {};
  const accPct = bt.accuracy != null ? (bt.accuracy * 100).toFixed(1) + "%" : "—";
  const edgePct = bt.edge_vs_coinflip != null ? (bt.edge_vs_coinflip * 100).toFixed(1) : "—";

  const sb = m.scoreboard || {};
  let sbHtml;
  if (sb.ok) {
    const liveAccPct = sb.live_accuracy != null ? (sb.live_accuracy * 100).toFixed(1) + "%" : "—";
    const trustColor = sb.trust >= 1 ? "var(--good)" : sb.trust >= 0.6 ? "var(--warning)" : "var(--critical)";
    sbHtml = `
      <table style="margin:0;min-width:240px"><tbody>
        <tr><td>Live accuracy (last ${sb.n})</td><td><b>${liveAccPct}</b> <span class="muted">vs backtest ${accPct}</span></td></tr>
        <tr><td>Live Brier</td><td>${sb.live_brier != null ? sb.live_brier.toFixed(3) : "—"} <span class="muted">vs ${sb.backtest_brier != null ? sb.backtest_brier.toFixed(3) : "—"}</span></td></tr>
        <tr><td>Trust multiplier</td><td style="color:${trustColor}"><b>${sb.trust != null ? sb.trust.toFixed(2) + "×" : "—"}</b></td></tr>
      </tbody></table>`;
  } else {
    sbHtml = `<p class="muted" style="font-size:13px;margin:0">Scoreboard warming up — predictions resolve after ${m.horizon_days} trading days (${sb.reason || "none yet"}).</p>`;
  }

  const szr = m.sizing || {};
  const sizingHtml = (szr.rupees > 0)
    ? `<div class="warn-note" style="color:var(--good);background:var(--good-bg);border-color:var(--good)">Suggested deploy: <b>${inr(szr.rupees)}</b> (${(szr.fraction * 100).toFixed(1)}% of capital — half-Kelly × confidence × live-trust, capped at ${(szr.capped_at * 100).toFixed(0)}%).</div>`
    : `<p class="muted" style="font-size:13px;margin:8px 0 0">No size — ${up ? "edge too thin to deploy; wait for a clearer read." : "a down lean is a stay-out, not a short. Hold cash / don't add longs."}</p>`;

  box.innerHTML = `
    <div style="display:flex;gap:24px;flex-wrap:wrap;align-items:flex-start">
      <div>
        <div style="font-size:28px;font-weight:700;color:${dirColor}">${arrow} LEAN ${m.direction.toUpperCase()} ${m.lean_pct}%</div>
        <div style="margin-top:6px">${confChip}</div>
        <div class="muted" style="font-size:12px;margin-top:4px">P(up ${m.horizon_days}d) = ${(m.prob_up * 100).toFixed(1)}%</div>
      </div>
      <table style="margin:0;min-width:240px"><tbody>
        <tr><td>Model agreement</td><td>logit ${logitPct} vs gbm ${gbmPct} <span class="muted">(spread ${(m.model_spread * 100).toFixed(1)})</span></td></tr>
        <tr><td>Trained on</td><td>${m.n_train} days</td></tr>
      </tbody></table>
    </div>
    <div style="margin-top:12px;font-size:14px"><b>Verdict:</b> ${m.verdict}</div>
    ${sizingHtml}
    <div style="border-top:1px solid var(--border);margin:14px 0 10px"></div>
    <div style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--ink-muted);margin-bottom:6px">Honest scorecard — out-of-sample walk-forward backtest</div>
    <table style="margin:0"><tbody>
      <tr><td>Accuracy</td><td><b>${accPct}</b> <span class="muted">vs 50.0% coin-flip</span></td></tr>
      <tr><td>Edge over coin-flip</td><td>${edgePct > 0 ? "+" : ""}${edgePct} pts</td></tr>
      <tr><td>AUC</td><td>${bt.auc != null ? bt.auc.toFixed(3) : "—"} <span class="muted">(0.5 = no skill)</span></td></tr>
      <tr><td>Brier score</td><td>${bt.brier != null ? bt.brier.toFixed(3) : "—"} <span class="muted">(0.25 = useless, lower is better)</span></td></tr>
      <tr><td>Out-of-sample predictions</td><td>${bt.n_oos ?? "—"}</td></tr>
    </tbody></table>
    <p class="muted" style="font-size:12px;margin:8px 0 0">This is a <b>weak directional lean</b>, not a crystal ball. Its value is sizing discipline + filtering rule signals, not standalone prediction.</p>
    <div style="border-top:1px solid var(--border);margin:14px 0 10px"></div>
    <div style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--ink-muted);margin-bottom:6px">Live scoreboard — tracking real predictions vs outcomes</div>
    ${sbHtml}`;
}

function renderSeasonalCalendar(ss) {
  const box = el("seasonal-calendar");
  if (!box) return;
  if (!ss || !ss.month) {
    box.innerHTML = `<p class="muted">Seasonal data unavailable.</p>`;
    return;
  }

  // 3-year historical stats baked in (matches seasonal_signal() in strategies.py)
  const MONTHS = [
    {mo:1,  name:"Jan", avg:-1.4, wins:0, total:3, phase:"Q1_DANGER"},
    {mo:2,  name:"Feb", avg:-1.4, wins:2, total:3, phase:"Q1_DANGER"},
    {mo:3,  name:"Mar", avg:-1.3, wins:1, total:3, phase:"Q1_DANGER"},
    {mo:4,  name:"Apr", avg:+3.8, wins:3, total:3, phase:"Q2_POWER"},
    {mo:5,  name:"May", avg:-0.4, wins:1, total:3, phase:"NEUTRAL"},
    {mo:6,  name:"Jun", avg:+2.8, wins:3, total:3, phase:"Q2_POWER"},
    {mo:7,  name:"Jul", avg:+0.6, wins:2, total:3, phase:"NEUTRAL"},
    {mo:8,  name:"Aug", avg:-0.8, wins:1, total:3, phase:"NEUTRAL"},
    {mo:9,  name:"Sep", avg:-1.3, wins:1, total:3, phase:"SEPTEMBER_WEAKNESS"},
    {mo:10, name:"Oct", avg:+0.1, wins:2, total:3, phase:"Q4_RECOVERY"},
    {mo:11, name:"Nov", avg:+3.8, wins:2, total:2, phase:"Q4_RECOVERY"},
    {mo:12, name:"Dec", avg:+1.5, wins:1, total:3, phase:"PRE_Q1_WARNING"},
  ];

  const phaseColor = {
    Q2_POWER: {bg:"rgba(70,197,134,0.15)", text:"var(--good)", border:"var(--good)"},
    Q4_RECOVERY: {bg:"rgba(70,197,134,0.08)", text:"var(--good)", border:"var(--border)"},
    Q1_DANGER: {bg:"rgba(229,115,106,0.15)", text:"var(--critical)", border:"var(--critical)"},
    PRE_Q1_WARNING: {bg:"rgba(224,169,74,0.12)", text:"var(--warning)", border:"var(--warning)"},
    SEPTEMBER_WEAKNESS: {bg:"rgba(224,169,74,0.08)", text:"var(--warning)", border:"var(--border)"},
    NEUTRAL: {bg:"rgba(0,0,0,0.03)", text:"var(--ink-muted)", border:"var(--border)"},
  };

  const cells = MONTHS.map(m => {
    const isCurrent = m.mo === ss.month;
    const c = phaseColor[m.phase] || phaseColor.NEUTRAL;
    const dots = Array.from({length: m.total}, (_, i) => i < m.wins ? "●" : "○").join("");
    return `<div style="
        flex:1;min-width:52px;padding:8px 6px;text-align:center;
        background:${isCurrent ? c.bg : "transparent"};
        border:${isCurrent ? `2px solid ${c.border}` : "1px solid var(--border)"};
        border-radius:7px;
        ${isCurrent ? "box-shadow:0 0 0 2px " + c.border + "22;" : ""}
      ">
      <div style="font-size:11px;font-weight:${isCurrent ? 700 : 500};color:${isCurrent ? c.text : "var(--ink-2)"};text-transform:uppercase;letter-spacing:.04em">${m.name}</div>
      <div style="font-size:15px;font-weight:700;color:${c.text};margin:3px 0;line-height:1">${m.avg > 0 ? "+" : ""}${m.avg}%</div>
      <div style="font-size:10px;letter-spacing:.05em;color:${c.text};opacity:0.75">${dots}</div>
    </div>`;
  }).join("");

  const phaseKey = [
    {icon:"❄️", label:"Q1 danger", months:"Jan–Mar"},
    {icon:"🌱", label:"Q2 power", months:"Apr, Jun"},
    {icon:"🍃", label:"Sep weak", months:"Sep"},
    {icon:"🍂", label:"Q4 recovery", months:"Oct–Nov"},
    {icon:"⚠️", label:"Pre-Q1 warning", months:"Dec"},
  ].map(k => `<span style="font-size:12px;color:var(--ink-muted)">${k.icon} <b>${k.label}</b> (${k.months})</span>`).join("  ·  ");

  box.innerHTML = `
    <div style="display:flex;gap:5px;overflow-x:auto;padding-bottom:6px">${cells}</div>
    <div style="margin-top:12px;line-height:2">${phaseKey}</div>
    <p class="muted" style="font-size:12px;margin:10px 0 0">
      3-year sample (2024–2026). Current month <b>${ss.month_name}</b>.
      Q1 avoidance = <b>+18.6% edge</b> over buy-and-hold.
      April 1 re-entry is the single highest-edge trade of the year.
    </p>`;
}

function renderSwing(st, swingBt) {
  const box = el("swing");
  if (!box) return;
  const sw = st && st.swing;
  if (!sw) { box.innerHTML = `<p class="muted">Swing data unavailable.</p>`; return; }

  // Trend regime headline
  const tr = sw.trend_regime || {};
  const regColor = {trending_up:"var(--good)", trending_down:"var(--critical)", range:"var(--ink-muted)", unknown:"var(--ink-muted)"}[tr.regime] || "var(--ink)";
  const regArrow = {trending_up:"📈", trending_down:"📉", range:"📊", unknown:"❔"}[tr.regime] || "";
  const regHtml = tr.regime ? `
    <div style="display:flex;gap:20px;flex-wrap:wrap;align-items:flex-start">
      <div>
        <div style="font-size:24px;font-weight:700;color:${regColor}">${regArrow} ${(tr.regime||"").replace(/_/g," ").toUpperCase()}</div>
        <div class="muted" style="font-size:12px;margin-top:2px">ADX ${tr.adx ?? "—"} · close ${fmt(tr.close,0)} vs 200-SMA ${fmt(tr.sma200,0)}</div>
      </div>
      <div style="max-width:420px;font-size:14px">${tr.action || ""}</div>
    </div>` : `<p class="muted">Trend regime unavailable.</p>`;

  // RSI-2 (real edge) and IBS (dead — informational)
  const r2 = sw.rsi2 || {};
  const ib = sw.ibs || {};
  const r2Chip = r2.fired ? `<span class="chip pass">● ACT</span>` : `<span class="chip wait">○ wait</span>`;
  const r2Html = `<div style="margin-top:4px;${r2.fired ? "color:var(--good)" : ""}">
    ${r2Chip} <b>RSI-2</b> — ${r2.action || "n/a"}</div>`;
  const ibHtml = `<div style="margin-top:8px;color:var(--ink-muted)">
    <span class="chip" style="background:var(--surface-3);color:var(--ink-2);border-color:var(--border)">○ info</span>
    <b>IBS</b> — ${ib.action || "n/a"}
    <span style="font-size:11px">⚠ backtest shows ~no edge on NIFTY — informational only</span></div>`;

  // Decay table
  let decay = "";
  if (swingBt && swingBt.ok) {
    const row = (name, b) => {
      const seg = s => b && b[s] && b[s].trades ? `${b[s].total_return_pct > 0 ? "+" : ""}${b[s].total_return_pct}% <span class="muted">(${b[s].win_rate_pct}% win, ${b[s].trades}t)</span>` : "—";
      const bh = b && b.full ? `${b.full.buy_hold_pct > 0 ? "+" : ""}${b.full.buy_hold_pct}%` : "—";
      return `<tr><td><b>${name}</b></td><td>${seg("full")}</td><td>${seg("first_half")}</td><td>${seg("second_half")}</td><td class="muted">${bh}</td></tr>`;
    };
    decay = `
      <div style="border-top:1px solid var(--border);margin:14px 0 10px"></div>
      <div style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--ink-muted);margin-bottom:6px">Edge decay — backtest split in half (${swingBt.window})</div>
      <table style="margin:0"><thead><tr><th>Strategy</th><th>Full</th><th>First half</th><th>Second half</th><th>Buy &amp; hold</th></tr></thead><tbody>
        ${row("RSI-2", swingBt.rsi2)}
        ${row("IBS", swingBt.ibs)}
      </tbody></table>
      <p class="muted" style="font-size:12px;margin:8px 0 0">Split in half so edge decay is visible. <b>IBS is dead on NIFTY</b>; RSI-2 holds a modest edge. This is why we lean on neither heavily — they're tactical adds, filtered by the AI lean and sized small.</p>`;
  }

  box.innerHTML = regHtml +
    `<div style="border-top:1px solid var(--border);margin:14px 0 10px"></div>
     <div style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--ink-muted);margin-bottom:6px">Mean-reversion swing signals</div>` +
    r2Html + ibHtml + decay;
}

function renderMoreOptions(st) {
  const box = el("more-options");
  if (!box) return;
  const lds = st && st.long_debit_spread;
  const ifly = st && st.iron_fly;
  const cc = st && st.chain_context;

  // Long debit spread (fundable)
  let ldsHtml;
  if (lds && lds.fired && lds.chosen) {
    const c = lds.chosen;
    const kind = c.kind === "bull_call" ? "Bull call" : "Bear put";
    const feasBadge = lds.feasible
      ? `<span class="chip pass">fundable ✓</span>`
      : `<span class="chip" style="background:var(--warning-bg);color:var(--warning);border-color:var(--warning)">cost > capital</span>`;
    ldsHtml = `<h2 style="margin:0 0 6px">Long debit spread ${feasBadge}</h2>
      <p style="margin:0"><b>${kind}</b> — buy ${fmt(c.long_strike,0)} / sell ${fmt(c.short_strike,0)} · ${c.expiry} (${c.dte}d)</p>
      <table style="margin:6px 0 0"><tbody>
        <tr><td>Cost (= max loss)</td><td><b>${inr(c.cost_debit)}</b></td></tr>
        <tr><td>Max profit</td><td>${inr(c.max_profit)}</td></tr>
        <tr><td>Reward : risk</td><td>${c.rr}×</td></tr>
      </tbody></table>
      <p class="muted" style="font-size:12px;margin:8px 0 0">Direction follows the AI lean (${lds.ml_direction || "n/a"}). Cost is your entire risk — fundable at your capital. EOD prices; confirm the live spread in the broker.</p>`;
  } else {
    ldsHtml = `<h2 style="margin:0 0 6px">Long debit spread ${badge(false)}</h2>
      <p class="muted" style="font-size:13px;margin:0">No debit-spread setup — needs the published chain (evening scan) and a clear AI lean.</p>`;
  }

  // Iron fly (signal-only at our capital)
  let iflyHtml;
  if (ifly && (ifly.credit != null)) {
    const flyBadge = ifly.feasible
      ? `<span class="chip pass">fundable</span>`
      : `<span class="chip" style="background:var(--warning-bg);color:var(--warning);border-color:var(--warning)">SIGNAL-ONLY</span>`;
    iflyHtml = `<h2 style="margin:0 0 6px">Iron fly ${flyBadge}</h2>
      <p style="margin:0">Sell ${fmt(ifly.short_strike,0)} straddle · wings ${(ifly.wings||[]).map(w=>fmt(w,0)).join(" / ")} · ${ifly.expiry||""}</p>
      <p style="margin:4px 0 0">Credit ${inr(ifly.credit)} · <b>max loss ${inr(ifly.max_loss)}</b></p>
      <div class="warn-note" style="margin-top:8px">Needs ~${inr(ifly.margin_needed)} margin — <b>educational only at ₹20k</b>, not a trade you can place. Real volatility-premium edge, but undefined until wings; shown for learning.</div>`;
  } else {
    iflyHtml = `<h2 style="margin:0 0 6px">Iron fly ${badge(false)}</h2>
      <p class="muted" style="font-size:13px;margin:0">No iron-fly reading — needs the published option chain (evening scan).</p>`;
  }

  // Chain context (folklore)
  let ccHtml;
  if (cc && (cc.pcr != null || cc.max_pain != null)) {
    ccHtml = `<div style="padding:12px;border:1px dashed var(--border);border-radius:8px;background:var(--surface-2);color:var(--ink-muted)">
      <div style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;margin-bottom:6px">Chain context — mood gauge only</div>
      <div style="font-size:14px;color:var(--ink-2)">PCR <b>${cc.pcr ?? "—"}</b> (${cc.pcr_read || "—"}) · Max-pain <b>${fmt(cc.max_pain,0)}</b> vs spot ${fmt(cc.spot,0)}</div>
      <p style="font-size:11px;margin:8px 0 0">${cc.label || ""}</p>
    </div>`;
  } else {
    ccHtml = "";
  }

  box.innerHTML = ldsHtml +
    `<div style="border-top:1px solid var(--border);margin:14px 0"></div>` + iflyHtml +
    (ccHtml ? `<div style="border-top:1px solid var(--border);margin:14px 0"></div>` + ccHtml : "");
}

function renderBankNifty(st) {
  const bn = st && st.banknifty;
  const box = el("strat-banknifty");
  if (!bn) { box.innerHTML = `<p class="muted">BankNIFTY data not available.</p>`; return; }
  const cs = bn.credit_spread || {};
  const csHtml = cs.short_strike
    ? `<h2 style="margin:0 0 6px">BankNIFTY credit spread ${badge(cs.fired)}</h2>
       <p style="margin:0">Sell ${fmt(cs.short_strike,0)}/buy ${fmt(cs.long_strike,0)} PE · credit ${inr(cs.max_profit)} · <b>max loss ${inr(cs.max_loss)}</b> · PoP ${pct(cs.prob_profit_pct)}${cs.fired ? "" : ` — wait (${(cs.reasons||[])[0]||""})`}</p>`
    : `<h2 style="margin:0 0 6px">BankNIFTY credit spread ${badge(false)}</h2><p class="muted">${(cs.reasons||["unavailable"]).join("; ")}</p>`;
  box.innerHTML = `${csHtml}
    <div style="border-top:1px solid var(--border);margin:12px 0"></div>
    ${condorHtml(bn.iron_condor, "BankNIFTY iron condor")}
    <p class="muted" style="font-size:12px;margin-top:8px">BankNIFTY spot ${bn.spot ? fmt(bn.spot,0) : "n/a"}. Lot ${bn.lot}. Higher IV = fatter premium, but each spread ties up more ₹ — size accordingly.</p>`;
}

function renderTom(st) {
  const el2 = el("strat-tom");
  const t = st && st.turn_of_month;
  if (!t || !t.backtest) { el2.innerHTML = `<p class="muted">${(t && t.reasons || ["unavailable"]).join("; ")}</p>`; return; }
  const b = t.backtest;
  el2.innerHTML = `
    <h2 style="margin-top:0">Turn-of-the-Month ${badge(t.fired)}</h2>
    <p style="margin:0 0 6px">${t.fired ? `🟢 <b>In the window today</b> — hold <b>${t.etf}</b>.` : `⚪ In cash — next window starts <b>${t.next_window_start||"?"}</b>.`}</p>
    <p class="muted" style="font-size:13px;margin:0 0 12px">Window: ${t.window}. In the market only <b>${fmt(t.in_market_pct,0)}%</b> of days.</p>
    <div class="muted" style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;margin-bottom:6px">${b.days}-day NIFTY backtest — ToM vs buy &amp; hold</div>
    <table><thead><tr><th>Metric</th><th>Turn-of-Month ★</th><th>Buy &amp; hold NIFTY</th></tr></thead><tbody>
      <tr><td>Total return</td><td><b>${fmt(b.tom.total_return_pct,1)}%</b></td><td>${fmt(b.buyhold.total_return_pct,1)}%</td></tr>
      <tr><td>CAGR</td><td>${fmt(b.tom.cagr_pct,1)}%</td><td>${fmt(b.buyhold.cagr_pct,1)}%</td></tr>
      <tr><td><b>Max drawdown</b></td><td style="color:var(--good)"><b>${fmt(b.tom.max_drawdown_pct,1)}%</b></td><td style="color:var(--critical)">${fmt(b.buyhold.max_drawdown_pct,1)}%</td></tr>
    </tbody></table>
    <p class="muted" style="font-size:12px;margin-top:8px">${t.note}</p>`;
}

function holdingsHtml(h, genIso, live) {
  const hr = h.rows.map(x => {
    const col = x.pnl == null ? "" : x.pnl >= 0 ? "color:var(--good)" : "color:var(--critical)";
    const dot = x._live ? ' <span style="color:var(--good)">●</span>' : "";
    return `<tr><td>${x.symbol}${dot}</td><td>${x.units}</td><td>${inr(x.buy_price)}</td><td>${x.now==null?"n/a":inr(x.now)}</td><td>${x.value==null?"n/a":inr(x.value)}</td><td style="${col}">${x.pnl==null?"n/a":inr(x.pnl)+" ("+fmt(x.pnl_pct,1)+"%)"}</td></tr>`;
  }).join("");
  const tCol = h.total_pnl >= 0 ? "color:var(--good)" : "color:var(--critical)";
  let stamp = "";
  if (live && live.as_of) {
    const t = new Date(live.as_of * 1000).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit" });
    stamp = `<div style="font-size:12px;margin-top:4px;color:var(--good);font-weight:600">● LIVE — ${t} IST (live quotes via Yahoo; reload to refresh). Still verify in Groww before trading.</div>`;
  } else {
    const gen = genIso ? new Date(genIso) : null;
    if (gen) {
      const mins = Math.round((Date.now() - gen) / 60000);
      const ageStr = mins < 60 ? `${mins} min ago` : `${Math.round(mins / 60)}h ago`;
      const hhmm = gen.toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", day: "2-digit", month: "short" });
      const stale = mins > 90;
      stamp = `<div style="font-size:12px;margin-top:4px;${stale ? "color:var(--critical);font-weight:600" : "color:var(--ink-muted)"}">`
        + `${stale ? "⚠️ " : ""}Snapshot ${hhmm} IST (${ageStr}) — fetching live prices…</div>`;
    }
  }
  return `<div style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--ink-muted);margin-bottom:6px">ETF holdings (real money)</div>
    <table><thead><tr><th>ETF</th><th>Qty</th><th>Buy</th><th>Now</th><th>Value</th><th>P&L</th></tr></thead><tbody>${hr}</tbody></table>
    <div style="margin-top:8px;font-size:14px">Invested <b>${inr(h.total_cost)}</b> · now <b>${inr(h.total_value)}</b> · <b style="${tCol}">${inr(h.total_pnl)} (${fmt(h.total_pnl_pct,1)}%)</b></div>
    ${stamp}`;
}

async function refreshLivePnl(h) {
  const box = el("holdings-block");
  if (!box || !h || !h.rows || !h.rows.length) return;
  try {
    const syms = h.rows.map(r => r.symbol).join(",");
    const r = await fetch(`${WORKER_BASE}/prices?symbols=${encodeURIComponent(syms)}`);
    const d = await r.json();
    if (!d || !d.ok || !d.prices) return;
    let totalCost = 0, totalVal = 0, any = false;
    const rows = h.rows.map(x => {
      const p = d.prices[x.symbol];
      const now = p ? p.price : x.now;
      const cost = x.buy_price * x.units;
      const val = now == null ? null : now * x.units;
      totalCost += cost;
      totalVal += (val == null ? (x.value || 0) : val);
      if (p) any = true;
      const pnl = val == null ? x.pnl : val - cost;
      const pnlPct = (val != null && cost) ? (pnl / cost * 100) : x.pnl_pct;
      return { ...x, now, value: val, pnl, pnl_pct: pnlPct, _live: !!p };
    });
    if (!any) return;  // keep snapshot if the proxy gave nothing
    const totalPnl = totalVal - totalCost;
    const live = { ...h, rows, total_cost: totalCost, total_value: totalVal,
                   total_pnl: totalPnl, total_pnl_pct: totalCost ? totalPnl / totalCost * 100 : 0 };
    box.innerHTML = holdingsHtml(live, null, { as_of: d.as_of });
  } catch (e) { /* keep the snapshot on any failure */ }
}

function renderPositions(s, st) {
  const parts = [];
  const syms = ((st && st.etf_momentum && st.etf_momentum.ranked) || []).map(r => r.symbol);
  const symOptions = syms.map(x => `<option value="${x}">`).join("");
  const h = st && st.etf_momentum && st.etf_momentum.holdings;
  if (h && h.rows && h.rows.length) {
    parts.push(`<div id="holdings-block">${holdingsHtml(h, st && st.generated_at, null)}</div>`);
  } else {
    parts.push(`<p class="muted" style="font-size:13px">No ETF holdings logged yet.</p>`);
  }
  // options paper journal + budget
  const b = s.budget || {};
  const open = s.open_trades || [];
  let opt = `<div style="font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--ink-muted);margin:4px 0 6px">Options paper journal</div>`;
  if (open.length) {
    opt += `<table><thead><tr><th>ID</th><th>Strike</th><th>Expiry</th><th>Entry</th><th>Qty</th></tr></thead><tbody>` +
      open.map(t => `<tr><td>#${t.id}</td><td>${fmt(t.strike,0)} PE</td><td>${t.expiry}</td><td>${inr(t.entry_premium,2)}</td><td>${t.lots}×${t.lot_size}</td></tr>`).join("") + `</tbody></table>`;
  } else {
    opt += `<p class="muted" style="font-size:13px">No open paper trades.</p>`;
  }
  if (b.budget) {
    const usedPct = Math.min(100, 100 * (b.loss_used||0) / b.budget);
    const cls = b.locked ? "critical" : usedPct > 60 ? "warning" : "good";
    opt += `<div style="font-size:13px;margin:6px 0 4px">Loss budget: ${inr(b.loss_used)} used · ${inr(b.remaining)} left of ${inr(b.budget)}${b.locked ? " <b style='color:var(--critical)'>(LOCKED)</b>" : ""}</div>
      <div class="bar ${cls}"><span style="width:${usedPct}%"></span></div>`;
  }
  parts.push(opt);
  parts.push(`<p class="muted" style="font-size:12px;margin-top:4px">Options are paper, auto-logged. Log real ETF trades below (or via <code>scripts/holdings.py</code>).</p>
    <div style="margin-top:10px">
      <button id="logtoggle" class="btn btn-ghost">➕ Log a trade</button>
      <div id="logform" style="display:none;margin-top:10px;padding:12px;border:1px solid var(--border);border-radius:8px;background:var(--surface-2)">
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
          <select id="log-action" class="fld"><option value="buy">Buy</option><option value="sell">Sell</option></select>
          <input id="log-symbol" class="fld" list="log-symlist" placeholder="SYMBOL" style="width:150px">
          <input id="log-units" class="fld" type="number" min="1" step="1" placeholder="units" style="width:90px">
          <input id="log-price" class="fld" type="number" min="0" step="0.01" placeholder="price" style="width:110px">
          <button id="log-submit" class="btn">Save</button>
        </div>
        <datalist id="log-symlist">${symOptions}</datalist>
        <div id="log-msg" class="muted" style="font-size:13px;margin-top:8px"></div>
      </div>
    </div>`);
  el("positions").innerHTML = parts.join('<hr style="border:none;border-top:1px solid var(--border);margin:14px 0">');
  wireLogForm();
  if (h && h.rows && h.rows.length) refreshLivePnl(h);  // upgrade snapshot → live quotes
}

function wireLogForm() {
  const toggle = el("logtoggle");
  if (!toggle) return;
  toggle.onclick = () => {
    const f = el("logform");
    f.style.display = f.style.display === "none" ? "block" : "none";
  };
  const submit = el("log-submit");
  submit.onclick = async () => {
    const action = el("log-action").value;
    const symbol = (el("log-symbol").value || "").trim().toUpperCase();
    const units = el("log-units").value;
    const price = el("log-price").value;
    const msg = el("log-msg");
    if (!symbol || !units || !price) { msg.textContent = "Fill symbol, units and price."; return; }
    let key = localStorage.getItem("nts_key");
    if (!key) { key = prompt("Enter your WEBHOOK_SECRET (stored in this browser):"); if (!key) return; localStorage.setItem("nts_key", key.trim()); }
    submit.disabled = true; msg.textContent = "Logging…";
    try {
      const u = `${WORKER_BASE}/log?key=${encodeURIComponent(key.trim())}&action=${action}&symbol=${encodeURIComponent(symbol)}&units=${encodeURIComponent(units)}&price=${encodeURIComponent(price)}`;
      const d = await (await fetch(u)).json();
      if (d.ok) msg.innerHTML = `✓ ${action.toUpperCase()} ${units} ${symbol} @ ${price} logged — hit ↻ Reload in ~1 min.`;
      else if (d.error === "bad key") { localStorage.removeItem("nts_key"); msg.textContent = "✗ Wrong secret — click Save to re-enter."; }
      else msg.textContent = "✗ " + (d.error || d.detail || "failed");
    } catch (e) { msg.textContent = "✗ Could not reach the Worker (" + e.message + ")"; }
    finally { submit.disabled = false; }
  };
}

(async function main() {
  wireToolbar();
  const s = await getJSON("data/latest.json");
  const bt = await getJSON("data/backtest.json");
  const strat = await getJSON("data/strategies.json");
  const swingBt = await getJSON("data/swing_backtest.json");
  if (!s) {
    el("banner").className = "banner notrade";
    el("banner").textContent = "No scan data yet. The first daily run will populate this dashboard.";
    el("asof").textContent = "no data";
    return;
  }
  // Chain source badge + time-ago
  const chainSrc = strat && strat.chain_source;
  const srcBadge = chainSrc === "live"
    ? `<span style="background:var(--good-bg);color:var(--good);border:1px solid var(--good);border-radius:4px;padding:1px 7px;font-size:11px;font-weight:600;vertical-align:middle">🟢 LIVE</span>`
    : chainSrc === "bhavcopy"
    ? `<span style="background:rgba(90,169,230,0.12);color:var(--accent);border:1px solid var(--accent);border-radius:4px;padding:1px 7px;font-size:11px;font-weight:600;vertical-align:middle">📋 EOD</span>`
    : chainSrc === "cached"
    ? `<span style="background:var(--warning-bg);color:var(--warning);border:1px solid var(--warning);border-radius:4px;padding:1px 7px;font-size:11px;font-weight:600;vertical-align:middle">⚠️ CACHED</span>`
    : "";
  const genAt = strat && strat.generated_at;
  let timeAgo = "";
  if (genAt) {
    const mins = Math.round((Date.now() - new Date(genAt)) / 60000);
    timeAgo = mins < 2 ? " · just now" : mins < 60 ? ` · ${mins}m ago` : ` · ${Math.round(mins / 60)}h ago`;
  }
  el("asof").innerHTML = `as of ${s.date}${srcBadge ? " " + srcBadge : ""}${timeAgo}`;

  // Each panel renders independently — a failure in one must never blank the rest.
  const safe = (label, fn) => { try { fn(); } catch (e) { console.warn("render " + label + " failed:", e); } };
  safe("playbook", () => renderPlaybook(s, strat));
  safe("marketContext", () => renderMarketContext(strat));
  safe("engine", () => renderEngine(strat));
  safe("seasonal", () => renderSeasonalCalendar(strat && strat.seasonal));
  safe("swing", () => renderSwing(strat, swingBt));
  safe("moreOptions", () => renderMoreOptions(strat));
  safe("positions", () => renderPositions(s, strat));
  safe("tiles", () => renderTiles(s));
  safe("banner", () => renderBanner(s));
  safe("vix", () => renderVix(s));
  safe("skew", () => renderSkew(s));
  safe("candidates", () => renderCandidates(s));
  safe("strategies", () => renderStrategies(strat));
  safe("condor", () => renderCondor(strat));
  safe("bankNifty", () => renderBankNifty(strat));
  safe("tom", () => renderTom(strat));
  safe("backtest", () => renderBacktest(bt));
  const disc = el("disclaimer");
  if (disc) disc.textContent = s.disclaimer ||
    "Educational only. Not investment advice. SEBI FY26: ~87.7% of F&O traders lost money; option buyers lost most. Paper-trade until results earn trust.";
})();
