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
   Boot
   ========================================================================== */

const initial = location.hash.replace("#", "");
if (initial && document.getElementById(`page-${initial}`)) showPage(initial);

refreshAll().catch((err) => toast(`Could not load portfolio: ${err.message}`, true));

/* ==========================================================================
   Paper trading terminal — live and replay in one page

   The two modes share everything that matters: the same chart, the same order
   ticket, the same charges. Only the clock differs — live prices the latest
   session, replay prices the bar after a cursor you control. That mirrors how
   the backend is built (one engine, different clocks) and means a habit
   practised in replay transfers without relearning an interface.
   ========================================================================== */

const paper = {
  mode: "live", // "live" | "replay"
  side: "buy",
  product: "CNC",
  range: 132,
  account: null,
  fills: [],
  scorecard: null,
  trades: [],
  stock: null,
  chart: null,
  series: null,
  search: null,
  replay: null,
  resolution: 'D',
  overlays: { sma_50: false, sma_200: false, ema_20: false, bollinger: false, volume: false, patterns: false, candles: false },
  overlaySeries: {},
  volumeChart: null,
  volumeSeries: null,
  patternReport: null,
  candleReport: null,
  patternSeries: [],
  patternLines: [],
  loadingFor: null,
};

const el = (id) => document.getElementById(id);

/* -- shared symbol search -------------------------------------------------

   Lives here rather than in each page: Replay originally had its own bare
   ticker box, which turned a company name into "0 sessions of history" — a
   data-shaped error for what was really a spelling problem.
   -------------------------------------------------------------------------- */

function attachSymbolSearch({ inputId, resultsId, onSelect }) {
  const input = el(inputId);
  const box = el(resultsId);
  if (!input || !box) return null;
  const state = { selected: null, timer: null };

  const render = (matches) => {
    box.innerHTML = matches.length
      ? matches
          .map(
            (m, i) => `
          <button type="button" class="search-item" data-index="${i}">
            <span class="search-name">${esc(m.name)}</span>
            <span class="search-sym">${esc(m.symbol)}</span>
          </button>`
          )
          .join("")
      : `<div class="search-empty">No match. Try the company name.</div>`;
    box.hidden = false;
    box.querySelectorAll(".search-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selected = matches[Number(btn.dataset.index)];
        input.value = state.selected.name;
        box.hidden = true;
        onSelect?.(state.selected);
      });
    });
  };

  input.addEventListener("input", (e) => {
    state.selected = null;
    clearTimeout(state.timer);
    const query = e.target.value;
    if (!query.trim()) return void (box.hidden = true);
    state.timer = setTimeout(async () => {
      try {
        render(await api(`/symbols/search?q=${encodeURIComponent(query)}&limit=6`));
      } catch (err) {
        box.innerHTML = `<div class="search-empty">${esc(err.message)}</div>`;
        box.hidden = false;
      }
    }, 200);
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(`#${inputId}, #${resultsId}`)) box.hidden = true;
  });

  return state;
}

function paperTicker() {
  const exchange = el("paperExchange")?.value || "NSE";
  const selected = paper.search?.selected;
  if (selected?.tickers) return selected.tickers[exchange];
  const raw = (el("paperSymbolSearch")?.value || "").trim().toUpperCase();
  if (!raw) return "";
  if (raw.endsWith(".NS") || raw.endsWith(".BO")) return raw;
  return raw + (exchange === "BSE" ? ".BO" : ".NS");
}

/* -- account and books ---------------------------------------------------- */

async function loadPaper() {
  try {
    const [account, fills, scorecard, trades] = await Promise.all([
      api("/paper/account"),
      api("/paper/fills"),
      api("/journal/scorecard"),
      api("/journal/trades"),
    ]);
    Object.assign(paper, { account, fills, scorecard, trades });
    renderPaper();
  } catch (err) {
    toast(err.message);
  }
}

function renderPaper() {
  renderPaperStats();
  renderPaperPositions();
  renderScorecard();
  renderPaperFills();
  renderTicketFoot();
}

function renderPaperStats() {
  const target = el("paperStats");
  if (!target) return;

  // In replay the account that matters is the replay session's, not the live
  // book — showing live equity while trading 2017 would be nonsense.
  const r = paper.replay;
  if (paper.mode === "replay" && r) {
    const tiles = [
      { label: "Equity", value: money(r.equity), sub: `Started ${money(r.opening_balance)}` },
      { label: "P&L", value: moneySigned(r.total_pnl), sub: pct(r.total_pnl_pct), cls: signClass(r.total_pnl) },
      { label: "Cash", value: money(r.cash), sub: r.quantity ? `${num(r.quantity, 0)} held` : "Flat" },
      { label: "Charges", value: money(r.charges_paid), sub: `${r.trades.length} decision(s)` },
    ];
    target.innerHTML = tiles.map(kpiTile).join("");
    return;
  }

  const a = paper.account;
  if (!a) return void (target.innerHTML = "");
  target.innerHTML = [
    { label: "Equity", value: money(a.equity), sub: `Started with ${money(a.opening_balance)}` },
    { label: "Total P&L", value: moneySigned(a.total_pnl), sub: pct(a.total_pnl_pct), cls: signClass(a.total_pnl) },
    { label: "Cash available", value: money(a.cash), sub: `${money(a.invested)} invested` },
    {
      label: "Charges paid",
      value: money(a.total_charges_paid),
      sub: `${a.trade_count} trade${a.trade_count === 1 ? "" : "s"}`,
    },
  ]
    .map(kpiTile)
    .join("");
}

const kpiTile = (t) => `
  <div class="kpi">
    <div class="kpi-label">${esc(t.label)}</div>
    <div class="kpi-value ${t.cls || ""}">${t.value}</div>
    <div class="kpi-foot ${t.cls || ""}">${t.sub}</div>
  </div>`;

function renderPaperPositions() {
  const target = el("paperPositions");
  if (!target) return;
  const open = (paper.account?.positions ?? []).filter((p) => p.quantity > 0);
  if (!open.length) {
    target.innerHTML = `<p class="empty">No open positions.</p>`;
    return;
  }
  target.innerHTML = `
    <table class="table">
      <thead><tr><th>Symbol</th><th class="num">Qty</th><th class="num">Avg cost</th>
        <th class="num">Last</th><th class="num">Unrealised</th></tr></thead>
      <tbody>${open
        .map(
          (p) => `
        <tr>
          <td class="name-cell"><span class="name-primary">${esc(p.symbol)}</span>
            <span class="name-sub">${esc(p.product)}</span></td>
          <td class="num">${num(p.quantity, 0)}</td>
          <td class="num">${money(p.avg_price)}</td>
          <td class="num">${money(p.last_price)}</td>
          <td class="num ${signClass(p.unrealized_pnl)}">${moneySigned(p.unrealized_pnl)}
            <span class="name-sub">${pct(p.unrealized_pnl_pct)}</span></td>
        </tr>`
        )
        .join("")}</tbody>
    </table>
    <p class="hint">Average cost includes entry charges — the price you must
       actually clear to break even.</p>`;
}

function renderPaperFills() {
  const target = el("paperFills");
  if (!target) return;
  const rows = paper.mode === "replay" ? paper.replay?.trades ?? [] : paper.fills;
  if (!rows.length) {
    target.innerHTML = `<p class="empty">No trades yet.</p>`;
    return;
  }
  target.innerHTML = `
    <table class="table">
      <thead><tr><th>When</th><th>Symbol</th><th>Side</th><th class="num">Qty</th>
        <th class="num">Price</th><th class="num">Charges</th><th>Why</th></tr></thead>
      <tbody>${[...rows]
        .reverse()
        .map(
          (f) => `
        <tr>
          <td>${fmtDate(String(f.filled_on))}</td>
          <td>${esc(f.symbol)}</td>
          <td class="${f.side === "buy" ? "gain" : "loss"}">${esc(f.side.toUpperCase())}</td>
          <td class="num">${num(f.quantity, 0)}</td>
          <td class="num">${money(f.price)}</td>
          <td class="num">${money(f.charges)}</td>
          <td class="name-cell"><span class="name-sub">${esc(f.rationale)}</span></td>
        </tr>`
        )
        .join("")}</tbody>
    </table>`;
}

/* -- scorecard ------------------------------------------------------------ */

const R_FMT = (r) => (isNum(r) ? `${r > 0 ? "+" : ""}${r.toFixed(2)}R` : "—");

function renderScorecard() {
  const s = paper.scorecard;
  const stats = el("paperScoreStats");
  if (!stats) return;
  if (el("paperScorecardNote")) el("paperScorecardNote").textContent = s?.note ?? "";

  if (!s || !s.trades) {
    stats.innerHTML = "";
    el("paperFlags").innerHTML = "";
    el("paperClosedTrades").innerHTML = `<p class="empty">Close a position and your scorecard appears here.</p>`;
    return;
  }

  stats.innerHTML = [
    {
      label: "Expectancy",
      value: s.expectancy_r === null ? "—" : R_FMT(s.expectancy_r),
      sub: s.r_trades ? `${s.r_trades} trade(s) with a stop` : "Set stops to measure this",
      cls: signClass(s.expectancy_r),
    },
    { label: "Net P&L", value: moneySigned(s.net_pnl), sub: `${s.wins}W / ${s.losses}L · ${s.win_rate_pct.toFixed(0)}%`, cls: signClass(s.net_pnl) },
    {
      label: "Plan adherence",
      value: s.plan_adherence_pct === null ? "—" : `${s.plan_adherence_pct.toFixed(0)}%`,
      sub: s.planned_trades ? `${s.planned_trades} planned` : "No targets or stops yet",
    },
    { label: "Max drawdown", value: money(s.max_drawdown), sub: `Profit factor ${isNum(s.profit_factor) ? s.profit_factor.toFixed(2) : "—"}`, cls: s.max_drawdown < 0 ? "loss" : "" },
    { label: "Charges", value: money(s.total_charges), sub: s.charges_pct_of_gross === null ? "—" : `${s.charges_pct_of_gross.toFixed(0)}% of gross wins` },
    {
      label: "Avg hold",
      value: isNum(s.avg_holding_days) ? `${s.avg_holding_days.toFixed(1)}d` : "—",
      sub: `W ${isNum(s.avg_holding_days_winners) ? s.avg_holding_days_winners.toFixed(1) : "—"}d · L ${isNum(s.avg_holding_days_losers) ? s.avg_holding_days_losers.toFixed(1) : "—"}d`,
    },
  ]
    .map(kpiTile)
    .join("");

  el("paperFlags").innerHTML = (s.flags ?? [])
    .map(
      (f) => `
      <div class="flag flag-${esc(f.severity)}">
        <svg class="icon"><use href="#i-${f.severity === "info" ? "check" : "warn"}"/></svg>
        <span>${esc(f.message)}</span>
      </div>`
    )
    .join("");

  el("paperClosedTrades").innerHTML = `
    <table class="table">
      <thead><tr><th>Symbol</th><th>In</th><th>Out</th><th class="num">Qty</th>
        <th class="num">Entry</th><th class="num">Exit</th><th class="num">Net</th>
        <th class="num">R</th><th>Outcome</th></tr></thead>
      <tbody>${[...paper.trades]
        .reverse()
        .map(
          (t) => `
        <tr>
          <td>${esc(t.symbol)}</td><td>${fmtDate(String(t.entry_date))}</td>
          <td>${fmtDate(String(t.exit_date))}</td><td class="num">${num(t.quantity, 0)}</td>
          <td class="num">${money(t.entry_price)}</td><td class="num">${money(t.exit_price)}</td>
          <td class="num ${signClass(t.net_pnl)}">${moneySigned(t.net_pnl)}</td>
          <td class="num ${signClass(t.r_multiple)}">${R_FMT(t.r_multiple)}</td>
          <td><span class="chip">${esc(t.outcome)}</span></td>
        </tr>`
        )
        .join("")}</tbody>
    </table>`;
}

/* -- chart and stock context ---------------------------------------------- */

function ensureChart() {
  if (paper.chart) return;
  const host = el("paperStockChart");
  if (!host || typeof LightweightCharts === "undefined") return;
  paper.chart = LightweightCharts.createChart(host, {
    layout: { background: { color: "transparent" }, textColor: "#c2c6d6" },
    grid: { vertLines: { color: "rgba(66,71,84,0.3)" }, horzLines: { color: "rgba(66,71,84,0.3)" } },
    rightPriceScale: { borderColor: "#424754" },
    timeScale: { borderColor: "#424754" },
    height: 330,
  });
  paper.series = paper.chart.addCandlestickSeries({
    upColor: "#4edea3", downColor: "#ff5451",
    wickUpColor: "#4edea3", wickDownColor: "#ff5451",
    borderVisible: false,
  });
}

function drawBars(bars) {
  ensureChart();
  if (!paper.series) return;
  const windowed = paper.range >= 9999 ? bars : bars.slice(-paper.range);
  const shown = foldBars(windowed, paper.resolution);

  paper.series.setData(
    shown.map((b) => ({ time: String(b.date), open: b.open, high: b.high, low: b.low, close: b.close }))
  );
  drawOverlays(windowed, shown);
  drawVolume(shown);
  paper.chart.timeScale().fitContent();
  if (paper.overlays.patterns) renderPatterns();
  renderCandleMarks();
  renderSummary();
}

const OVERLAY_SPECS = {
  sma_50: { key: "sma_50", color: "#adc6ff", title: "50-day" },
  sma_200: { key: "sma_200", color: "#ffb3ad", title: "200-day" },
  ema_20: { key: "ema_20", color: "#4edea3", title: "EMA 20" },
  bb_upper: { key: "bb_upper", color: "rgba(173,198,255,0.5)", title: "BB upper" },
  bb_lower: { key: "bb_lower", color: "rgba(173,198,255,0.5)", title: "BB lower" },
};

function drawOverlays(windowed, shown) {
  const indicators = paper.stock?.indicators;
  const bars = paper.stock?.bars ?? [];
  if (!indicators || !paper.chart) return;

  // Indicator series are aligned to the full daily bar array, so they are
  // indexed from there and then filtered to the visible window. Weekly and
  // monthly folding drops the alignment entirely, so overlays only render on
  // the daily view rather than being silently wrong.
  const offset = bars.length - windowed.length;
  const wanted = {
    sma_50: paper.overlays.sma_50,
    sma_200: paper.overlays.sma_200,
    ema_20: paper.overlays.ema_20,
    bb_upper: paper.overlays.bollinger,
    bb_lower: paper.overlays.bollinger,
  };

  Object.entries(OVERLAY_SPECS).forEach(([name, spec]) => {
    const show = wanted[name] && paper.resolution === "D";
    let series = paper.overlaySeries[name];
    if (!show) {
      if (series) {
        paper.chart.removeSeries(series);
        delete paper.overlaySeries[name];
      }
      return;
    }
    if (!series) {
      series = paper.chart.addLineSeries({
        color: spec.color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false,
      });
      paper.overlaySeries[name] = series;
    }
    const values = indicators[spec.key] ?? [];
    series.setData(
      windowed
        .map((b, i) => ({ time: String(b.date), value: values[offset + i] }))
        .filter((point) => isNum(point.value))
    );
  });
}

function drawVolume(shown) {
  const host = el("paperVolumeChart");
  if (!host) return;
  if (!paper.overlays.volume) {
    host.hidden = true;
    return;
  }
  host.hidden = false;
  if (!paper.volumeChart && typeof LightweightCharts !== "undefined") {
    paper.volumeChart = LightweightCharts.createChart(host, {
      layout: { background: { color: "transparent" }, textColor: "#c2c6d6" },
      grid: { vertLines: { visible: false }, horzLines: { visible: false } },
      rightPriceScale: { borderColor: "#424754" },
      timeScale: { borderColor: "#424754", visible: false },
      height: 90,
    });
    paper.volumeSeries = paper.volumeChart.addHistogramSeries({ color: "#4d8eff" });
  }
  paper.volumeSeries?.setData(
    shown.map((b) => ({
      time: String(b.date),
      value: b.volume || 0,
      color: b.close >= b.open ? "rgba(78,222,163,0.5)" : "rgba(255,84,81,0.5)",
    }))
  );
  paper.volumeChart?.timeScale().fitContent();
}

/** Fold daily bars into weekly or monthly candles. */
function foldBars(bars, resolution) {
  if (resolution === "D") return bars;
  const key = (d) => {
    const date = new Date(String(d));
    if (resolution === "M") return `${date.getFullYear()}-${date.getMonth()}`;
    // ISO-ish week bucket: year + week number.
    const jan1 = new Date(date.getFullYear(), 0, 1);
    return `${date.getFullYear()}-w${Math.floor((date - jan1) / 604800000)}`;
  };
  const buckets = new Map();
  bars.forEach((b) => {
    const k = key(b.date);
    if (!buckets.has(k)) buckets.set(k, []);
    buckets.get(k).push(b);
  });
  return [...buckets.values()].map((group) => ({
    date: group[0].date,
    open: group[0].open,
    high: Math.max(...group.map((b) => b.high)),
    low: Math.min(...group.map((b) => b.low)),
    close: group[group.length - 1].close,
    volume: group.reduce((a, b) => a + (b.volume || 0), 0),
  }));
}

async function drawIntraday(ticker, interval, days) {
  ensureChart();
  if (!paper.series) return;
  const note = el("paperRangeNote");
  note.textContent = `Loading ${interval} candles…`;
  try {
    const data = await api(
      `/intraday/${encodeURIComponent(ticker)}?interval=${interval}&lookback_days=${days}`
    );
    if (paper.loadingFor !== ticker) return;
    // Intraday needs epoch seconds; a date string would collapse every
    // candle in a session onto the same x position.
    paper.series.setData(
      data.candles.map((c) => ({
        time: Math.floor(new Date(c.ts).getTime() / 1000),
        open: c.open, high: c.high, low: c.low, close: c.close,
      }))
    );
    paper.chart.timeScale().fitContent();
    note.textContent =
      data.note ?? `${data.candles.length} × ${interval} candles over ${days} day(s).`;
  } catch (err) {
    note.textContent = `${err.message} Showing daily bars instead.`;
    if (paper.stock) drawBars(paper.stock.bars ?? []);
  }
}

async function loadStock(ticker) {
  if (!ticker) return;
  paper.loadingFor = ticker;
  el("paperTerminal").hidden = false;
  el("paperQuoteSymbol").textContent = ticker;
  el("paperQuoteSub").textContent = "Loading…";
  try {
    const data = await api(`/analysis/${encodeURIComponent(ticker)}?lookback_days=1200`);
    if (paper.loadingFor !== ticker) return;
    paper.stock = data;
    renderStock();
    loadSignalEvidence(ticker);
    loadFundamentals(ticker);
    loadPatterns(ticker);
    loadCandles(ticker);
    paperUpdatePreview();
  } catch (err) {
    if (paper.loadingFor !== ticker) return;
    el("paperQuoteSub").textContent = err.message;
    el("paperFacts").innerHTML = "";
    el("paperSignals").innerHTML = "";
  }
}

function renderStock() {
  const data = paper.stock;
  if (!data) return;
  const bars = data.bars ?? [];
  const last = bars[bars.length - 1];

  // In replay the chart is driven by the session, not the latest session.
  if (paper.mode !== "replay") {
    if (paper.intraday) drawIntraday(data.symbol, paper.intraday.interval, paper.intraday.days);
    else drawBars(bars);
  }

  el("paperQuoteSymbol").textContent = data.symbol;
  el("paperQuoteName").textContent = paper.search?.selected?.name ?? data.name ?? "";
  el("paperQuotePrice").textContent = money(data.last_close);
  const change = el("paperQuoteChange");
  change.textContent = pct(data.change_pct);
  change.className = `quote-change ${signClass(data.change_pct)}`;
  el("paperQuoteSub").textContent = last ? `As of ${fmtDate(String(last.date))}` : "";

  // 52 weeks by calendar date: holidays make a fixed bar count drift.
  const cutoff = last ? new Date(String(last.date)) : null;
  if (cutoff) cutoff.setFullYear(cutoff.getFullYear() - 1);
  const year = cutoff ? bars.filter((b) => new Date(String(b.date)) >= cutoff) : bars;
  const high52 = year.length ? Math.max(...year.map((b) => b.high)) : null;
  const low52 = year.length ? Math.min(...year.map((b) => b.low)) : null;

  // Nearest level each side of price; a list of five is noise when deciding.
  // No fallback to the other side: a "resistance" below the current price is
  // a level already cleared, and printing it as resistance is worse than
  // printing nothing. When there is none above, the stock is at highs — which
  // is itself the useful reading.
  const price = data.last_close;
  const support = (data.support ?? []).filter((v) => v < price).sort((a, b) => b - a)[0] ?? null;
  const resistance = (data.resistance ?? []).filter((v) => v > price).sort((a, b) => a - b)[0] ?? null;

  renderFacts(data, last, high52, low52);
}

/** Grouped, deduplicated facts. The flat run of eighteen label/value pairs
 *  buried the levels among the candles and printed support twice. */
function renderFacts(data, last, high52, low52) {
  const target = el("paperFacts");
  if (!target) return;

  const ind = paper.stock?.indicators ?? {};
  const close = data.last_close;
  const rsi = lastOf(ind.rsi_14);
  const macd = lastOf(ind.macd);
  const signal = lastOf(ind.macd_signal);
  const atr = lastOf(ind.atr_14);
  const sma50 = lastOf(ind.sma_50);
  const sma200 = lastOf(ind.sma_200);

  const support = (data.support ?? []).filter((v) => v < close).sort((a, b) => b - a);
  const resistance = (data.resistance ?? []).filter((v) => v > close).sort((a, b) => a - b);

  // Where the price sits inside its own year — one number that says more
  // than the high and low separately.
  const span = isNum(high52) && isNum(low52) && high52 > low52
    ? ((close - low52) / (high52 - low52)) * 100
    : null;

  const groups = [
    ["This session", [
      ["Open", money(last?.open)],
      ["High", money(last?.high)],
      ["Low", money(last?.low)],
      ["Close", money(last?.close)],
    ]],
    ["52-week range", [
      ["High", money(high52)],
      ["Low", money(low52)],
      ["Position", isNum(span) ? `${span.toFixed(0)}% of range` : "—"],
    ]],
    ["Momentum", [
      ["RSI (14)", isNum(rsi) ? rsi.toFixed(1) : "—"],
      ["MACD", isNum(macd) && isNum(signal) ? `${macd.toFixed(2)} / ${signal.toFixed(2)}` : "—"],
      ["ATR (14)", isNum(atr) && isNum(close) ? `${((atr / close) * 100).toFixed(2)}%` : "—"],
    ]],
    ["Trend", [
      ["vs 50-day", isNum(sma50) && isNum(close) ? pct(((close - sma50) / sma50) * 100) : "—"],
      ["vs 200-day", isNum(sma200) && isNum(close) ? pct(((close - sma200) / sma200) * 100) : "—"],
    ]],
    ["Levels", [
      ["Resistance", resistance.length ? resistance.slice(0, 2).map(money).join(" · ") : "at highs"],
      ["Support", support.length ? support.slice(0, 2).map(money).join(" · ") : "none below"],
    ]],
  ];

  target.innerHTML = groups
    .map(
      ([title, rows]) => `
      <div>
        <div class="fact-group-title">${esc(title)}</div>
        ${rows
          .map(
            ([k, v]) =>
              `<div class="fact-line"><span class="fact-key">${esc(k)}</span><span class="fact-val">${v}</span></div>`
          )
          .join("")}
      </div>`
    )
    .join("");
}

const lastOf = (series) => {
  if (!Array.isArray(series)) return null;
  for (let i = series.length - 1; i >= 0; i--) if (isNum(series[i])) return series[i];
  return null;
};



async function loadQuickPicks() {
  const target = el("paperQuickPicks");
  if (!target) return;
  try {
    const [holdings, benchmarks] = await Promise.all([
      api("/analysis/holdings").catch(() => []),
      api("/analysis/benchmarks").catch(() => ({})),
    ]);
    const picks = [
      ...Object.entries(benchmarks).map(([symbol, name]) => ({ symbol, name })),
      ...holdings.filter((h) => h.symbol).map((h) => ({ symbol: h.symbol, name: h.name })),
    ];
    if (!picks.length) return void (target.innerHTML = "");
    target.innerHTML = picks
      .slice(0, 12)
      .map(
        (p) => `<button class="chip-btn" data-pick="${esc(p.symbol)}" title="${esc(p.name ?? "")}">${esc(
          (p.name ?? p.symbol).split(" ").slice(0, 2).join(" ")
        )}</button>`
      )
      .join("");
    target.querySelectorAll("[data-pick]").forEach((btn) =>
      btn.addEventListener("click", () => {
        paper.search.selected = null;
        el("paperSymbolSearch").value = btn.dataset.pick;
        if (paper.mode === "replay") startReplay();
        else loadStock(btn.dataset.pick);
      })
    );
  } catch {
    target.innerHTML = "";
  }
}

function fmtMetric(m) {
  if (m.value === null || m.value === undefined) return "—";
  if (m.unit === "currency") return money(m.value);
  if (m.unit === "percent") return `${m.value.toFixed(2)}%`;
  if (m.unit === "crore") return `₹${m.value.toLocaleString("en-IN")} Cr`;
  return m.value.toFixed(2);
}

async function loadFundamentals(ticker) {
  const card = el("paperFundamentalsCard");
  if (!card) return;
  try {
    const f = await api(`/fundamentals/${encodeURIComponent(ticker)}`);
    if (paper.loadingFor !== ticker) return;
    if (f.note && !f.valuation.some((m) => m.value !== null)) {
      card.hidden = true;
      return;
    }
    card.hidden = false;
    el("paperFundSub").textContent = [f.sector, f.industry, f.fiscal_period && `FY ${f.fiscal_period}`]
      .filter(Boolean)
      .join(" · ");

    el("paperFundGrid").innerHTML = [
      ["Valuation", f.valuation],
      ["Returns & quality", f.returns],
      ["Growth", f.growth],
    ]
      .map(
        ([title, metrics]) => `
        <div>
          <div class="fund-group-title">${esc(title)}</div>
          ${metrics
            .map(
              (m) => `
            <div class="fund-row">
              <span class="fund-label"${m.basis ? ` title="${esc(m.basis)}"` : ""}>${esc(m.label)}</span>
              <span class="fund-value">${fmtMetric(m)}</span>
            </div>`
            )
            .join("")}
        </div>`
      )
      .join("");

    el("paperAboutWrap").hidden = !f.summary;
    el("paperAbout").textContent = f.summary ?? "";
  } catch {
    card.hidden = true;
  }
}

/* -- patterns on the chart ------------------------------------------------

   Detected geometry is drawn, not just listed: a pattern you cannot see on
   the candles is a claim you have to take on trust, and the whole point of
   naming the pivots was to make it checkable.
   -------------------------------------------------------------------------- */

const PATTERN_COLOR = { bullish: "#4edea3", bearish: "#ff5451", neutral: "#adc6ff" };

function clearPatternDrawings() {
  (paper.patternSeries ?? []).forEach((series) => {
    try { paper.chart.removeSeries(series); } catch { /* already gone */ }
  });
  paper.patternSeries = [];
  (paper.patternLines ?? []).forEach((line) => {
    try { paper.series.removePriceLine(line); } catch { /* already gone */ }
  });
  paper.patternLines = [];
}

function drawPattern(pattern, { withLevels = false } = {}) {
  if (!paper.chart || !paper.series) return;
  const color = PATTERN_COLOR[pattern.direction] ?? PATTERN_COLOR.neutral;

  // A polyline through the pivots that formed it.
  const line = paper.chart.addLineSeries({
    color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false,
    crosshairMarkerVisible: false,
  });
  line.setData(pattern.pivots.map((p) => ({ time: String(p.date), value: p.price })));
  paper.patternSeries.push(line);

  if (!withLevels) return;
  const add = (price, title, style) => {
    if (!isNum(price)) return;
    paper.patternLines.push(
      paper.series.createPriceLine({
        price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title,
      })
    );
  };
  add(pattern.trigger_level, "trigger", 2); // dashed
  add(pattern.invalidation_level, "invalid", 3); // dotted
}

function renderPatterns() {
  const target = el("paperPatterns");
  if (!target) return;
  clearPatternDrawings();

  if (!paper.overlays.patterns) {
    target.innerHTML = "";
    renderSummary();
    return;
  }
  const report = paper.patternReport;
  if (!report) {
    target.innerHTML = `<p class="hint">Looking for patterns…</p>`;
    return;
  }
  if (!report.patterns.length) {
    target.innerHTML = `<p class="hint">${esc(report.note)}</p>`;
    return;
  }

  // Only patterns inside the visible window; drawing a 2019 triangle on a
  // six-month chart puts a line through empty space.
  const bars = paper.stock?.bars ?? [];
  const windowed = paper.range >= 9999 ? bars : bars.slice(-paper.range);
  const from = windowed.length ? String(windowed[0].date) : "0000-00-00";
  const visible = report.patterns.filter((p) => String(p.end_date) >= from);

  visible.forEach((p) => drawPattern(p, { withLevels: p === visible[0] }));

  target.innerHTML = `
    <p class="hint">${esc(report.regime.note)}</p>
    ${visible
      .map(
        (p, i) => `
      <div class="pattern-row ${esc(p.direction)} ${i === 0 ? "active" : ""}" data-pattern="${i}">
        <span class="pattern-name">${esc(p.label)}</span>
        <span class="pattern-when">${fmtDate(String(p.start_date))} → ${fmtDate(String(p.end_date))}</span>
        <span class="pattern-levels">
          trigger <b>${money(p.trigger_level)}</b> · invalid <b>${money(p.invalidation_level)}</b>
        </span>
      </div>`
      )
      .join("")}
    <p class="hint">Geometry only — check the base rates before treating any of it as a signal.</p>`;

  target.querySelectorAll("[data-pattern]").forEach((row) =>
    row.addEventListener("click", () => {
      target.querySelectorAll(".pattern-row").forEach((r) => r.classList.remove("active"));
      row.classList.add("active");
      clearPatternDrawings();
      visible.forEach((p, i) => drawPattern(p, { withLevels: i === Number(row.dataset.pattern) }));
    })
  );
}

async function loadPatterns(ticker) {
  if (!paper.overlays.patterns) return;
  try {
    const report = await api(`/patterns/${encodeURIComponent(ticker)}?lookback_days=1200`);
    if (paper.loadingFor !== ticker) return;
    paper.patternReport = report;
    renderPatterns();
    renderSummary();
  } catch (err) {
    el("paperPatterns").innerHTML = `<p class="hint">${esc(err.message)}</p>`;
  }
}

/** One line covering indicators and chart structure together.
 *
 *  A pattern that only appears in its own list is easy to miss entirely, and
 *  the summary is the thing people actually read. Counts, never a verdict —
 *  the base rates already said these setups do not carry an edge, so a line
 *  that concluded "bullish" would contradict the evidence beside it.
 */
function summaryLine() {
  const signals = paper.stock?.signals ?? [];
  const bullish = signals.filter((s) => s.direction === "bullish").length;
  const bearish = signals.filter((s) => s.direction === "bearish").length;

  const parts = [];
  parts.push(
    bullish || bearish
      ? `${bullish} bullish / ${bearish} bearish indicator signal(s)`
      : "No directional indicator signals"
  );

  const report = paper.patternReport;
  if (report) {
    const bars = paper.stock?.bars ?? [];
    const windowed = paper.range >= 9999 ? bars : bars.slice(-paper.range);
    const from = windowed.length ? String(windowed[0].date) : "0000-00-00";
    const visible = report.patterns.filter((pat) => String(pat.end_date) >= from);
    parts.push(
      visible.length
        ? `${visible.length} chart pattern(s) in view: ${visible
            .slice(0, 3)
            .map((pat) => `${pat.label} (${pat.direction})`)
            .join(", ")}`
        : "no completed chart patterns in view"
    );
    parts.push(report.regime.trend + " regime, " + report.regime.volatility + " volatility");
  } else if (!paper.overlays.patterns) {
    parts.push("turn on Chart patterns to scan structure");
  }

  const candles = paper.candleReport;
  if (candles && paper.overlays.candles) {
    const recent = candles.hits.slice(0, 3);
    parts.push(
      recent.length
        ? `latest candlesticks: ${recent
            .map((h) => `${h.label} (${fmtDate(String(h.date))})`)
            .join(", ")}`
        : "no candlestick formations in the recent window"
    );
  }
  return parts.join(" · ");
}

function renderSummary() {
  const target = el("paperSummary");
  if (target) target.innerHTML = `<p class="summary-line">${esc(summaryLine())}</p>`;
}

/* -- candlestick marks ----------------------------------------------------

   Drawn as arrows on the bar that completed the formation, so a named shape
   can be checked against the candles rather than taken on trust.
   -------------------------------------------------------------------------- */

function renderCandleMarks() {
  if (!paper.series) return;
  if (!paper.overlays.candles || !paper.candleReport) {
    paper.series.setMarkers([]);
    return;
  }
  const bars = paper.stock?.bars ?? [];
  const windowed = paper.range >= 9999 ? bars : bars.slice(-paper.range);
  const from = windowed.length ? String(windowed[0].date) : "0000-00-00";

  // One marker per bar: several formations often complete together (a
  // harami is inside a three-inside-up), and stacking arrows on one candle
  // is unreadable.
  const byDate = new Map();
  paper.candleReport.hits
    .filter((h) => String(h.date) >= from)
    .forEach((h) => {
      const key = String(h.date);
      if (!byDate.has(key)) byDate.set(key, []);
      byDate.get(key).push(h);
    });

  const markers = [...byDate.entries()].map(([day, hits]) => {
    const lead = hits.find((h) => h.direction !== "neutral") ?? hits[0];
    const bullish = lead.direction === "bullish";
    const bearish = lead.direction === "bearish";
    return {
      time: day,
      position: bullish ? "belowBar" : "aboveBar",
      color: bullish ? "#4edea3" : bearish ? "#ff5451" : "#adc6ff",
      shape: bullish ? "arrowUp" : bearish ? "arrowDown" : "circle",
      text: hits.length > 1 ? `${lead.label} +${hits.length - 1}` : lead.label,
    };
  });
  paper.series.setMarkers(markers.sort((a, b) => (a.time < b.time ? -1 : 1)));
}

async function loadCandles(ticker) {
  if (!paper.overlays.candles) return;
  try {
    const report = await api(`/candlesticks/${encodeURIComponent(ticker)}?window=90`);
    if (paper.loadingFor !== ticker) return;
    paper.candleReport = report;
    renderCandleMarks();
    renderSummary();
  } catch {
    paper.candleReport = null;
  }
}

async function loadSignalEvidence(ticker) {
  const target = el("paperSignals");
  if (!target) return;
  renderSummary();
  const signals = (paper.stock?.signals ?? []).filter((s) => s.direction !== "neutral");
  if (!signals.length) {
    target.innerHTML = `<p class="hint">No directional signals firing right now.</p>`;
    return;
  }
  const draw = (rates) =>
    (target.innerHTML = signals
      .map((s) => {
        const rate = rates?.find((r) => r.signal_name === s.name && r.firing_now);
        const verdict = rate ? rate.verdict : "checking history…";
        const cls = ["supports", "contradicts"].includes(verdict) ? verdict : "";
        // "Insufficient data" on its own reads as a fault. Showing the count
        // makes it self-explanatory: seven prior occurrences cannot support a
        // hit rate, and that is a fact about the stock's history, not a bug.
        const label =
          rate && verdict === "insufficient data"
            ? `insufficient · n=${rate.occurrences}`
            : verdict;
        return `
        <div class="signal-row" title="${esc(rate?.note ?? "")}">
          <span class="signal-name ${directionClass(s.direction)}">${esc(s.name)}</span>
          <span class="signal-detail">${esc(s.detail)}</span>
          <span class="signal-verdict ${cls}">${esc(label)}</span>
        </div>`;
      })
      .join(""));
  draw(null);
  try {
    const rates = await api(`/baserates/${encodeURIComponent(ticker)}?firing_only=true`);
    if (paper.loadingFor === ticker) draw(rates);
  } catch {
    /* the reading still stands without its history */
  }
}

/* -- order ticket --------------------------------------------------------- */

function renderTicketFoot() {
  const balance = paper.mode === "replay" ? paper.replay?.cash : paper.account?.cash;
  el("paperBalance").innerHTML = isNum(balance) ? money(balance) : "—";
}

async function paperUpdatePreview() {
  const box = el("paperPreview");
  const ticker = paperTicker();
  if (!box || !ticker) return;
  const qty = Number(el("paperQty").value) || 0;
  const price = paper.mode === "replay"
    ? paper.stock?.last_close
    : paper.stock?.last_close;
  if (!qty || !isNum(price)) {
    box.innerHTML = "";
    el("paperRequired").innerHTML = "—";
    return;
  }
  try {
    const est = await api("/charges/estimate", {
      method: "POST",
      body: JSON.stringify({
        quantity: qty,
        buy_price: price,
        product: paper.product,
        exchange: el("paperExchange").value,
      }),
    });
    el("paperRequired").innerHTML = money(qty * price + est.buy.total);
    box.innerHTML = `
      <div class="preview-row"><span>Order value</span><b>${money(qty * price)}</b></div>
      <div class="preview-row"><span>Round-trip charges</span><b>${money(est.total_charges)}</b></div>
      <div class="preview-row"><span>Breakeven</span><b>${money(est.breakeven_price)}</b>
        <span class="name-sub">needs ${pct(est.breakeven_move_pct)}</span></div>`;
  } catch (err) {
    box.innerHTML = `<div class="preview-row warn">${esc(err.message)}</div>`;
  }
}

async function submitOrder() {
  const msg = el("paperOrderMsg");
  msg.className = "form-msg";
  const rationale = el("paperRationale").value.trim();
  const quantity = Number(el("paperQty").value);

  if (rationale.length < 3) {
    msg.classList.add("warn");
    msg.textContent = "Say why you're taking this trade — you'll want it when reviewing.";
    return;
  }

  try {
    if (paper.mode === "replay") {
      if (!paper.replay) throw new Error("Start a replay first — pick a stock and press Replay.");
      const trade = await api("/replay/orders", {
        method: "POST",
        body: JSON.stringify({ side: paper.side, quantity, rationale }),
      });
      msg.textContent = `${paper.side.toUpperCase()} ${trade.quantity} filled at ${money(trade.price)} on ${fmtDate(String(trade.filled_on))}.`;
      el("paperRationale").value = "";
      await refreshReplay();
      return;
    }

    const ticker = paperTicker();
    if (!ticker) throw new Error("Pick a stock first.");
    const orderType = el("paperOrderType").value;
    const payload = {
      symbol: ticker,
      side: paper.side,
      quantity,
      product: paper.product,
      exchange: el("paperExchange").value,
      order_type: orderType,
      rationale,
    };
    if (orderType === "LIMIT") payload.limit_price = Number(el("paperLimit").value);
    const target = Number(el("paperTarget").value);
    const stop = Number(el("paperStop").value);
    if (target > 0) payload.target_price = target;
    if (stop > 0) payload.stop_price = stop;

    const fill = await api("/paper/orders", { method: "POST", body: JSON.stringify(payload) });
    msg.textContent = `${paper.side.toUpperCase()} ${fill.quantity} ${fill.symbol} at ${money(fill.price)} — charges ${money(fill.charges)}.`;
    el("paperRationale").value = "";
    await loadPaper();
  } catch (err) {
    // A rejection is the lesson, not an error state: "did not trade at or
    // below your limit" is exactly what would have happened for real.
    msg.classList.add("warn");
    msg.textContent = err.message;
  }
}

/* -- replay mode ---------------------------------------------------------- */

async function refreshReplay() {
  try {
    const state = await api("/replay/session");
    paper.replay = state;
    if (!state) return;
    const bars = await api("/replay/bars");
    drawBars(bars);
    el("replayDate").textContent = fmtDate(String(state.current_date));
    el("replayProgress").textContent = `bar ${state.cursor + 1} of ${state.total_bars}${state.finished ? " · end of history" : ""}`;
    el("paperQuoteSymbol").textContent = state.symbol;
    const last = bars[bars.length - 1];
    if (last) {
      el("paperQuotePrice").textContent = money(last.close);
      const previous = bars[bars.length - 2];
      const change = previous ? ((last.close - previous.close) / previous.close) * 100 : null;
      const changeEl = el("paperQuoteChange");
      changeEl.textContent = pct(change);
      changeEl.className = `quote-change ${signClass(change)}`;
      el("paperQuoteSub").textContent = `Replay · ${fmtDate(String(last.date))}`;
    }
    renderPaperStats();
    renderPaperFills();
    renderTicketFoot();
  } catch (err) {
    el("paperModeMsg").textContent = err.message;
  }
}

async function startReplay() {
  const ticker = paperTicker();
  const msg = el("paperModeMsg");
  msg.className = "form-msg";
  if (!ticker) {
    msg.classList.add("warn");
    msg.textContent = "Search a company first, then switch to Replay.";
    return;
  }
  msg.textContent = `Loading history for ${ticker}…`;
  try {
    await api("/replay/sessions", { method: "POST", body: JSON.stringify({ symbol: ticker }) });
    msg.textContent = "Replay started. The chart stops at the cursor — step forward to reveal.";
    el("paperTerminal").hidden = false;
    await refreshReplay();
  } catch (err) {
    msg.classList.add("warn");
    msg.textContent = err.message;
  }
}

function setMode(mode) {
  paper.mode = mode;
  document.querySelectorAll("#paperMode .mode-btn").forEach((b) =>
    b.classList.toggle("active", b.dataset.mode === mode)
  );
  el("paperReplayBar").hidden = mode !== "replay";
  // Limit orders, targets and stops are live-mode concepts; replay fills at
  // the next bar's open by design.
  ["paperOrderType", "paperTarget", "paperStop"].forEach((id) => {
    const node = el(id);
    if (node) node.disabled = mode === "replay";
  });
  if (mode === "replay") startReplay();
  else {
    if (paperTicker()) loadStock(paperTicker());
    loadPaper();
  }
}

/* -- wiring --------------------------------------------------------------- */

(function initPaperTerminal() {
  if (!el("paperSymbolSearch")) return;

  paper.search = attachSymbolSearch({
    inputId: "paperSymbolSearch",
    resultsId: "paperSymbolResults",
    onSelect: () => (paper.mode === "replay" ? startReplay() : loadStock(paperTicker())),
  });

  el("paperMode").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-mode]");
    if (btn) setMode(btn.dataset.mode);
  });

  document.querySelectorAll(".side-tab").forEach((tab) =>
    tab.addEventListener("click", () => {
      paper.side = tab.dataset.side;
      document.querySelectorAll(".side-tab").forEach((t) => t.classList.toggle("active", t === tab));
      const submit = el("paperSubmit");
      submit.textContent = paper.side === "buy" ? "Buy" : "Sell";
      submit.className = `btn-order ${paper.side}`;
    })
  );

  el("paperProductRow").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-product]");
    if (!btn) return;
    paper.product = btn.dataset.product;
    document.querySelectorAll("#paperProductRow .chip-btn").forEach((b) =>
      b.classList.toggle("active", b === btn)
    );
    paperUpdatePreview();
  });

  el("paperRangeBtns").addEventListener("click", (e) => {
    const btn = e.target.closest(".range-btn");
    if (!btn) return;
    // Replay is a daily-bar exercise: an intraday view would show detail the
    // session cursor cannot step through.
    if (paper.mode === "replay") {
      el("paperRangeNote").textContent = "Replay steps in daily bars.";
      return void refreshReplay();
    }

    paper.range = Number(btn.dataset.range);
    document.querySelectorAll("#paperRangeBtns [data-range]").forEach((b) =>
      b.classList.toggle("active", b === btn)
    );
    if (paper.stock) drawBars(paper.stock.bars ?? []);
  });

  el("paperOrderType").addEventListener("change", (e) => {
    el("paperLimit").hidden = e.target.value !== "LIMIT";
  });
  ["paperQty", "paperExchange"].forEach((id) =>
    el(id).addEventListener("change", () => {
      if (id === "paperExchange" && paperTicker()) loadStock(paperTicker());
      paperUpdatePreview();
    })
  );

  el("paperReplayBar").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-step]");
    if (!btn) return;
    try {
      await api(`/replay/step?bars_forward=${btn.dataset.step}`, { method: "POST" });
      await refreshReplay();
    } catch (err) {
      el("paperModeMsg").textContent = err.message;
    }
  });

  el("paperOverlays").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-overlay]");
    if (!btn) return;
    const key = btn.dataset.overlay;
    paper.overlays[key] = !paper.overlays[key];
    btn.classList.toggle("active", paper.overlays[key]);
    if (key === "patterns") {
      if (paper.overlays.patterns && !paper.patternReport) loadPatterns(paperTicker());
      else renderPatterns();
      return;
    }
    if (key === "candles") {
      if (paper.overlays.candles && !paper.candleReport) loadCandles(paperTicker());
      else {
        renderCandleMarks();
        renderSummary();
      }
      return;
    }
    if (paper.stock) drawBars(paper.stock.bars ?? []);
  });

  el("paperSubmit").addEventListener("click", submitOrder);

  el("paperCapitalBtn").addEventListener("click", async () => {
    const current = paper.account?.opening_balance ?? 100000;
    const entered = prompt(
      "Starting capital (₹).\n\nUse what you could actually invest — practising with more trains position sizing you can't afford.",
      String(current)
    );
    const amount = Number(entered);
    if (!amount || amount <= 0) return;
    await api("/paper/opening-balance", { method: "PUT", body: JSON.stringify({ amount }) });
    await loadPaper();
    toast(`Starting capital set to ${money(amount)}`);
  });

  el("paperResetBtn").addEventListener("click", async () => {
    if (!confirm("Clear every paper trade and start over?")) return;
    await api("/paper/reset", { method: "POST" });
    await loadPaper();
    toast("Paper book cleared");
  });

  loadPaper();
  loadQuickPicks();
})();
