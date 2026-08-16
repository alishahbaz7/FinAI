# FinAI — Product Roadmap

A personal portfolio review, forecasting, and stock-insight tool. Runs
locally on your own machine; your financial data never leaves it.

**Status:** Phases 1 and 3 complete, and most of Track S (the simulator)
landed early. What exists: portfolio dashboard, a single Analysis screen
(chart + fundamentals + structure + paper book), historical replay, trade
journal and scorecard, an India-exact cost model, and a base-rate engine with
significance and false-discovery-rate control.

**What the base-rate engine found, which reshaped the plan.** Three families
of signal — 12 indicator setups, chart patterns, and 34 candlestick
formations — measured across major symbols at 1 to 120-day horizons. After
FDR control, none carries an edge. Conditioning candlesticks on their
textbook context (right trend, volume, range extreme) does not sharpen them;
it reduces the sample to zero testable cases, because the full setup occurs
about four times in a decade.

What *does* move the odds is holding period: net of charges, one-day holds
win ~43% of the time, 120-day holds 65–70%. Sections 2 and 3 below were
written before that evidence existed; treat their forecasting and
signal-generation ambitions with the scepticism the data now warrants.

---

## Platform: one core, three shells

Mobile → Windows → standalone EXE is a priority order, not three separate
products. One web-based core, wrapped per target:

| Layer | Choice | Covers | Why |
|---|---|---|---|
| UI core | React + TypeScript | All shells | One codebase; largest charting/table ecosystem. |
| Mobile shell | Capacitor | Android first, iOS later | Wraps the same web core natively; mature secure-storage plugins. |
| Windows / EXE shell | Tauri | Windows, later macOS/Linux | Ships a real `.exe` (~10MB, no bundled Chromium); the "worst case" fallback with no extra rework. |
| Backend | Python (FastAPI) | All shells, shared | Best library support for data, indicators, and forecasting. |

**Alternative:** Flutter gives mobile + Windows from one codebase with a more
native feel, at the cost of a smaller finance/charting ecosystem and a second
language alongside the Python backend.

**Current implementation** is deliberately simpler than the above: a FastAPI
backend serving a static HTML/JS frontend, no build step. The React/Tauri/
Capacitor shells come in Phase 6 and reuse this same backend API unchanged.

---

## 1 · Portfolio review & performance

| Area | What it does |
|---|---|
| Holdings sync | CAS (CDSL/NSDL) parsing; broker APIs (Kite Connect, Upstox, Angel One SmartAPI); manual CSV/XLSX import as the always-works fallback. |
| Return metrics | XIRR and CAGR per holding and portfolio-wide; absolute vs. annualized; realized vs. unrealized. |
| Risk metrics | Volatility, Sharpe ratio, max drawdown, sector & market-cap concentration, correlation across top holdings. |
| Benchmark view | Portfolio return curve vs. Nifty 50 / Sensex / relevant sector index over the same window. |
| Allocation map | Sector, market-cap, asset-class breakdown, with a flag when one position or sector dominates. |
| Rebalancing nudges | Threshold-based alerts when allocation drifts past a band you set. |

---

## 2 · Trend forecasting across horizons

Different horizons need different methods — one model faking all four is where
most DIY tools quietly go wrong.

| Horizon | Method | Rationale |
|---|---|---|
| 1 month | Technical momentum | RSI, MACD, moving-average crossovers, volume trend. Price action dominates. |
| 3 months | Technical + catalysts | Momentum blended with earnings calendar, sector rotation, corporate actions. |
| 6 months | Fundamentals-weighted | Earnings growth, valuation vs. history, macro backdrop outweigh chart patterns. |
| 12 months | Valuation & cycle | Position in valuation range and economic cycle; scenario bands, not point forecasts. |

Build order: transparent statistical baselines (moving-average trend, seasonal
decomposition) **before** LSTM/gradient-boosted models — the baseline is
auditable, which matters when a forecast is wrong. Every output renders as a
**range with a confidence band**, never a single number.

> **Honest framing:** no model — yours or a vendor's — reliably predicts stock
> prices at these horizons. This is decision support (trend, momentum, scenario
> context), not a prediction engine.

---

## 3 · Stock guidance & technical analysis

- **Technical:** RSI, MACD, Bollinger Bands, support/resistance, volume-price
  divergence, chart pattern flags — on an interactive candlestick chart.
- **Fundamental:** P/E and P/B vs. sector median, ROE, debt-to-equity,
  revenue/earnings growth trend, promoter holding change.
- **Sentiment:** Lightweight NLP over recent news headlines and analyst rating
  changes — a directional signal, clearly labeled as such.
- **Peer view:** Same-sector comparison so numbers are read in context.

---

## Beyond the brief

| Feature | What it adds |
|---|---|
| Goal-based tracking | Map holdings to real goals (retirement, house, education) with a required-SIP calculator per goal. |
| Tax-aware views | LTCG/STCG split per holding, harvest-loss candidates flagged before March 31, 80C tracking. |
| Risk profiling | A short questionnaire sets your risk band once; every alert is filtered against your actual tolerance. |
| Natural-language Q&A | "How exposed am I to IT stocks?" answered by an LLM with your portfolio as retrieved context. |
| Smart alerts | Price/volume triggers, earnings reminders, corporate actions (splits, dividends, buybacks). |
| Explainability | Every insight links back to the numbers behind it — a "why" you can click into. |

---

## Data sources (India-first)

| Need | Source | Access | Note |
|---|---|---|---|
| Price history | Yahoo Finance via `yfinance` | **In use** · free | Unofficial but works for `.NS`/`.BO`. Spot-checked against a real broker statement: closes matched to the paisa. Swappable — the provider is injected. |
| Symbol master | NSE `EQUITY_L.csv` | **In use** · free | Official ISIN → symbol map; needs a browser User-Agent. Equities only — ETFs use INF-series ISINs and are absent, so they fall back to name search. |
| Charting | TradingView Lightweight Charts | **In use** · Apache 2.0 | **TradingView has no market-data API** — only embeddable widgets and charting libraries. This library renders our own data. The `tradingview-ta` scraping route violates ToS and can break without notice. |
| Holdings sync | Kite Connect / Upstox / Angel One SmartAPI | Paid / free tier | Kite charges a monthly API fee; Upstox and Angel One have free developer tiers. |
| Consolidated statement | CDSL / NSDL CAS PDF | Free | Needs a PDF parser; covers all demat accounts in one file. |
| Mutual fund NAV | AMFI daily NAV file | Free | Plain-text daily file, simple to ingest on a schedule. |
| Fundamentals | `yfinance` basics; Screener.in Excel export | Free | **Screener.in has no public API** — `/api/docs/` returns 404, and the "Screener.in API" products sold on scraper marketplaces are third-party, not official. Its per-company Excel export is the legitimate route and fits the existing `.xlsx` importer. |
| News/sentiment | NewsAPI, financial press RSS | Free tier | Volume caps are fine for a daily-refresh personal tool. |

---

## Architecture

**Today** — one process, no scheduler, nothing leaves the machine except
price fetches:

```
Browser              FastAPI (main.py)            Store (backend/data/)
──────────────       ────────────────────────     ─────────────────────────
static HTML/JS   →   portfolio · holdings     →   transactions.json
served by the        analysis · charges           holdings_*.json
backend itself       baserates                    market_cache.db   (bars)
                             ↓                    nse_equity_master.csv
                     yfinance / NSE (on demand,
                     cached, degrades to stale)
```

**Planned** — the shells wrap this same API, and a scheduler replaces
on-demand fetching:

```
Mobile / Windows / EXE  →  same FastAPI API  →  Scheduler (cron)  →  SQLite
Capacitor · Tauri          unchanged             nightly price,       (or Postgres +
                                                 NAV, news refresh    Timescale later)
```

Keep broker API keys and holdings encrypted at rest, and prefer **local-first
storage** over an always-on cloud backend — it removes an entire class of
hosting and liability concerns while the product is still being validated.
The price cache is part of that surface: it records which symbols you look
at, which is why `backend/data/` is gitignored wholesale.

---

## Compliance

Under SEBI's Investment Adviser Regulations, 2013, giving investment advice
*to other people* for consideration requires registering as a Registered
Investment Adviser. Building and using this for **your own** portfolio is
unaffected — this only becomes relevant if you share it, sell it, or let
someone else act on its output. Keep a visible "for personal, informational
use only — not investment advice" label in the app regardless.

---

## Build phases

| # | Phase | Est. | Key risk |
|---|---|---|---|
| 0 | Scope & data-source lock-in | ~1 week | Broker API approval delays — apply on day one. |
| 1 | **MVP: manual portfolio dashboard** ✅ | 3–4 weeks | Return-metric edge cases (partial sells, bonus, splits). |
| 2 | Live sync & automated refresh | 3–4 weeks | Broker rate limits — build backoff from the start. |
| 3 | **Technical analysis module** ✅ | 3–4 weeks | Charting library touch performance on mobile. |
| 4 | Forecasting engine v1 (statistical) | 4–5 weeks | Overfitting the illusion of accuracy — track every prediction vs. outcome. |
| 5 | Insights, alerts & rebalancing | 3–4 weeks | Alert fatigue — default quiet, user-tuned thresholds. |
| 6 | Packaging: EXE, Windows, mobile | 2–3 weeks | Windows SmartScreen flags unsigned EXEs — budget for a signing cert. |
| 7 | ML forecasting & AI assistant | ongoing | Chasing model sophistication before the baseline proves itself. |
| S | **Paper trading & skill engine** — see [PAPER_TRADING.md](PAPER_TRADING.md) | 16–20 weeks | Dishonest fill/cost modelling makes every downstream number worthless. |

### Track S — paper trading

A parallel track, specced in full in [PAPER_TRADING.md](PAPER_TRADING.md): a
simulator whose matching engine, cost model, and accounting are shared by live
paper trading, historical replay, and headless backtesting — so a setup you
practise by hand can be codified and validated statistically. Depends on the
Phase 2 data layer (and likely absorbs it, since a minute-bar candle store
serves both). Note the SEBI Nov-2024 advisory on virtual trading platforms
covered there — it constrains distribution, not personal use.

### What's actually built

**Phase 1 — portfolio**

- Average-cost holding aggregation per symbol (not FIFO/LIFO tax lots —
  correct for performance tracking, not tax-lot-precise capital gains).
- XIRR (money-weighted return) and absolute return, per-holding and
  portfolio-wide; realized vs. unrealized P&L. Absolute return is measured
  against only the priced portion, so an unpriced holding reads as unknown
  rather than a total loss.
- Tolerant CSV import for broker tradebook exports, with per-row error
  reporting instead of silent drops.
- Broker holdings-statement (.xlsx) snapshot import for stocks and mutual
  funds, auto-detected by header row, shown with the broker's own reported
  returns/XIRR.

**Phase 3 — analysis**

- Indicators computed locally from cached bars — SMA, EMA, RSI (Wilder),
  MACD, Bollinger Bands, ATR, swing support/resistance — so every signal
  traces back to its inputs.
- Signals reported individually with the number behind each, and a summary
  that counts the split and names disagreement. Deliberately no verdict.
- Candlestick charting with overlays and a volume pane, using a vendored
  copy of Lightweight Charts so nothing is fetched from a CDN.
- Three-layer symbol resolution: pinned override → ISIN via NSE's equity
  master → name search for ETFs, whose INF-series ISINs that master omits.
- SQLite price cache that tracks fetch depth per symbol, keeps working
  offline, and serves stale bars rather than breaking when a refresh fails.

**From Track S, landed early**

- India-exact charge model: itemised STT, exchange, SEBI, stamp duty, GST
  and DP charges on versioned rate cards, with a breakeven solver.
- Base rates: how each signal has actually performed on that symbol's own
  history, net of those costs, against an unconditional baseline and a
  significance test. Most setups come back "no measurable edge" — that is
  the finding, and the most useful thing the tool can say before money is
  risked on a chart pattern.

### Next up

1. **Corporate actions** (splits, bonus issues). Without them historical
   XIRR silently misreads a 1:2 split as a 50% loss — a correctness bug in
   figures already on screen, so it outranks new features.
2. **Fundamentals** — `yfinance` basics plus Screener.in's per-company Excel
   export through the existing `.xlsx` pipeline. Screener has no public API
   (`/api/docs/` 404s; the "Screener.in API" products sold elsewhere are
   third-party scrapers), so automated scraping is deliberately avoided.
3. **Phase 2 broker sync**, replacing manual price entry for holdings
   valuation.
