# FinAI

A personal portfolio review, forecasting, and stock-insight tool. See the
[product roadmap](https://claude.ai/code/artifact/78b5e82b-97cc-43ff-a416-eabe1c2519a1)
for the full plan — this repo currently implements **Phase 1: manual portfolio
dashboard**.

## Status

Backend (FastAPI) and a static frontend it serves directly — no Node/build
step required yet. React + Tauri packaging (mobile/Windows/EXE) comes in a
later phase once the toolchain for those is set up.

## Prerequisites

You'll need Python 3.11+ and `pip`. On a fresh Mac, if `python3` isn't found,
install the Xcode Command Line Tools first:

```
xcode-select --install
```

## Run it

One-time setup:

```
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Then, from the repo root, every time you want to start the app:

```
source backend/.venv/bin/activate
python3 main.py
```

Open http://localhost:8000 — the dashboard is served directly by the
backend. `Ctrl+C` to stop. `main.py` runs with auto-reload, so editing
backend code picks up changes without restarting.

## Test it

```
cd backend
source .venv/bin/activate
pytest
```

## Using it

- **Add a transaction** manually (symbol, date, buy/sell, quantity, price), or
- **Import a CSV** — a transaction/tradebook export from your broker. Column
  names don't need to match exactly; common variants across Zerodha, Groww,
  and Upstox exports are recognized automatically. Rows that can't be parsed
  are skipped and reported, not silently dropped.
- **Set a current price** per symbol in the Holdings table — there's no live
  price feed yet (that's Phase 2), so current value/returns need a manual
  price until then.
- **Upload a broker holdings statement** (.xlsx) — a stock holdings statement
  or a mutual fund holdings statement export. The type is auto-detected from
  the file's header row. These are shown separately from the transaction
  ledger above (with the broker's own reported returns/XIRR) since a holdings
  statement is a point-in-time snapshot with no per-trade dates to recompute
  XIRR from correctly.

Portfolio data lives as plain JSON under `backend/data/` — easy to inspect,
and gitignored since it's personal financial data.

## What's implemented

- Average-cost holding aggregation per symbol (not FIFO/LIFO tax lots —
  correct for performance tracking, not for tax-lot-precise capital gains).
- XIRR (money-weighted return) and absolute return, per-holding and
  portfolio-wide.
- Realized vs. unrealized P&L.
- Tolerant CSV import with per-row error reporting.

## What's next (per the roadmap)

- Phase 2: broker API sync (Kite Connect / Upstox / SmartAPI) as an
  alternative to manual CSV import, plus scheduled price refresh.
- Phase 3: technical analysis / charting.
- Phase 4: forecasting engine.
- Phase 6: React + Tauri (Windows/EXE) + Capacitor (mobile) shells around
  this same backend API.
