const API = "/api";

const fmtMoney = (n) =>
  n === null || n === undefined ? "—" : `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const fmtPct = (n) => (n === null || n === undefined ? "—" : `${n > 0 ? "+" : ""}${n.toFixed(2)}%`);
const signClass = (n) => (n === null || n === undefined ? "" : n >= 0 ? "gain" : "loss");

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

function renderSummary(summary) {
  document.getElementById("asOf").textContent = `as of ${summary.as_of}`;

  const cards = [
    { label: "Invested", value: fmtMoney(summary.total_invested) },
    { label: "Current value", value: fmtMoney(summary.total_current_value) },
    {
      label: "Absolute return",
      value: fmtPct(summary.absolute_return_pct),
      cls: signClass(summary.absolute_return_pct),
    },
    { label: "XIRR", value: summary.xirr_pct === null ? "—" : fmtPct(summary.xirr_pct), cls: signClass(summary.xirr_pct) },
    { label: "Realized P&L", value: fmtMoney(summary.total_realized_pnl), cls: signClass(summary.total_realized_pnl) },
    { label: "Unrealized P&L", value: fmtMoney(summary.total_unrealized_pnl), cls: signClass(summary.total_unrealized_pnl) },
  ];
  document.getElementById("summaryRow").innerHTML = cards
    .map(
      (c) => `<div class="stat-card"><div class="label">${c.label}</div><div class="value ${c.cls || ""}">${c.value}</div></div>`
    )
    .join("");

  const unpricedPanel = document.getElementById("unpricedPanel");
  if (summary.unpriced_symbols.length) {
    unpricedPanel.hidden = false;
    unpricedPanel.querySelector(".notice").textContent =
      `No current price set for: ${summary.unpriced_symbols.join(", ")} — set one below to include it in current value & returns.`;
  } else {
    unpricedPanel.hidden = true;
  }

  const tbody = document.querySelector("#holdingsTable tbody");
  if (!summary.holdings.length) {
    tbody.innerHTML = `<tr class="empty-row"><td colspan="7">No holdings yet — add a transaction or import a report.</td></tr>`;
    return;
  }
  tbody.innerHTML = summary.holdings
    .map(
      (h) => `
      <tr>
        <td>${h.symbol}</td>
        <td class="num">${h.quantity}</td>
        <td class="num">${fmtMoney(h.avg_buy_price)}</td>
        <td class="num">
          <input class="price-input" data-symbol="${h.symbol}" type="number" step="any" min="0"
            value="${h.current_price ?? ""}" placeholder="set price" style="width:90px" />
        </td>
        <td class="num">${fmtMoney(h.current_value)}</td>
        <td class="num ${signClass(h.unrealized_gain)}">${fmtMoney(h.unrealized_gain)} (${fmtPct(h.unrealized_gain_pct)})</td>
        <td class="num ${signClass(h.xirr_pct)}">${h.xirr_pct === null ? "—" : fmtPct(h.xirr_pct)}</td>
      </tr>`
    )
    .join("");

  tbody.querySelectorAll(".price-input").forEach((input) => {
    input.addEventListener("change", async (e) => {
      const symbol = e.target.dataset.symbol;
      const price = parseFloat(e.target.value);
      if (!price || price <= 0) return;
      await api(`/prices/${encodeURIComponent(symbol)}`, { method: "PUT", body: JSON.stringify({ price }) });
      await refreshAll();
    });
  });
}

function renderTransactions(transactions) {
  const tbody = document.querySelector("#txnTable tbody");
  if (!transactions.length) {
    tbody.innerHTML = `<tr class="empty-row"><td colspan="6">Nothing logged yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = transactions
    .map(
      (t) => `
      <tr>
        <td>${t.date}</td>
        <td>${t.symbol}</td>
        <td>${t.type}</td>
        <td class="num">${t.quantity}</td>
        <td class="num">${fmtMoney(t.price)}</td>
        <td><button class="icon-btn" data-id="${t.id}" title="Delete">✕</button></td>
      </tr>`
    )
    .join("");

  tbody.querySelectorAll(".icon-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/transactions/${btn.dataset.id}`, { method: "DELETE" });
      await refreshAll();
    });
  });
}

async function refreshAll() {
  const [summary, transactions] = await Promise.all([
    api("/portfolio/summary"),
    api("/transactions"),
  ]);
  renderSummary(summary);
  renderTransactions(transactions);
}

document.getElementById("txnForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  const payload = {
    symbol: form.get("symbol").trim().toUpperCase(),
    date: form.get("date"),
    type: form.get("type"),
    quantity: parseFloat(form.get("quantity")),
    price: parseFloat(form.get("price")),
  };
  await api("/transactions", { method: "POST", body: JSON.stringify(payload) });
  e.target.reset();
  await refreshAll();
});

document.getElementById("importForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  const result = await api("/transactions/import-csv", { method: "POST", body: form });
  const resultEl = document.getElementById("importResult");
  resultEl.textContent = `Imported ${result.imported} row(s).` + (result.skipped.length ? ` Skipped: ${result.skipped.join("; ")}` : "");
  e.target.reset();
  await refreshAll();
});

refreshAll().catch((err) => {
  document.getElementById("summaryRow").innerHTML = `<div class="stat-card"><div class="label">Error</div><div class="value loss">${err.message}</div></div>`;
});
