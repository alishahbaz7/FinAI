# FinAI

A personal portfolio review, forecasting, and stock-insight tool that runs
locally on your own machine — your financial data never leaves it. See
[ROADMAP.md](ROADMAP.md) for the full plan and
[PAPER_TRADING.md](PAPER_TRADING.md) for the simulator spec.

## Status

**Working today:** portfolio dashboard, a single Analysis screen combining
chart + fundamentals + structure + a live paper-trading book, historical
replay, a trade journal with scorecard, an India-exact cost model, and the
base-rate engine that measures whether any of it works.

**278 tests, no network required** — every provider is injected.

| Area | State |
|---|---|
| Portfolio dashboard, CSV/XLSX import, XIRR | Done |
| Technical analysis: chart, overlays, volume, RSI/MACD/ATR, levels | Done |
| Fundamentals: market cap, P/E, book value, ROE, ROCE, growth | Done |
| Trade costs: STT, exchange, SEBI, stamp, GST, DP — versioned | Done |
| Base rates + significance + false-discovery-rate control | Done |
| Chart patterns, 34 candlestick formations, regime | Done |
| Paper trading: orders, pessimistic fills, positions, P&L | Done |
| Replay: hidden right edge, fills on the next bar | Done |
| Journal & scorecard: expectancy in R, plan adherence, flags | Done |
| Capital-gains tax (STCG/LTCG) | Built, not surfaced |
| Intraday candles + intraday replay | Built, not surfaced |
| Broker API sync, forecasting, packaged shells | Not started |

**The headline finding.** Three families of signal have now been measured on
this data — 12 indicator setups, chart patterns, and 34 candlestick
formations — across major symbols at 1 to 120-day horizons. After
false-discovery-rate control, **none carries an edge**. What does move the
odds is holding period: net of all charges, one-day holds win about 43% of
the time and 120-day holds 65–70%. The tooling below is built around that
result rather than against it.

A FastAPI backend serves a static frontend directly — no Node or build step.
React + Tauri packaging (mobile/Windows/EXE) comes later; it reuses this
same backend API unchanged.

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

The suite needs no network access — price providers and downloads are
injected, so it runs offline and deterministically. Indicators are checked
against published reference values (Wilder's own RSI worked example) rather
than against themselves, and the charge model against golden fixtures.

If a test ever slows down noticeably, suspect a real network call leaking in
through a missing injected provider.

## Using it

- **Add a transaction** manually (symbol, date, buy/sell, quantity, price), or
- **Import a CSV** — a transaction/tradebook export from your broker. Column
  names don't need to match exactly; common variants across Zerodha, Groww,
  and Upstox exports are recognized automatically. Rows that can't be parsed
  are skipped and reported, not silently dropped.
- **Set a current price** per symbol in the Holdings table. Holdings
  valuation still uses prices you enter — the live feed powers the Analysis
  screen, not portfolio marking, until broker sync lands in Phase 2.
- **Upload a broker holdings statement** (.xlsx) — a stock holdings statement
  or a mutual fund holdings statement export. The type is auto-detected from
  the file's header row. These are shown separately from the transaction
  ledger above (with the broker's own reported returns/XIRR) since a holdings
  statement is a point-in-time snapshot with no per-trade dates to recompute
  XIRR from correctly.
- **Analyse a stock** — search by company name (no need to know the ticker;
  the NSE master is searched locally, so renamed and demerged companies are
  findable). One screen gives you the chart with overlays and volume, this
  session's OHLC, the 52-week range and where price sits in it, momentum
  readings, support and resistance, fundamentals, chart patterns and
  candlestick formations — each with its measured track record where one
  exists.
- **Paper trade from the same screen** — market or limit orders with real
  charges. Every order needs a one-line reason, which the scorecard later
  grades you against.
- **Replay a past date** — same screen, Replay mode. The future is withheld
  server-side and orders fill on the next bar.

Everything lives under `backend/data/`: holdings and transactions as plain
JSON you can inspect, price history in a SQLite cache. The whole directory
is gitignored — it holds personal financial data, and the price cache
reveals which symbols you've looked at.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/overview` | Combined dashboard figures across all books |
| `GET /api/portfolio/summary` | Manual transaction book: holdings, XIRR, P&L |
| `GET,POST /api/transactions` | List / add transactions |
| `POST /api/transactions/import-csv` | Tradebook import |
| `POST /api/holdings/import-xlsx` | Holdings-statement import |
| `GET /api/symbols/search` | Company name or ticker → ranked matches |
| `GET /api/analysis/{symbol}` | Bars, indicators, signals, levels |
| `GET /api/analysis/holdings` | Your holdings mapped to tickers |
| `PUT /api/analysis/overrides` | Pin a holding to a ticker when lookup is wrong |
| `GET /api/fundamentals/{symbol}` | Valuation, ROE/ROCE, growth |
| `GET /api/patterns/{symbol}` | Swing pivots, chart patterns, regime |
| `GET /api/candlesticks/{symbol}` | Candlestick formations with context |
| `GET /api/candlesticks/patterns` | The 34 formations and their rules |
| `GET /api/baserates/{symbol}` | Measured track record of each signal |
| `GET /api/baserates/setups` | Every measurable setup |
| `POST /api/charges/estimate` | Itemised cost of a hypothetical trade |
| `GET /api/charges/schedule` | The rate card those costs come from |
| `GET,POST /api/paper/*` | Account, orders, fills, quote, reset |
| `POST /api/replay/sessions`, `/step`, `/orders` | Historical replay |
| `GET /api/journal/scorecard` | Expectancy, adherence, behavioural flags |
| `GET /api/journal/trades` | FIFO-matched closed trades |
| `GET /api/journal/tax` | Capital-gains tax by financial year |
| `GET /api/intraday/{symbol}` | Intraday candles (built, unsurfaced) |

38 endpoints in total. Interactive docs at http://localhost:8000/docs while the app is running.

## What's implemented

The status table above lists what exists. A few implementation choices worth
knowing, because they affect how the numbers should be read:

- **Average-cost aggregation** per symbol for the portfolio (not FIFO tax
  lots) — right for tracking performance, not for tax-lot-precise gains.
- **FIFO matching** in the scorecard, deliberately different: grading a
  decision needs one entry carrying one thesis closed at one exit, and
  averaging entries destroys that link.
- **Absolute return** is measured only against the priced portion of the
  portfolio, so an unpriced holding reads as "unknown" rather than a loss.
- **Entry charges are capitalised** into cost basis, so the average price
  shown is the level you must actually clear to break even.
- **All money arithmetic runs in `Decimal`** — binary floats round ₹0.285 to
  ₹0.28 where a broker bills ₹0.29.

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

A ticker with only a handful of bars is rejected rather than charted. Thin
data still computes indicators and draws a chart, which looks authoritative
while resting on nothing — BSE symbols are the usual culprit, so the error
names the NSE equivalent to try instead.

## Paper trading

The **Paper Trading** tab is a working simulator: search a company by name,
pick NSE or BSE, and place market or limit orders against real prices with
real charges. Positions, cash and P&L update from the fill log.

What it refuses to fake:

- **Market orders pay slippage** (5bp), so you never fill at the screen price.
- **Limit orders only fill if the session traded through your limit.** A limit
  that was never reached comes back rejected, with the session's high and low
  — which is what would have happened for real.
- **Average cost includes the charges you paid to get in**, so the price shown
  is the one you must actually clear to break even.
- **No short selling** — delivery shorts aren't permitted in India, so the
  simulator won't teach a trade you can't place.

Every order requires a one-line reason before it will submit. That's the
point rather than friction for its own sake: a trade with no stated reason
can't be reviewed afterwards, and reviewing your own reasoning is how
discretionary skill actually improves.

Set starting capital to what you could really invest — practising position
sizing with ten times your actual capital trains a habit you can't afford.

## Scorecard

Closing a position feeds the **Scorecard** on the same tab. It grades the
trading rather than the stock picking — because the base-rate work below
found essentially no edge in the signals themselves, which puts whatever edge
exists into sizing, risk and execution.

- **Expectancy in R** leads, not rupee P&L: R is multiples of the risk your
  own stop defined, so it measures skill independently of position size.
  Trades placed without a stop have no R and are counted separately rather
  than assumed to have risked nothing.
- **Plan adherence** — what share of trades with a stated target or stop
  actually exited that way. The best single predictor of whether paper
  results survive contact with real money.
- **Behavioural flags** — holding losers longer than winners, same-day
  re-entry after a loss, size jumping after a win, trading without stops,
  and charges eating your gross winnings.

Trades are matched **FIFO**, not by average cost: a scorecard needs one
entry carrying one thesis, closed at one exit. Averaging entries destroys the
link between a decision and its outcome, which is the only thing being graded.

## Replay

The **Replay** tab drops you at a random past date with the future hidden and
lets you trade forward one bar at a time. Live markets give a swing trader
maybe two hundred decisions a year; this gives two hundred in an afternoon.

Two rules make it worth doing:

- **The right edge is hidden server-side.** `/api/replay/bars` returns bars up
  to the cursor and nothing beyond. There is no client-side clamp to bypass,
  because future bars never reach the page at all.
- **Orders fill on the next bar's open**, never the bar you are looking at.
  Filling on the current close would mean trading on information you only had
  after deciding — the single most common way a backtest prints money it
  could not have made.

## Patterns

`GET /api/patterns/{symbol}` reports swing pivots, named patterns (double
tops and bottoms, head and shoulders, triangles) and the trend/volatility
regime around them.

The swing threshold is **ATR-scaled, not a fixed percentage** — a 3% swing is
noise in a ₹40 smallcap and a major reversal in HDFCBANK, and a fixed
threshold makes that look like a difference between the stocks rather than a
bug in the tool. Every pattern names the pivots that formed it and the level
that would invalidate it.

It deliberately emits no recommendation. The base-rate work below found
essentially no edge in classic setups, so a detector announcing "bullish —
buy" would assert something the evidence in this same codebase contradicts.

## Base rates

`GET /api/baserates/{symbol}` answers the question an indicator reading
can't: *how often has this actually worked on this stock?* For each signal
the analysis engine reports, it finds every prior occurrence in that
symbol's history and measures what happened next, net of real charges.

Three guards keep the answer honest, and they matter more than the feature:

- **Occurrences are edge-triggered.** RSI can sit below 30 for fifteen
  sessions; that is one setup, not fifteen.
- **Every rate is quoted against a baseline** — the stock's unconditional
  win rate over the same horizon. A 58% signal on a stock that rises 56% of
  the time anyway has found nothing.
- **A two-sided binomial test** has to clear p < 0.05 before a gap is called
  real. Without it, a pure random walk produces confident-looking findings.

**The study, at delivery/short-term horizons.** Twelve setups across eight
major symbols at 1, 5, 20, 60 and 120 trading days — 399 tests. Sixteen looked
significant on raw p-values, which is roughly the number pure chance produces
at p < 0.05, and five of those pointed *opposite* to their own setup's implied
direction. Under Benjamini-Hochberg false-discovery-rate control, **zero
survive**.

What does show up is the baseline. Unconditional win rate by holding period,
net of all charges:

| Horizon | 1d | 5d | 20d | 60d | 120d |
|---|---|---|---|---|---|
| RELIANCE | 43.8% | 52.1% | 51.9% | 56.7% | 69.6% |
| HDFCBANK | 42.1% | 49.0% | 55.5% | 60.2% | 65.5% |
| Nifty 50 | 41.0% | 52.4% | 60.5% | 65.6% | 70.5% |

One-day holds lose more often than they win — costs are charged before the
move has room to happen. The edge that is actually visible in this data is
holding period, not signal selection.

**Candlesticks, and what conditioning does to them.** All 34 formations from
the standard cheat sheet are implemented and base-rated. Across 7 symbols at
1/5/20/60-day horizons, 472 testable combinations, **none survives**
false-discovery-rate control.

The more useful result came from testing the textbook claim properly — that a
reversal pattern works *in the opposing trend, on volume, at the range
extreme*. Conditioning was applied in a pre-specified progression rather than
searched, and the sample collapses:

| Condition | Testable combinations | Median occurrences | Survive FDR |
|---|---|---|---|
| Pattern alone | 236 | 77 | 1 (pointing the wrong way) |
| + right trend | 70 | 32 | 0 |
| + volume ≥ 1.5× | **0** | — | 0 |
| + at range extreme | 0 | — | 0 |

On ten years of RELIANCE, "bullish engulfing in a downtrend on high volume
near the lows" occurs **four times**. A hammer in that full context: zero.
The textbook setup is not wrong so much as **unfalsifiable** — it happens too
rarely to ever accumulate evidence, which is worth knowing before betting on
one.

Expect most results to read "no measurable edge". Run over ten years of
RELIANCE, *every one of the twelve setups does*. That is the finding, not a
bug — and it is the most useful thing the tool can tell you before you risk
money on a chart pattern.

Costs come from `app/sim/charges.py`, so a base rate reflects what you would
actually have kept. `POST /api/charges/estimate` exposes the same model
directly for a single trade, and `GET /api/charges/schedule` returns the
versioned rate card behind it.

## What's next

In the order I'd actually do them.

1. **Measure your own trades.** Once thirty-odd paper trades are logged, run
   the same base-rate machinery over *your* setups rather than the textbook's.
   That is the only pattern library not yet tested, and the only one where an
   edge would be yours.
2. **Surface the tax module.** Built and tested, not wired to a screen. For a
   1-day-to-6-month holder every gain is short-term at 20%, which dwarfs the
   ~0.11% trading cost floor the app already models to the paisa.
3. **Screener.in `.xlsx` import.** The honest route to 10-year quarterly
   history, segment data and shareholding — none of which yfinance carries.
   Their per-company Excel export goes through the existing import pipeline;
   no scraping.
4. **Broker API sync** (Phase 2) so holdings and prices stop needing manual
   entry.
5. **Packaging** (Phase 6). Note that distribution, not personal use, is what
   the SEBI advisory constrains — see [PAPER_TRADING.md](PAPER_TRADING.md).

Deliberately parked: intraday data and intraday replay (built and tested, but
the provider only keeps 7 days of 1-minute history, which suits neither a
delivery style nor deep replay), and forecasting (hard to justify given the
base-rate results above).

## Working on this codebase

`FINAI_DATA_DIR` redirects all persistent storage. Use it for any throwaway
server or experiment:

```
FINAI_DATA_DIR=/tmp/finai-scratch python3 main.py
```

This exists because it did not: a verification run once issued a reset
against the live app and destroyed a real paper-trading book. `backend/data/`
is gitignored, so nothing was recoverable.
