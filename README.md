# FinAI

A personal portfolio review, forecasting, and stock-insight tool that runs
locally on your own machine — your financial data never leaves it. See
[ROADMAP.md](ROADMAP.md) for the full plan; this repo currently implements
**Phase 1: manual portfolio dashboard**.

## Status

Backend (FastAPI) and a static frontend it serves directly — no Node/build
step required yet. React + Tauri packaging (mobile/Windows/EXE) comes in a
later phase once the toolchain for those is set up.

## Prerequisites

You'll need Python 3.9+ and `pip` (developed and tested on 3.9.6, the version
Apple's Command Line Tools ship). On a fresh Mac, if `python3` isn't found,
install the Command Line Tools first:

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
python3 main.py
```

That's it — no need to activate the virtualenv first, and no need to select
an interpreter if you're clicking "Run" in an editor. `main.py` detects
`backend/.venv` and re-executes itself with that interpreter automatically.

It opens http://localhost:8000 in your browser on startup. `Ctrl+C` to stop.
Auto-reload is on, so editing backend code picks up changes without a
restart.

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
  portfolio-wide. Absolute return is measured against only the priced
  portion of the portfolio, so an unpriced holding reads as "unknown"
  rather than a spurious loss.
- Realized vs. unrealized P&L.
- Tolerant CSV import with per-row error reporting.
- Broker holdings-statement (.xlsx) import for stocks and mutual funds,
  with the statement type auto-detected from its header row.
- Technical analysis: candlestick charting with SMA/EMA/Bollinger overlays,
  a volume pane, RSI/MACD/ATR, and swing support/resistance levels.

## Analysis

Indicators are **computed locally** from cached price bars rather than
fetched pre-calculated from a vendor. A signal you can trace back to its
inputs can be explained; a vendor's "BUY" cannot. The engine reports each
indicator with the number behind it and counts how they split — it
deliberately stops short of a verdict, and names the disagreement when
indicators conflict.

Holdings are matched to tickers in three layers, most reliable first: a
manual override you pin, then ISIN → NSE symbol from NSE's published equity
master (deterministic — an ISIN identifies exactly one security), then a
name search for ETFs, whose INF-series ISINs are absent from that master.

Price history comes from Yahoo Finance via `yfinance` and is cached in
SQLite at `backend/data/market_cache.db`, so charts redraw without a network
round-trip and keep working offline. If a refresh fails, cached bars are
served rather than breaking the chart. The provider is injected, so
swapping in a broker API later touches one function.

Charting uses TradingView's Lightweight Charts, vendored under
`frontend/vendor/` (Apache 2.0) rather than loaded from a CDN, so the app
stays self-contained and no third party learns which symbols you view.

## What's next (per the roadmap)

- Phase 2: broker API sync (Kite Connect / Upstox / SmartAPI) as an
  alternative to manual CSV import, plus scheduled price refresh.
- Phase 3 (remaining): fundamentals — `yfinance` basics plus Screener.in's
  per-company Excel export through the existing `.xlsx` pipeline. Screener
  has no public API, so automated scraping is deliberately avoided.
- Corporate actions (splits, bonus issues): without them, historical XIRR
  silently misreads a 1:2 split as a 50% loss.
- Phase 4: forecasting engine.
- Phase 6: React + Tauri (Windows/EXE) + Capacitor (mobile) shells around
  this same backend API.
- Track S: paper trading & skill engine — a simulator, historical replay, and
  backtester sharing one matching engine and one India-exact cost model. Full
  spec in [PAPER_TRADING.md](PAPER_TRADING.md).
