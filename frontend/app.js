const API = "/api";

/* ==========================================================================
   State
   ========================================================================== */

const state = {
  overview: null, // /overview — combined dashboard view, computed server-side
  summary: null, // /portfolio/summary — manual transaction book
  transactions: [],
  stocks: null, // /holdings/snapshots .stocks
  mf: null, //     /holdings/snapshots .mutual_funds
  filters: { stocks: "", mf: "", txnType: "" },
  mfGroupBy: "category",
  privacy: localStorage.getItem("finai-privacy") === "1",
};

/* ==========================================================================
   Formatting
   ========================================================================== */

const isNum = (n) => n !== null && n !== undefined && !Number.isNaN(n);

// Privacy mode hides monetary amounts only. Percentages, quantities, and
// relative bar lengths stay visible so the portfolio is still readable
// over someone's shoulder without exposing what it's worth.
const MASK = "••••••";

function money(n, dp = 2) {
  if (!isNum(n)) return "—";
  if (state.privacy) return `<span class="masked">${MASK}</span>`;
  const sign = n < 0 ? "-" : "";
  return `${sign}₹${Math.abs(n).toLocaleString("en-IN", {
    minimumFractionDigits: dp,
    maximumFractionDigits: dp,
  })}`;
}

// Plain-text variant for title attributes, where markup would leak through.
function moneyPlain(n, dp = 2) {
  if (!isNum(n)) return "—";
  if (state.privacy) return MASK;
  const sign = n < 0 ? "-" : "";
  return `${sign}₹${Math.abs(n).toLocaleString("en-IN", {
    minimumFractionDigits: dp,
    maximumFractionDigits: dp,
  })}`;
}

const moneySigned = (n, dp = 2) =>
  !isNum(n) ? "—" : state.privacy ? money(n, dp) : (n >= 0 ? "+" : "") + money(n, dp);
const pct = (n, dp = 2) => (isNum(n) ? `${n > 0 ? "+" : ""}${n.toFixed(dp)}%` : "—");
const num = (n, dp = 3) => (isNum(n) ? n.toLocaleString("en-IN", { maximumFractionDigits: dp }) : "—");
const signClass = (n) => (!isNum(n) ? "" : n >= 0 ? "gain" : "loss");

const esc = (s) =>
  String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso + "T00:00:00");
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

const sumBy = (arr, key) => arr.reduce((a, r) => a + (isNum(r[key]) ? r[key] : 0), 0);

/* ==========================================================================
   API
   ========================================================================== */

async function api(path, options = {}) {
  const res = await fetch(`${API}${path}`, {
    headers: options.body instanceof FormData ? undefined : { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail.detail || `${res.status} ${res.statusText}`);
  }
  return res.status === 204 ? null : res.json();
}

let toastTimer;
function toast(message, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.classList.toggle("err", isError);
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
}

/* ==========================================================================
   Dashboard
   ========================================================================== */

function renderDashboard() {
  const o = state.overview;
  if (!o) return;

  // "As of" — the snapshots carry their own statement dates.
  const asOfBits = o.sources
    .filter((s) => s.as_of)
    .map((s) => `${s.kind === "stocks" ? "Stocks" : "Mutual funds"} ${fmtDate(s.as_of)}`);
  document.querySelector("#dashAsOf span").textContent = asOfBits.length
    ? asOfBits.join(" · ")
    : "No statements imported yet";

  document.getElementById("kpiInvested").innerHTML = o.total_invested ? money(o.total_invested, 0) : "—";
  document.getElementById("kpiCurrent").innerHTML = o.total_current_value
    ? money(o.total_current_value, 0)
    : "—";

  const pnlEl = document.getElementById("kpiPnl");
  const pnlPctEl = document.getElementById("kpiPnlPct");
  if (o.total_invested) {
    pnlEl.innerHTML = moneySigned(o.total_pnl, 0);
    pnlEl.className = `kpi-value ${signClass(o.total_pnl)}`;
    pnlPctEl.textContent = pct(o.absolute_return_pct);
    pnlPctEl.className = `kpi-foot ${signClass(o.total_pnl)}`;
  } else {
    pnlEl.textContent = "—";
    pnlEl.className = "kpi-value";
    pnlPctEl.textContent = "—";
    pnlPctEl.className = "kpi-foot";
  }

  // The scoping rule lives server-side; the UI just renders what it's given.
  const xirrEl = document.getElementById("kpiXirr");
  const xirrNote = document.getElementById("kpiXirrNote");
  if (o.xirr.length === 1) {
    xirrEl.textContent = pct(o.xirr[0].xirr_pct);
    xirrEl.className = `kpi-value ${signClass(o.xirr[0].xirr_pct)}`;
  } else if (o.xirr.length > 1) {
    xirrEl.textContent = o.xirr.map((s) => pct(s.xirr_pct, 1)).join(" / ");
    xirrEl.className = "kpi-value dual";
  } else {
    xirrEl.textContent = "—";
    xirrEl.className = "kpi-value";
  }
  xirrNote.textContent = o.xirr.length
    ? `${o.xirr.map((s) => s.label.toLowerCase()).join(" + ")} only · why?`
    : "No dated cash flows yet";
  xirrNote.title = o.xirr_note;

  renderAllocation();
  renderCategoryBars();
  renderAttention();
  renderSources();
}

function renderAllocation() {
  const donut = document.getElementById("allocDonut");
  const legend = document.getElementById("allocLegend");
  const o = state.overview;
  const slices = o.allocation;
  const colors = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)"];

  document.getElementById("allocTotal").innerHTML = o.total_current_value
    ? money(o.total_current_value, 0)
    : "—";

  if (!slices.length) {
    donut.style.background = "var(--surface-container-low)";
    legend.innerHTML = `<div class="panel-row-note"><p>Nothing to allocate yet — import a holdings statement to see the split.</p></div>`;
    return;
  }

  // Build the ring with a 4° gap between slices so adjacent fills never touch.
  const gap = slices.length > 1 ? 4 : 0;
  const usable = 360 - gap * slices.length;
  let cursor = 0;
  const stops = [];
  slices.forEach((s, i) => {
    const span = (s.pct / 100) * usable;
    stops.push(`${colors[i % colors.length]} ${cursor}deg ${cursor + span}deg`);
    cursor += span;
    if (gap) {
      stops.push(`var(--surface-container-lowest) ${cursor}deg ${cursor + gap}deg`);
      cursor += gap;
    }
  });
  donut.style.background = `conic-gradient(from 0deg, ${stops.join(", ")})`;

  legend.innerHTML = slices
    .map(
      (s, i) => `
      <div class="legend-row">
        <div class="legend-left"><span class="swatch" style="background:${colors[i % colors.length]}"></span>${esc(s.label)}</div>
        <div class="legend-figs"><b>${money(s.current_value, 0)}</b><span class="pct">${s.pct.toFixed(1)}%</span></div>
      </div>`
    )
    .join("");
}

function renderCategoryBars() {
  const wrap = document.getElementById("categoryBars");
  const groups = state.overview.categories;

  if (!groups.length) {
    wrap.innerHTML = `<div class="panel-row-note"><p>No holdings to break down yet. Import a statement from the Import screen.</p></div>`;
    return;
  }

  const max = Math.max(...groups.flatMap((g) => g.rows.map((r) => r.value)), 1);
  wrap.innerHTML = groups
    .map(
      (g) => `
      <div class="rank-group-label">${esc(g.label)}</div>
      ${g.rows
        .map(
          (r) => `
        <div class="rank-row">
          <div class="rank-name" title="${esc(r.name)}">${esc(r.name)}</div>
          <div class="rank-track">
            <div class="rank-fill" style="width:${((r.value / max) * 100).toFixed(1)}%"
                 title="${esc(r.name)}: ${esc(moneyPlain(r.value, 0))}"></div>
          </div>
          <div class="rank-val">${money(r.value, 0)}</div>
        </div>`
        )
        .join("")}`
    )
    .join("");
}

function renderAttention() {
  const head = document.getElementById("attentionHead");
  const badge = document.getElementById("attentionBadge");
  const body = document.getElementById("attentionBody");
  const unpriced = state.overview?.unpriced_symbols ?? [];

  if (!unpriced.length) {
    head.innerHTML = `<span class="status-dot-wrap ok"><svg class="icon icon-sm"><use href="#i-check"/></svg></span>Needs Attention`;
    badge.textContent = "All clear";
    badge.className = "badge ok";
    body.innerHTML = `
      <div class="panel-row-note">
        <div class="t">No unpriced holdings</div>
        <p>Imported statements already include closing prices. If you add a manual transaction for a symbol with no
           price set, it will appear here with an inline price field until you supply one.</p>
      </div>`;
    return;
  }

  head.innerHTML = `<span class="status-dot-wrap warn"><svg class="icon icon-sm"><use href="#i-warn"/></svg></span>Needs Attention`;
  badge.textContent = `${unpriced.length} item${unpriced.length > 1 ? "s" : ""}`;
  badge.className = "badge warn";
  body.innerHTML = unpriced
    .map(
      (symbol) => `
      <div class="panel-row">
        <div class="panel-icon"><svg class="icon icon-sm"><use href="#i-warn"/></svg></div>
        <div>
          <div class="panel-t">${esc(symbol)}</div>
          <div class="panel-s">No current price — excluded from current value</div>
        </div>
        <div class="panel-right">
          <input class="inline-price" type="number" step="any" min="0"
                 data-symbol="${esc(symbol)}" placeholder="Set price" aria-label="Current price for ${esc(symbol)}" />
        </div>
      </div>`
    )
    .join("");

  body.querySelectorAll(".inline-price").forEach(bindPriceInput);
}

function bindPriceInput(input) {
  input.addEventListener("change", async (e) => {
    const price = parseFloat(e.target.value);
    if (!price || price <= 0) return;
    try {
      await api(`/prices/${encodeURIComponent(e.target.dataset.symbol)}`, {
        method: "PUT",
        body: JSON.stringify({ price }),
      });
      toast(`Price set for ${e.target.dataset.symbol}`);
      await refreshAll();
    } catch (err) {
      toast(err.message, true);
    }
  });
}

function renderSources() {
  const ICONS = { stocks: "#i-trend", mutual_funds: "#i-bank", manual: "#i-receipt" };
  const UNITS = { stocks: ["holding", "holdings"], mutual_funds: ["scheme", "schemes"], manual: ["entry", "entries"] };

  document.getElementById("sourcesBody").innerHTML = state.overview.sources
    .map((s) => {
      const [one, many] = UNITS[s.kind] ?? ["item", "items"];
      // Dates arrive ISO from the API; format them for display here.
      const detail = s.as_of ? `Snapshot as of ${fmtDate(s.as_of)}` : s.detail;
      return `
      <div class="panel-row">
        <div class="panel-icon"><svg class="icon icon-sm"><use href="${ICONS[s.kind] ?? "#i-inbox"}"/></svg></div>
        <div>
          <div class="panel-t">${esc(s.label)}</div>
          <div class="panel-s">${esc(detail)}</div>
        </div>
        <div class="panel-right panel-right-mono">${s.count} ${s.count === 1 ? one : many}</div>
      </div>`;
    })
    .join("");
}

/* ==========================================================================
   Stocks
   ========================================================================== */

function renderStocks() {
  const snapshot = state.stocks;
  const summaryEl = document.getElementById("stocksSummary");
  const tbody = document.querySelector("#stocksTable tbody");
  const asOfEl = document.getElementById("stocksAsOf");
  const countEl = document.getElementById("stocksCount");

  if (!snapshot) {
    asOfEl.textContent = "";
    summaryEl.innerHTML = "";
    countEl.textContent = "";
    tbody.innerHTML = `<tr><td class="empty-cell" colspan="7">No stock statement imported yet — upload one from the Import screen.</td></tr>`;
    return;
  }

  asOfEl.textContent = snapshot.as_of ? `As of ${fmtDate(snapshot.as_of)}` : "";
  const pnlPct = snapshot.invested_value ? (snapshot.unrealised_pnl / snapshot.invested_value) * 100 : null;
  summaryEl.innerHTML = `
    <div class="card kpi"><div class="kpi-label">Invested Value</div><div class="kpi-value">${money(snapshot.invested_value)}</div></div>
    <div class="card kpi"><div class="kpi-label">Closing Value</div><div class="kpi-value">${money(snapshot.closing_value)}</div></div>
    <div class="card kpi">
      <div class="kpi-label">Unrealised P&amp;L</div>
      <div class="kpi-value ${signClass(snapshot.unrealised_pnl)}">${moneySigned(snapshot.unrealised_pnl)}</div>
      <div class="kpi-foot ${signClass(snapshot.unrealised_pnl)}">${pct(pnlPct)}</div>
    </div>`;

  const q = state.filters.stocks.toLowerCase();
  const rows = snapshot.holdings.filter(
    (h) => !q || h.name.toLowerCase().includes(q) || (h.isin || "").toLowerCase().includes(q)
  );

  countEl.textContent = q
    ? `${rows.length} of ${snapshot.holdings.length} holdings`
    : `${snapshot.holdings.length} holding${snapshot.holdings.length === 1 ? "" : "s"}`;

  if (!rows.length) {
    tbody.innerHTML = `<tr><td class="empty-cell" colspan="7">${
      q ? "No holdings match that filter." : "No holdings in this statement."
    }</td></tr>`;
    return;
  }

  tbody.innerHTML = rows
    .map((h) => {
      const gainPct = h.buy_value ? (h.unrealised_pnl / h.buy_value) * 100 : null;
      return `
      <tr>
        <td class="name-cell">
          <div class="name-primary">${esc(h.name)}</div>
          ${h.isin ? `<div class="name-sub mono">${esc(h.isin)}</div>` : ""}
        </td>
        <td class="mono">${num(h.quantity)}</td>
        <td class="mono">${money(h.avg_buy_price)}</td>
        <td class="mono">${money(h.buy_value)}</td>
        <td class="mono">${money(h.closing_price)}</td>
        <td class="mono">${money(h.closing_value)}</td>
        <td class="mono ${signClass(h.unrealised_pnl)}">
          ${moneySigned(h.unrealised_pnl)} <span class="muted">(${pct(gainPct, 1)})</span>
        </td>
      </tr>`;
    })
    .join("");
}

/* ==========================================================================
   Mutual funds
   ========================================================================== */

function renderMutualFunds() {
  const snapshot = state.mf;
  const summaryEl = document.getElementById("mfSummary");
  const tbody = document.querySelector("#mfTable tbody");
  const tfoot = document.querySelector("#mfTable tfoot");
  const asOfEl = document.getElementById("mfAsOf");
  const countEl = document.getElementById("mfCount");

  if (!snapshot) {
    asOfEl.textContent = "";
    summaryEl.innerHTML = "";
    countEl.textContent = "";
    tfoot.innerHTML = "";
    tbody.innerHTML = `<tr><td class="empty-cell" colspan="6">No mutual fund statement imported yet — upload one from the Import screen.</td></tr>`;
    return;
  }

  asOfEl.textContent = snapshot.as_of ? `As of ${fmtDate(snapshot.as_of)}` : "";
  summaryEl.innerHTML = `
    <div class="card kpi"><div class="kpi-label">Total Invested</div><div class="kpi-value">${money(snapshot.total_invested, 0)}</div></div>
    <div class="card kpi"><div class="kpi-label">Current Value</div><div class="kpi-value">${money(snapshot.current_value, 0)}</div></div>
    <div class="card kpi">
      <div class="kpi-label">Overall Returns</div>
      <div class="kpi-value ${signClass(snapshot.profit_loss)}">${moneySigned(snapshot.profit_loss, 0)}</div>
      <div class="kpi-foot ${signClass(snapshot.profit_loss)}">${pct(snapshot.profit_loss_pct)}</div>
    </div>
    <div class="card kpi">
      <div class="kpi-label">Portfolio XIRR</div>
      <div class="kpi-value ${signClass(snapshot.xirr_pct)}">${pct(snapshot.xirr_pct)}</div>
      <div class="kpi-foot">As reported by statement</div>
    </div>`;

  const q = state.filters.mf.toLowerCase();
  const rows = snapshot.holdings.filter(
    (h) =>
      !q ||
      [h.scheme_name, h.amc, h.folio, h.category, h.sub_category, h.source]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q))
  );

  countEl.textContent = q
    ? `${rows.length} of ${snapshot.holdings.length} schemes`
    : `${snapshot.holdings.length} scheme${snapshot.holdings.length === 1 ? "" : "s"}`;

  if (!rows.length) {
    tfoot.innerHTML = "";
    tbody.innerHTML = `<tr><td class="empty-cell" colspan="6">${
      q ? "No schemes match that filter." : "No holdings in this statement."
    }</td></tr>`;
    return;
  }

  const groupKey = state.mfGroupBy;
  const groups = new Map();
  if (groupKey) {
    rows.forEach((h) => {
      const key = h[groupKey] || "Uncategorised";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(h);
    });
  } else {
    groups.set(null, rows);
  }

  const rowHtml = (h) => `
    <tr>
      <td class="name-cell">
        <div class="name-primary">${esc(h.scheme_name)}</div>
        <div class="name-sub">${[h.amc, h.sub_category, h.source, h.folio ? `Folio ${h.folio}` : null]
          .filter(Boolean)
          .map(esc)
          .join(" · ")}</div>
      </td>
      <td class="mono">${num(h.units)}</td>
      <td class="mono">${money(h.invested_value)}</td>
      <td class="mono">${money(h.current_value)}</td>
      <td class="mono ${signClass(h.returns)}">${moneySigned(h.returns)}</td>
      <td class="mono ${signClass(h.xirr_pct)}">${pct(h.xirr_pct)}</td>
    </tr>`;

  let html = "";
  groups.forEach((items, key) => {
    if (key !== null) {
      html += `<tr class="group-row"><td colspan="6">${esc(key)} · ${items.length} scheme${
        items.length === 1 ? "" : "s"
      }</td></tr>`;
    }
    html += items.map(rowHtml).join("");
    if (key !== null && groups.size > 1) {
      const gi = sumBy(items, "invested_value");
      const gc = sumBy(items, "current_value");
      const gr = sumBy(items, "returns");
      html += `
        <tr class="subtotal-row">
          <td class="name-cell">Subtotal</td>
          <td class="mono"></td>
          <td class="mono">${money(gi)}</td>
          <td class="mono">${money(gc)}</td>
          <td class="mono ${signClass(gr)}">${moneySigned(gr)}</td>
          <td class="mono"></td>
        </tr>`;
    }
  });
  tbody.innerHTML = html;

  const ti = sumBy(rows, "invested_value");
  const tc = sumBy(rows, "current_value");
  const tr = sumBy(rows, "returns");
  tfoot.innerHTML = `
    <tr class="foot-row">
      <td class="name-cell">${q ? "Filtered total" : "Grand total"}</td>
      <td class="mono"></td>
      <td class="mono">${money(ti)}</td>
      <td class="mono">${money(tc)}</td>
      <td class="mono ${signClass(tr)}">${moneySigned(tr)}</td>
      <td class="mono ${signClass(snapshot.xirr_pct)}">${q ? "" : pct(snapshot.xirr_pct)}</td>
    </tr>`;
}

/* ==========================================================================
   Transactions
   ========================================================================== */

function renderTransactions() {
  const { transactions, summary } = state;
  const tbody = document.querySelector("#txnTable tbody");
  const countEl = document.getElementById("txnCount");
  const summaryEl = document.getElementById("txnSummary");

  // Summary strip only earns its space once there's a book to summarise.
  if (summary && transactions.length) {
    summaryEl.innerHTML = `
      <div class="card kpi"><div class="kpi-label">Invested</div><div class="kpi-value">${money(summary.total_invested, 0)}</div></div>
      <div class="card kpi"><div class="kpi-label">Current Value</div><div class="kpi-value">${money(summary.total_current_value, 0)}</div></div>
      <div class="card kpi">
        <div class="kpi-label">Unrealised P&amp;L</div>
        <div class="kpi-value ${signClass(summary.total_unrealized_pnl)}">${moneySigned(summary.total_unrealized_pnl, 0)}</div>
        <div class="kpi-foot ${signClass(summary.absolute_return_pct)}">${pct(summary.absolute_return_pct)}</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">Realised P&amp;L</div>
        <div class="kpi-value ${signClass(summary.total_realized_pnl)}">${moneySigned(summary.total_realized_pnl, 0)}</div>
        <div class="kpi-foot">XIRR ${pct(summary.xirr_pct)}</div>
      </div>`;
  } else {
    summaryEl.innerHTML = "";
  }

  const filter = state.filters.txnType;
  const rows = filter ? transactions.filter((t) => t.type === filter) : transactions;
  countEl.textContent = transactions.length
    ? filter
      ? `${rows.length} of ${transactions.length} entries`
      : `${transactions.length} entr${transactions.length === 1 ? "y" : "ies"}`
    : "";

  if (!rows.length) {
    tbody.innerHTML = `
      <tr><td class="empty-cell" colspan="6">
        ${
          transactions.length
            ? "No transactions of that type."
            : "No manual transactions yet — add one on the right, or import a tradebook CSV from the Import screen."
        }
      </td></tr>`;
  } else {
    tbody.innerHTML = rows
      .slice()
      .sort((a, b) => (a.date < b.date ? 1 : -1))
      .map(
        (t) => `
        <tr>
          <td class="name-cell mono">${fmtDate(t.date)}</td>
          <td class="name-cell"><span class="name-primary">${esc(t.symbol)}</span></td>
          <td class="name-cell"><span class="chip ${esc(t.type)}">${esc(t.type)}</span></td>
          <td class="mono">${num(t.quantity)}</td>
          <td class="mono">${money(t.price)}</td>
          <td>
            <button class="row-btn" data-id="${esc(t.id)}" title="Delete transaction" aria-label="Delete transaction">
              <svg class="icon icon-sm"><use href="#i-trash"/></svg>
            </button>
          </td>
        </tr>`
      )
      .join("");

    tbody.querySelectorAll(".row-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/transactions/${btn.dataset.id}`, { method: "DELETE" });
          toast("Transaction deleted");
          await refreshAll();
        } catch (err) {
          toast(err.message, true);
        }
      });
    });
  }

  renderManualHoldings();
}

function renderManualHoldings() {
  const card = document.getElementById("manualHoldingsCard");
  const holdings = state.summary?.holdings ?? [];
  if (!holdings.length) {
    card.hidden = true;
    return;
  }
  card.hidden = false;

  document.querySelector("#manualHoldingsTable tbody").innerHTML = holdings
    .map(
      (h) => `
      <tr>
        <td class="name-cell"><span class="name-primary">${esc(h.symbol)}</span></td>
        <td class="mono">${num(h.quantity)}</td>
        <td class="mono">${money(h.avg_buy_price)}</td>
        <td>
          <input class="inline-price" type="${state.privacy ? "password" : "number"}" step="any" min="0"
                 data-symbol="${esc(h.symbol)}" value="${h.current_price ?? ""}"
                 placeholder="Set price" aria-label="Current price for ${esc(h.symbol)}" />
        </td>
        <td class="mono">${money(h.current_value)}</td>
        <td class="mono ${signClass(h.unrealized_gain)}">
          ${moneySigned(h.unrealized_gain)} ${
            isNum(h.unrealized_gain_pct) ? `<span class="muted">(${pct(h.unrealized_gain_pct, 1)})</span>` : ""
          }
        </td>
        <td class="mono ${signClass(h.xirr_pct)}">${pct(h.xirr_pct)}</td>
      </tr>`
    )
    .join("");

  document.querySelectorAll("#manualHoldingsTable .inline-price").forEach(bindPriceInput);
}

/* ==========================================================================
   Import
   ========================================================================== */

function renderImportHistory() {
  const { stocks, mf } = state;
  const rows = [];

  if (stocks) {
    rows.push({
      icon: "#i-trend",
      title: "Stock holdings snapshot",
      sub: stocks.as_of ? `As of ${fmtDate(stocks.as_of)}` : "No date found in statement",
      right: `${stocks.holdings.length} holding${stocks.holdings.length === 1 ? "" : "s"}`,
    });
  }
  if (mf) {
    rows.push({
      icon: "#i-bank",
      title: "Mutual fund holdings snapshot",
      sub: mf.as_of ? `As of ${fmtDate(mf.as_of)}` : "No date found in statement",
      right: `${mf.holdings.length} scheme${mf.holdings.length === 1 ? "" : "s"}`,
    });
  }

  document.getElementById("importHistory").innerHTML = rows.length
    ? rows
        .map(
          (r) => `
        <div class="panel-row">
          <div class="panel-icon"><svg class="icon icon-sm"><use href="${r.icon}"/></svg></div>
          <div>
            <div class="panel-t">${esc(r.title)}</div>
            <div class="panel-s">${esc(r.sub)}</div>
          </div>
          <div class="panel-right panel-right-mono">${esc(r.right)}</div>
        </div>`
        )
        .join("")
    : `<div class="panel-row-note"><p>Nothing imported yet. Upload a holdings statement above to populate the Stocks and Mutual Funds screens.</p></div>`;
}

/* ==========================================================================
   Data loading
   ========================================================================== */

async function refreshAll() {
  const [overview, summary, transactions, snapshots] = await Promise.all([
    api("/overview").catch(() => null),
    api("/portfolio/summary").catch(() => null),
    api("/transactions").catch(() => []),
    api("/holdings/snapshots").catch(() => ({ stocks: null, mutual_funds: null })),
  ]);

  state.overview = overview;
  state.summary = summary;
  state.transactions = transactions || [];
  state.stocks = snapshots?.stocks ?? null;
  state.mf = snapshots?.mutual_funds ?? null;

  renderAll();
}

// Re-render every screen from cached state — used after a privacy toggle,
// where the data is unchanged but the formatting is not.
function renderAll() {
  renderDashboard();
  renderStocks();
  renderMutualFunds();
  renderTransactions();
  renderImportHistory();
}

/* ==========================================================================
   Navigation
   ========================================================================== */

function showPage(id) {
  document.querySelectorAll(".page").forEach((p) => p.classList.remove("active"));
  document.getElementById(`page-${id}`)?.classList.add("active");
  document.querySelectorAll(".nav-item, .bottom-nav-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.page === id);
  });
  window.scrollTo({ top: 0 });
  if (location.hash !== `#${id}`) history.replaceState(null, "", `#${id}`);
}

document.querySelectorAll(".nav-item, .bottom-nav-item").forEach((btn) => {
  btn.addEventListener("click", () => showPage(btn.dataset.page));
});

document.getElementById("addTxnBtn").addEventListener("click", () => {
  showPage("transactions");
  setTimeout(() => document.getElementById("txnSymbol").focus(), 60);
});

/* ==========================================================================
   Theme
   ========================================================================== */

const savedTheme = localStorage.getItem("finai-theme");
if (savedTheme === "light") document.documentElement.dataset.theme = "light";

/* ==========================================================================
   Privacy mode — hides amounts, keeps percentages
   ========================================================================== */

const privacyBtn = document.getElementById("privacyToggle");

function applyPrivacyChrome() {
  const on = state.privacy;
  privacyBtn.setAttribute("aria-pressed", String(on));
  privacyBtn.title = on ? "Show amounts" : "Hide amounts";
  privacyBtn.setAttribute("aria-label", privacyBtn.title);
  privacyBtn.querySelector("use").setAttribute("href", on ? "#i-eye-off" : "#i-eye");
}

privacyBtn.addEventListener("click", () => {
  state.privacy = !state.privacy;
  localStorage.setItem("finai-privacy", state.privacy ? "1" : "0");
  applyPrivacyChrome();
  renderAll();
  toast(state.privacy ? "Amounts hidden" : "Amounts visible");
});

applyPrivacyChrome();

document.getElementById("themeToggle").addEventListener("click", () => {
  const isLight = document.documentElement.dataset.theme === "light";
  if (isLight) {
    delete document.documentElement.dataset.theme;
    localStorage.setItem("finai-theme", "dark");
  } else {
    document.documentElement.dataset.theme = "light";
    localStorage.setItem("finai-theme", "light");
  }
});

/* ==========================================================================
   Filters
   ========================================================================== */

document.getElementById("stocksFilter").addEventListener("input", (e) => {
  state.filters.stocks = e.target.value.trim();
  renderStocks();
});

document.getElementById("mfFilter").addEventListener("input", (e) => {
  state.filters.mf = e.target.value.trim();
  renderMutualFunds();
});

document.getElementById("mfGroupBy").addEventListener("change", (e) => {
  state.mfGroupBy = e.target.value;
  renderMutualFunds();
});

document.getElementById("txnTypeFilter").addEventListener("change", (e) => {
  state.filters.txnType = e.target.value;
  renderTransactions();
});

// The topbar search routes to whichever screen owns the match.
document.getElementById("globalSearch").addEventListener("input", (e) => {
  const q = e.target.value.trim();
  state.filters.stocks = q;
  state.filters.mf = q;
  document.getElementById("stocksFilter").value = q;
  document.getElementById("mfFilter").value = q;
  renderStocks();
  renderMutualFunds();
});

/* ==========================================================================
   Forms
   ========================================================================== */

document.getElementById("txnForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = document.getElementById("txnFormMsg");
  const btn = e.target.querySelector("button[type=submit]");
  const form = new FormData(e.target);

  const payload = {
    symbol: form.get("symbol").trim().toUpperCase(),
    date: form.get("date"),
    type: form.get("type"),
    quantity: parseFloat(form.get("quantity")),
    price: parseFloat(form.get("price")),
  };

  btn.disabled = true;
  try {
    await api("/transactions", { method: "POST", body: JSON.stringify(payload) });
    msg.textContent = `Added ${payload.type} ${payload.quantity} ${payload.symbol}.`;
    msg.className = "form-msg ok";
    e.target.reset();
    toast("Transaction saved");
    await refreshAll();
  } catch (err) {
    msg.textContent = err.message;
    msg.className = "form-msg err";
  } finally {
    btn.disabled = false;
  }
});

function wireFileLabel(inputId, labelId, fallback) {
  const input = document.getElementById(inputId);
  const label = document.getElementById(labelId);
  input.addEventListener("change", () => {
    label.textContent = input.files?.[0]?.name || fallback;
  });
}
wireFileLabel("snapshotFile", "snapshotFileName", "Stock or mutual fund holdings export (.xlsx)");
wireFileLabel("csvFile", "csvFileName", "Transaction / tradebook export (.csv)");

document.getElementById("snapshotForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = document.getElementById("snapshotResult");
  const btn = e.target.querySelector("button[type=submit]");
  btn.disabled = true;
  try {
    const result = await api("/holdings/import-xlsx", { method: "POST", body: new FormData(e.target) });
    const kind = result.kind === "stocks" ? "stock holdings" : "mutual fund holdings";
    msg.textContent = `Imported ${result.holdings_found} ${kind} row(s).`;
    msg.className = "form-msg ok";
    e.target.reset();
    document.getElementById("snapshotFileName").textContent = "Stock or mutual fund holdings export (.xlsx)";
    toast(`Imported ${result.holdings_found} ${kind}`);
    await refreshAll();
  } catch (err) {
    msg.textContent = err.message;
    msg.className = "form-msg err";
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("importForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = document.getElementById("importResult");
  const btn = e.target.querySelector("button[type=submit]");
  btn.disabled = true;
  try {
    const result = await api("/transactions/import-csv", { method: "POST", body: new FormData(e.target) });
    msg.textContent =
      `Imported ${result.imported} row(s).` +
      (result.skipped.length ? ` Skipped ${result.skipped.length}: ${result.skipped.join("; ")}` : "");
    msg.className = result.skipped.length ? "form-msg" : "form-msg ok";
    e.target.reset();
    document.getElementById("csvFileName").textContent = "Transaction / tradebook export (.csv)";
    toast(`Imported ${result.imported} transaction(s)`);
    await refreshAll();
  } catch (err) {
    msg.textContent = err.message;
    msg.className = "form-msg err";
  } finally {
    btn.disabled = false;
  }
});

/* ==========================================================================
   Analysis
   ========================================================================== */

const analysis = {
  chart: null,
  volumeChart: null,
  series: {},
  data: null,
  overlays: { sma_50: true, sma_200: true, ema_20: false, bollinger: false },
};

const OVERLAY_DEFS = [
  { key: "sma_50", label: "SMA 50", color: "#4d8eff" },
  { key: "sma_200", label: "SMA 200", color: "#93a3c9" },
  { key: "ema_20", label: "EMA 20", color: "#c9a34f" },
  { key: "bollinger", label: "Bollinger", color: "#7d84a0" },
];

function chartTheme() {
  const css = getComputedStyle(document.documentElement);
  const read = (name, fallback) => (css.getPropertyValue(name) || fallback).trim();
  return {
    text: read("--on-surface-variant", "#c2c6d6"),
    grid: read("--outline-variant", "#424754"),
    up: read("--secondary", "#4edea3"),
    down: read("--tertiary", "#ff5451"),
  };
}

function destroyAnalysisCharts() {
  [analysis.chart, analysis.volumeChart].forEach((c) => c && c.remove());
  analysis.chart = null;
  analysis.volumeChart = null;
  analysis.series = {};
}

// Indicator series arrive aligned index-for-index with bars, with null where
// the indicator isn't defined yet — those points are dropped rather than
// plotted as zero, which would draw a false line to the axis.
function alignSeries(bars, values) {
  const points = [];
  for (let i = 0; i < bars.length; i++) {
    const v = values?.[i];
    if (v !== null && v !== undefined) points.push({ time: bars[i].date, value: v });
  }
  return points;
}

function renderAnalysisChart(data) {
  destroyAnalysisCharts();
  if (typeof LightweightCharts === "undefined") {
    document.getElementById("anChart").innerHTML =
      '<p class="hint">Charting library failed to load.</p>';
    return;
  }

  const theme = chartTheme();
  // Both panes reserve the same price-scale width, otherwise the price and
  // volume time axes drift out of alignment by however much the label
  // widths differ.
  const SCALE_WIDTH = 72;
  const base = {
    layout: { background: { color: "transparent" }, textColor: theme.text },
    grid: { vertLines: { color: theme.grid }, horzLines: { color: theme.grid } },
    rightPriceScale: { borderColor: theme.grid, minimumWidth: SCALE_WIDTH },
    timeScale: { borderColor: theme.grid, timeVisible: false },
    crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
    autoSize: true,
  };

  const compactVolume = (value) => {
    const abs = Math.abs(value);
    if (abs >= 1e7) return `${(value / 1e7).toFixed(1)}Cr`;
    if (abs >= 1e5) return `${(value / 1e5).toFixed(1)}L`;
    if (abs >= 1e3) return `${(value / 1e3).toFixed(0)}K`;
    return String(Math.round(value));
  };

  analysis.chart = LightweightCharts.createChart(document.getElementById("anChart"), base);
  const candles = analysis.chart.addCandlestickSeries({
    upColor: theme.up,
    downColor: theme.down,
    borderUpColor: theme.up,
    borderDownColor: theme.down,
    wickUpColor: theme.up,
    wickDownColor: theme.down,
  });
  candles.setData(
    data.bars.map((b) => ({
      time: b.date,
      open: b.open,
      high: b.high,
      low: b.low,
      close: b.close,
    }))
  );
  analysis.series.candles = candles;

  const ind = data.indicators;
  const addLine = (key, values, color, width = 1.5, style = 0) => {
    const line = analysis.chart.addLineSeries({
      color,
      lineWidth: width,
      lineStyle: style,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    line.setData(alignSeries(data.bars, values));
    analysis.series[key] = line;
  };

  addLine("sma_50", ind.sma_50, "#4d8eff");
  addLine("sma_200", ind.sma_200, "#93a3c9");
  addLine("ema_20", ind.ema_20, "#c9a34f");
  addLine("bb_upper", ind.bb_upper, "#7d84a0", 1, 2);
  addLine("bb_lower", ind.bb_lower, "#7d84a0", 1, 2);

  analysis.volumeChart = LightweightCharts.createChart(document.getElementById("anVolumeChart"), {
    ...base,
    rightPriceScale: {
      borderColor: theme.grid,
      minimumWidth: SCALE_WIDTH,
      scaleMargins: { top: 0.2, bottom: 0 },
    },
    // Traded quantity runs to crores; full digits overflow the axis gutter.
    localization: { priceFormatter: compactVolume },
  });
  const volume = analysis.volumeChart.addHistogramSeries({
    priceLineVisible: false,
    lastValueVisible: false,
    priceFormat: { type: "volume" },
  });
  volume.setData(
    data.bars.map((b) => ({
      time: b.date,
      value: b.volume,
      color: b.close >= b.open ? theme.up : theme.down,
    }))
  );

  // Keep the two panes panning and zooming together.
  const sync = (source, target) => {
    source.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (range) target.timeScale().setVisibleLogicalRange(range);
    });
  };
  sync(analysis.chart, analysis.volumeChart);
  sync(analysis.volumeChart, analysis.chart);

  applyOverlayVisibility();
  analysis.chart.timeScale().fitContent();
  analysis.volumeChart.timeScale().fitContent();
}

function applyOverlayVisibility() {
  const show = (key, visible) =>
    analysis.series[key]?.applyOptions({ visible: Boolean(visible) });
  show("sma_50", analysis.overlays.sma_50);
  show("sma_200", analysis.overlays.sma_200);
  show("ema_20", analysis.overlays.ema_20);
  show("bb_upper", analysis.overlays.bollinger);
  show("bb_lower", analysis.overlays.bollinger);
}

function renderOverlayToggles() {
  const host = document.getElementById("anOverlayToggles");
  host.innerHTML = OVERLAY_DEFS.map(
    (o) => `
    <button class="btn btn-sm ${analysis.overlays[o.key] ? "btn-outline" : "btn-ghost"}"
            data-overlay="${o.key}" aria-pressed="${Boolean(analysis.overlays[o.key])}">
      <span class="swatch" style="background:${o.color}"></span>${o.label}
    </button>`
  ).join("");

  host.querySelectorAll("[data-overlay]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.overlay;
      analysis.overlays[key] = !analysis.overlays[key];
      applyOverlayVisibility();
      renderOverlayToggles();
    });
  });
}

function directionClass(direction) {
  if (direction === "bullish") return "gain";
  if (direction === "bearish") return "loss";
  return "muted";
}

function renderAnalysis(data) {
  analysis.data = data;
  document.getElementById("analysisResult").hidden = false;

  const title = data.name ? `${data.symbol} · ${esc(data.name)}` : data.symbol;
  document.getElementById("anChartTitle").textContent = title;

  document.getElementById("anLastClose").textContent = money(data.last_close);
  const change = document.getElementById("anChange");
  change.textContent = `${pct(data.change_pct)} on the day · as of ${fmtDate(data.as_of)}`;
  change.className = `kpi-foot ${signClass(data.change_pct)}`;

  document.getElementById("anHigh").textContent = money(data.period_high);
  document.getElementById("anLow").textContent = money(data.period_low);
  const span = `${data.bars.length} sessions`;
  document.getElementById("anHighFoot").textContent = span;
  document.getElementById("anLowFoot").textContent = span;

  const rsi = data.signals.find((s) => s.name === "RSI (14)");
  document.getElementById("anRsi").textContent = isNum(rsi?.value) ? rsi.value.toFixed(1) : "—";
  const rsiFoot = document.getElementById("anRsi").nextElementSibling;
  rsiFoot.textContent = rsi ? rsi.detail.replace(/^RSI [\d.]+ /, "") : "—";
  rsiFoot.className = `kpi-foot ${directionClass(rsi?.direction)}`;

  document.getElementById("anSummaryNote").textContent = data.summary.note;
  document.getElementById("anSignals").innerHTML = data.signals
    .map(
      (s) => `
      <div class="panel-row">
        <div>
          <div class="name-primary">${esc(s.name)}</div>
          <div class="name-sub">${esc(s.detail)}</div>
        </div>
        <div class="panel-right ${directionClass(s.direction)}">${esc(s.direction)}</div>
      </div>`
    )
    .join("");

  const levelRows = [
    ...data.resistance.map((v) => ({ label: "Resistance", value: v, cls: "loss" })),
    ...data.support.map((v) => ({ label: "Support", value: v, cls: "gain" })),
  ];
  document.getElementById("anLevels").innerHTML = levelRows.length
    ? levelRows
        .map(
          (l) => `
        <div class="panel-row">
          <div class="name-primary ${l.cls}">${l.label}</div>
          <div class="panel-right-mono">${money(l.value)}</div>
        </div>`
        )
        .join("")
    : '<p class="hint">No clear swing levels in this window.</p>';

  renderOverlayToggles();
  renderAnalysisChart(data);
}

async function runAnalysis(symbol, { refresh = false } = {}) {
  const msg = document.getElementById("analysisMsg");
  const ticker = (symbol || "").trim().toUpperCase();
  if (!ticker) {
    msg.textContent = "Enter a ticker to analyse.";
    msg.className = "form-msg err";
    return;
  }

  msg.textContent = refresh ? `Refetching ${ticker}…` : `Analysing ${ticker}…`;
  msg.className = "form-msg";
  document.getElementById("analysisRun").disabled = true;

  try {
    const query = `?lookback_days=400${refresh ? "&refresh=true" : ""}`;
    const data = await api(`/analysis/${encodeURIComponent(ticker)}${query}`);
    renderAnalysis(data);
    msg.textContent = "";
    msg.className = "form-msg";
  } catch (err) {
    msg.textContent = err.message;
    msg.className = "form-msg err";
    document.getElementById("analysisResult").hidden = true;
  } finally {
    document.getElementById("analysisRun").disabled = false;
  }
}

async function loadAnalysisHoldings() {
  const holdings = await api("/analysis/holdings").catch(() => []);
  const benchmarks = await api("/analysis/benchmarks").catch(() => ({}));

  const options = [
    ...holdings.filter((h) => h.symbol).map((h) => ({ symbol: h.symbol, label: h.name })),
    ...Object.entries(benchmarks).map(([symbol, label]) => ({ symbol, label })),
  ];

  document.getElementById("analysisSymbolList").innerHTML = options
    .map((o) => `<option value="${esc(o.symbol)}">${esc(o.label)}</option>`)
    .join("");

  document.getElementById("analysisHoldingChips").innerHTML = options
    .slice(0, 8)
    .map(
      (o) =>
        `<button class="btn btn-ghost btn-sm" data-symbol="${esc(o.symbol)}" title="${esc(o.label)}">${esc(
          o.symbol.replace(/\.(NS|BO)$/, "")
        )}</button>`
    )
    .join("");

  document.getElementById("analysisHoldingChips").querySelectorAll("[data-symbol]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("analysisSymbol").value = btn.dataset.symbol;
      runAnalysis(btn.dataset.symbol);
    });
  });

  const unresolved = holdings.filter((h) => !h.symbol);
  if (unresolved.length) {
    document.getElementById("analysisHint").innerHTML +=
      `<br>Could not map ${unresolved.length} holding(s) to a ticker: ` +
      unresolved.map((h) => esc(h.name)).join(", ") +
      ". Type the ticker manually to analyse them.";
  }
}

document.getElementById("analysisRun").addEventListener("click", () =>
  runAnalysis(document.getElementById("analysisSymbol").value)
);

document.getElementById("analysisRefresh").addEventListener("click", () =>
  runAnalysis(document.getElementById("analysisSymbol").value, { refresh: true })
);

document.getElementById("analysisSymbol").addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    runAnalysis(e.target.value);
  }
});

// Redraw on theme change so chart colors follow the palette.
document.getElementById("themeToggle").addEventListener("click", () => {
  if (analysis.data) setTimeout(() => renderAnalysisChart(analysis.data), 0);
});

/* ==========================================================================
   Boot
   ========================================================================== */

const initial = location.hash.replace("#", "");
if (initial && document.getElementById(`page-${initial}`)) showPage(initial);

refreshAll().catch((err) => toast(`Could not load portfolio: ${err.message}`, true));
loadAnalysisHoldings().catch(() => {});
