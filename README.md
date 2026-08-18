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
- **Analyse a ticker** on the Analysis page for charting, signals,
  structure, and patterns.
- **Analyse statements** on the Fundamentals page — paste the income
  statement, balance sheet, and cash flow lines as JSON, oldest period
  first. An ITC FY23–FY24 example is preloaded, and its output can be
  checked against ITC's published ratios.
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
  a volume pane, RSI/MACD/ATR/OBV, fitted trendlines and channels,
  clustered support/resistance zones with polarity flips, a multi-timeframe
  read, and candlestick pattern recognition.
- Fundamental analysis: 46 ratios across six families from posted
  statements, on Indian disclosure bases, with trends, a DuPont
  decomposition, and flags.

## Analysis

Indicators are **computed locally** from cached price bars rather than
fetched pre-calculated from a vendor. A signal you can trace back to its
inputs can be explained; a vendor's "BUY" cannot. The engine reports each
indicator with the number behind it and counts how they split — it
deliberately stops short of a verdict, and names the disagreement when
indicators conflict.

Four lenses are assembled and kept separate, because they fail differently:
momentum indicators, chart structure (trendlines, channels, level zones),
candlestick patterns, and the same series read weekly and monthly. An
oscillator can sit oversold for weeks inside an intact downtrend; a
trendline says nothing about whether a move is stretched. Blending them
would hide exactly the disagreements worth seeing.

**Candlestick patterns** (`patterns.py`) cover the full single-, double-,
triple- and four-bar taxonomy plus the confirmation patterns. Two things
make it more than a badge generator. Context names the pattern rather than
shape alone — the same candle is a Hammer after a decline and a Hanging Man
after a rise, so a shape appearing without the trend a reversal needs is
reported and flagged as unsupported rather than dressed up. And every
pattern carries a trigger level with whether the next session closed
through it, so an unconfirmed pattern reads as pending. Sizes are measured
against ATR and against the bar's own range, never in rupees.

**Market structure** (`structure.py`) fits trendlines to recent swing
pivots (translated clear so a support line sits *under* the lows), a
regression channel with parallel rails, and support/resistance clustered
into zones — a price tested six times is one level, not six. A zone is
labelled by where it sits relative to price now, which is what makes a
change in polarity visible: a level built from lows that now caps price
from above.

**Fundamentals** (`fundamentals.py`) computes ratios on Indian disclosure
bases, which differ from the textbook in ways that matter: turnover and
return ratios divide by the *average* balance, inventory turnover uses
revenue rather than COGS, and ROE is struck on profit before exceptional
items. The tests reconcile against ITC Limited's own FY24 disclosures
(current ratio 2.91, ROE 29.22%, inventory turnover 5.98, receivables
turnover 24.66, net capital turnover 2.94) — an implementation checked
against an outside reference is checked, and one checked against itself is
not. Ratios that cannot be computed say why: an average denominator has no
opening balance in the earliest period, and reporting zero there would be a
fabrication.

**Reading** (`reading.py`) is the section that looks *across* the four
lenses rather than adding a fifth. It reports whether they agree, how many
of the detected patterns actually had the prior trend a reversal needs, how
often the next session followed through — quoted beside the unconditional
up-day rate and explicitly labelled *not* an edge, because a win rate
without a baseline is the easiest way to fool yourself — and what a round
trip costs against the stock's own average daily range. It closes with what
the analysis deliberately does not tell you: no verdict, no pattern base
rates yet, no peer context, no corporate-action handling. The Method panel
beside it records the six decisions that separate this from a screener, and
why each one was made.

**Base rates** (`baserate.py`) answer the question the signals cannot: how
often has this actually worked *on this stock*. Setups are edge-triggered
(RSI below 30 for fifteen sessions is one setup, not fifteen), measured
against the unconditional behaviour of the same stock over the same window,
tested for significance, and net of real charges. Candlestick patterns are
covered alongside the indicator setups, including two rules that exist to
audit the detector rather than to find a trade: a control group of the same
shapes *without* the prior trend a reversal needs, and a variant entered on
the confirming bar rather than on the pattern. If requiring context or
waiting for confirmation does not beat its control, that is worth knowing.
Most setups come back "no measurable edge" — that is the finding.

Statements are posted to `POST /api/fundamentals` rather than scraped —
Screener.in has no public API and its terms do not permit automated
collection, so the deliberate design is a paste-or-upload path.
`GET /api/fundamentals/definitions` publishes the same registry the
computation uses, so the documented numerator cannot drift from the
computed one.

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
- Phase 3 (remaining): statement ingestion straight from a Screener.in
  per-company Excel export through the existing `.xlsx` pipeline, so the
  Fundamentals page stops needing hand-entered JSON.
- Peer comparison: the ratio engine reads one company at a time, and a
  ratio only means something against its sector.
- Corporate actions (splits, bonus issues): without them, historical XIRR
  silently misreads a 1:2 split as a 50% loss, and per-share series
  misreport a bonus issue as a fall.
- Phase 4: forecasting engine.
- Phase 6: React + Tauri (Windows/EXE) + Capacitor (mobile) shells around
  this same backend API.
- Track S: paper trading & skill engine — a simulator, historical replay, and
  backtester sharing one matching engine and one India-exact cost model. Full
  spec in [PAPER_TRADING.md](PAPER_TRADING.md).
