# FinAI — Product Roadmap

A personal portfolio review, forecasting, and stock-insight tool. Runs
locally on your own machine; your financial data never leaves it.

**Status:** Phase 1 complete (manual/statement-driven portfolio dashboard).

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

- **Technical ✅:** RSI, MACD, Bollinger Bands, ATR, OBV volume-price
  divergence, fitted trendlines and channels, clustered support/resistance
  with polarity flips, the full candlestick pattern taxonomy, and a
  multi-timeframe read — on an interactive candlestick chart.
- **Fundamental ✅ (single company):** 46 ratios across six families on
  Indian disclosure bases, statement trends, DuPont decomposition, and
  flags. Reconciled against a real annual report's own disclosures.
- **Sentiment:** Lightweight NLP over recent news headlines and analyst rating
  changes — a directional signal, clearly labeled as such.
- **Peer view:** Same-sector comparison so numbers are read in context. The
  ratio engine reads one company at a time; until this lands, cross-sector
  interpretation is left to the reader with the caveat stated explicitly.

### Method, encoded

The analysis method — Indian ratio bases, the candlestick context rule, the
interpretation traps, and market mechanics — is written up as a skill under
`.claude/skills/equity-analysis/`, so a written analysis and a computed one
agree instead of drifting apart.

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
| Holdings sync | Kite Connect / Upstox / Angel One SmartAPI | Paid / free tier | Kite charges a monthly API fee; Upstox and Angel One have free developer tiers. |
| Consolidated statement | CDSL / NSDL CAS PDF | Free | Needs a PDF parser; covers all demat accounts in one file. |
| Live/historical prices | Twelve Data, Alpha Vantage, or `yfinance` | Mixed | NSE has no stable free public API; scraping it directly is fragile. |
| Mutual fund NAV | AMFI daily NAV file | Free | Plain-text daily file, simple to ingest on a schedule. |
| Fundamentals | Screener.in (respect ToS) or paid (Tijori, Trendlyne) | Mixed | Check current terms before relying on it. |
| News/sentiment | NewsAPI, financial press RSS | Free tier | Volume caps are fine for a daily-refresh personal tool. |

---

## Architecture

```
Clients                    API                  Jobs                    Store
─────────────────────      ──────────────       ─────────────────       ──────────────────
Mobile / Windows / EXE  →  FastAPI backend   →  Scheduler (cron)    →   SQLite (local-first)
same UI, wrapped           auth, portfolio      nightly price, NAV,     or Postgres +
per target                 calc, analysis,      and news refresh        TimescaleDB later
                           forecast endpoints
```

Keep broker API keys and holdings encrypted at rest, and prefer **local-first
storage** over an always-on cloud backend — it removes an entire class of
hosting and liability concerns while the product is still being validated.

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

### Phase 1 — what's actually built

- Average-cost holding aggregation per symbol (not FIFO/LIFO tax lots —
  correct for performance tracking, not tax-lot-precise capital gains).
- XIRR (money-weighted return) and absolute return, per-holding and
  portfolio-wide; realized vs. unrealized P&L.
- Tolerant CSV import for broker tradebook exports, with per-row error
  reporting instead of silent drops.
- Broker holdings-statement (.xlsx) snapshot import for stocks and mutual
  funds, auto-detected by header row, shown with the broker's own reported
  returns/XIRR.

### Phase 3 — what's actually built

- Candlestick pattern recognition across the full taxonomy, named by the
  trend each pattern interrupts rather than by shape alone, with a trigger
  level and next-session confirmation on every match.
- Market structure: trendlines fitted to recent swing pivots, a regression
  channel, and support/resistance clustered into zones that report changes
  in polarity.
- Volume-price divergence via OBV, compared as accumulation rates rather
  than levels.
- Multi-timeframe: weekly and monthly bars rolled up from the same dailies,
  so a disagreement between timeframes is about the market and not about
  two data sources.
- A 46-ratio fundamental engine on Schedule III / SEBI LODR bases, with
  statement trends, DuPont, and flags — validated against ITC Limited's
  FY24 published ratios.
- Base rates extended from indicator setups to candlestick patterns, with a
  control group for the trend-context rule and a confirmation-anchored
  variant, so the detector's own design decisions can be audited rather than
  assumed. Occurrences are anchored on the confirming bar where confirmation
  is required, since anchoring earlier would be look-ahead bias.
- A cross-lens reading that states what the analysis cannot do, derived from
  the capability registry so the disclosure cannot outlive the gap.

### Next up (Phase 2)

Broker API sync as an alternative to manual import, plus a scheduled price
refresh so current values stop needing manual entry.
