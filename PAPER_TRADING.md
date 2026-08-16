# FinAI — Paper Trading & Skill Engine

**Proposal, technical design, and roadmap.**
Scope: NSE + BSE cash equity first, F&O later. Local-first, single user.

Companion to [ROADMAP.md](ROADMAP.md). **Status: largely built** — see the
build status in §11. The findings sections below are now backed by
measurements from this codebase rather than by argument.

---

## 1 · Verdict

Build it — but not as "a demo account." A demo account is a toy that teaches
you to be confident and broke. What's worth building is a **decision-training
and strategy-validation instrument** that happens to have a buy button.

The difference is one design decision, and it's the spine of this whole
document:

> **One simulation engine, three clocks.**
> The same matching engine runs live paper trading (wall clock), historical
> replay (simulated clock), and headless backtesting (fast-forward). Nothing
> about the fills, the costs, or the accounting differs between them.

Every retail simulator in India gets this wrong. They ship "paper trading" and
"backtesting" as separate products, so a setup you practise by hand can never
be measured statistically, and a strategy that backtests well was never
pressure-tested by a human under a clock. Splitting them is what makes paper
trading a dead end.

With one engine, the loop closes:

```
practise a setup by hand   →   every trade is tagged & journalled
        ↓                                    ↓
  chart-reading skill              a labelled dataset of your own decisions
        ↓                                    ↓
  codify it as a rule       →     backtest it over 10 years, same cost model
        ↓                                    ↓
  paper-run rule vs. yourself     →   promote to live only if both survive
```

That pipeline — discretionary skill becoming a validated algorithm — is
exactly the stated aim, and it is unreachable if the simulator is a toy.

**The honest counterweight, up front:** the industry rule of thumb is that
live results run **20–40% worse than paper**, and the gap is only partly
mechanical (slippage, partial fills, latency). The rest is psychological —
losing simulated money does not feel like losing real money, so the discipline
that holds in practice collapses under real stakes. Section 7 lists what this
design does about that. It cannot be eliminated, only narrowed and measured.

---

## 2 · What the research found

### 2.1 The landscape

| Platform | Model | What it does well | Where it breaks |
|---|---|---|---|
| **TradingView paper trading** | Broker-shaped simulator bolted onto the best charting engine in existence | Order types, chart-native order placement, works on real-time data | Fills are optimistic (touch = fill); no Indian cost model; no journal/scorecard |
| **Moneybhai** (Moneycontrol) | Gamified virtual trading, leaderboards | Free, beginner-friendly, Indian market | Delayed data, arcade physics, no analytics, no replay |
| **Neostox / StockGro / Frontpage** | Consumer virtual trading, some with contests | Live-ish NSE/BSE data, F&O, community | Gamified in exactly the way SEBI is now moving against (§8); shallow analytics |
| **Dhan / Upstox demo modes** | Broker-native demo | Real order-entry UX you'll later use for real | Practice only; no replay, no strategy validation |
| **Investopedia / Moomoo** | US-market simulators | Big virtual capital, education libraries | Wrong market, wrong costs, wrong timings |
| **Backtrader / VectorBT / NautilusTrader** | Backtesting frameworks | Serious fill/slippage modelling (Nautilus especially) | No human-in-the-loop practice; no chart UI; not India-aware |

### 2.2 Reverse-engineering: what a paper trading platform actually is

Strip the UI away and every one of them is four components:

1. **A market data tape** — bars or ticks, replayed or live.
2. **A matching engine** — takes orders, decides *if*, *when*, and *at what
   price* they fill against that tape.
3. **A cost & accounting model** — charges, margin, positions, P&L, settlement.
4. **A presentation layer** — chart, order ticket, blotter.

Consumer platforms invest ~80% of their effort in (4) and take shortcuts in
(2) and (3), because shortcuts there are invisible to a beginner and make the
product feel good. That is precisely backwards for our purpose.

### 2.3 The four lies that make simulators feel better than reality

These are the specific shortcuts to refuse:

| Lie | What they do | What actually happens | Our rule |
|---|---|---|---|
| **Touch = fill** | Limit order fills when price merely *touches* your level | You're at the back of a queue at that price; if the level only touched and reversed, you didn't get filled | Require price to trade **strictly through** the limit, not just touch it |
| **Free stop-losses** | Stop fills exactly at the trigger price | On a gap or a fast move, your stop fills far below the trigger — this is where real accounts bleed | Gap-through fills at the next print, not at the trigger |
| **Infinite liquidity** | Any size fills instantly | You cannot buy 50,000 shares of a small-cap in one minute without moving it | Cap fills at a % of the bar's real volume; partial-fill the rest across bars |
| **Costless trading** | Charges ignored or "brokerage only" | STT + exchange + stamp + GST + DP charges kill most intraday edges outright | Exact statutory cost model, on by default (§5) |

A fifth one is India-specific and nobody models it: **circuit limits**. When a
stock is locked at the upper circuit there are no sellers — your buy order
does not fill, no matter what your simulator says. Any strategy that "buys
the upper-circuit breakout" is a fantasy until this is modelled.

### 2.4 The gap in the market

Nothing in India combines: honest fill mechanics + exact statutory costs +
historical replay + a trade journal that scores your behaviour + pattern
detection that reports its own hit rate. Each piece exists somewhere. The
combination doesn't. That's the thing worth building — and since it's for
personal use, it can be built without the commercial pressure to make the
numbers flattering.

---

## 3 · The single best feature idea: base-rated signals

Every pattern or signal the app reports ships with **its own historical hit
rate on that instrument**, computed by the same engine, with costs included:

> **RELIANCE · Daily · Bullish engulfing at prior support**
> This setup has occurred **43 times since 2015** on this symbol.
> 5 days later: **58% closed higher**, median **+1.8%**, worst **−7.2%**.
> With a 2% stop and 4% target: **win rate 51%, expectancy +0.31R after costs**.
> Comparable setups across Nifty 500: 54% / +0.9% median (n=2,180).

This is a small amount of extra compute and it changes the product's whole
character. It converts pattern recognition from astrology into statistics, and
it teaches the single most valuable lesson in trading: **most patterns are
close to a coin flip, and the ones that aren't are only edge-positive in
specific regimes.** A learner who internalises that in month one is ahead of
someone who has traded discretionarily for five years.

Corollary rule for the whole intelligence layer: **no signal is ever displayed
without its base rate and sample size.** If we can't compute one (n < 20),
the signal is shown greyed with "insufficient history" — never as a
recommendation.

---

## 4 · The simulation core

### 4.1 Order model

Match what Indian brokers actually offer, so the muscle memory transfers:

| Dimension | Values |
|---|---|
| Product | `CNC` (delivery), `MIS` (intraday, auto square-off), `NRML` (F&O, later) |
| Type | `MARKET`, `LIMIT`, `SL` (stop-loss limit), `SL-M` (stop-loss market) |
| Validity | `DAY`, `IOC`, `GTT` (good-till-triggered, 1 year — CNC only) |
| Side | `BUY`, `SELL` |
| Extras | `AMO` (after-market), disclosed quantity, bracket/cover as composites |

Lifecycle: `PENDING → OPEN → (PARTIALLY_FILLED) → COMPLETE`, or
`REJECTED` / `CANCELLED` / `TRIGGER_PENDING` (for SL/GTT) / `EXPIRED`.

Rejections must be simulated too — insufficient funds, price outside the
circuit band, tick-size violation, symbol not in the F&O ban list, order
outside market hours. Learning that your order can be *rejected* at the worst
moment is part of the training.

### 4.2 The fill algorithm

Bar-based data has no order book, so fills are inferred from the bar. The
rules below are deliberately pessimistic; when in doubt, the simulator takes
the worse side.

```
for each bar B (open, high, low, close, volume, upper_band, lower_band):
    for order in open_orders(B.symbol):

        # 1. No same-bar fill. An order placed during bar B is only
        #    eligible from B+1 onward. This kills lookahead bias, which is
        #    the #1 source of fake backtest profits.
        if order.placed_at >= B.start: continue

        # 2. Dead bar — no trades happened, nothing can fill.
        if B.volume == 0: continue

        # 3. Circuit lock — no counterparty on the side you need.
        if B.high >= B.upper_band and order.side == BUY:  continue
        if B.low  <= B.lower_band and order.side == SELL: continue

        # 4. Trigger evaluation for SL / SL-M / GTT
        if order.is_stop and not order.triggered:
            if crosses(B, order.trigger_price):
                order.triggered = True
                # Gap-through: price opened past the trigger. This is the
                # painful, realistic case most simulators hide.
                if gapped_past(B.open, order.trigger_price, order.side):
                    reference = B.open
                else:
                    reference = order.trigger_price
            else:
                continue

        # 5. Price determination
        match order.type:
            MARKET, SL-M:
                price = reference_or(B.open) ± slippage(B, order)
            LIMIT, SL (post-trigger):
                # Strictly through, not merely touched — queue position.
                if order.side == BUY  and B.low  <  order.limit_price:
                    price = min(B.open, order.limit_price)
                elif order.side == SELL and B.high > order.limit_price:
                    price = max(B.open, order.limit_price)
                else:
                    continue        # touched but not filled

        # 6. Liquidity cap — you cannot be more than a slice of real volume.
        fillable = floor(B.volume * participation_rate(symbol))
        qty      = min(order.remaining_qty, fillable)
        if qty == 0: continue

        # 7. Book it. Remainder stays open for the next bar.
        record_fill(order, qty, round_to_tick(price), B.timestamp)
```

**Slippage model** — configurable, default tiered by liquidity:

```
slippage = max(tick_size, k × ATR14(B) × sqrt(order_qty / avg_bar_volume))
k = 0.05 (Nifty 50) | 0.10 (Nifty 500) | 0.25 (rest) | 0.50 (illiquid)
```

Backed by a floor of one tick, because you never do better than one tick worse
than you hoped. The `sqrt` term is a market-impact approximation — cost grows
with size, sub-linearly.

**Participation rate** default: 10% of a 1-minute bar's volume for liquid
names, 2% for illiquid. Aggressive enough to be usable, tight enough that
"₹50 lakh into a smallcap at 9:16 AM" behaves the way it really would.

### 4.3 Cost model — exact, versioned, non-optional

Verified against [zerodha.com/charges](https://zerodha.com/charges/) (Aug 2026).
These rates **change** — they changed in Oct 2024 and again in April 2025 when
GST was extended to SEBI turnover fees. So they live in a **versioned config
with effective-from dates**, and a 2023 backtest uses 2023 rates. This is a
correctness requirement, not a nicety.

| Charge | Equity delivery (CNC) | Equity intraday (MIS) |
|---|---|---|
| Brokerage | ₹0 | 0.03% or ₹20/order, whichever lower |
| STT | 0.1% on buy **and** sell | 0.025% on **sell only** |
| Exchange txn charge | NSE 0.00307%, BSE 0.00375% | same |
| SEBI turnover fee | ₹10 per crore (0.0001%) | same |
| Stamp duty | 0.015% on **buy** side | 0.003% on **buy** side |
| GST | 18% on (brokerage + txn + SEBI fee) | same |
| DP charge | **₹15.34 per scrip per day on sell** | — (no delivery) |
| IPFT | ₹0.01 per crore + GST | same |

Two consequences worth internalising, and the simulator should surface both
loudly:

- **The DP charge is flat.** Selling ₹3,000 of one stock costs ₹15.34 — a
  0.5% haircut before anything else. Small delivery trades are structurally
  unprofitable, and almost no beginner knows this.
- **Intraday STT is sell-side only but the round trip still costs ~0.06–0.10%
  all-in.** A scalping strategy targeting 0.15% moves is handing most of its
  gross edge to the government and the exchange. The simulator will show this
  in the P&L breakdown on every single trade — gross P&L, charges, net P&L,
  and charges as a % of gross.

Rates are data, not code, and each schedule carries an `effective_from` so a
backtest over 2023 uses 2023 rates. JSON rather than YAML, to avoid a PyYAML
dependency for a file this simple:

```json
// backend/app/sim/config/charges.json — CNC abridged; MIS follows the same shape
{
  "schedules": [
    {
      "effective_from": "2025-04-01",
      "segment": "equity",
      "source": "zerodha.com/charges, verified 2026-08-16",
      "products": {
        "CNC": {
          "description": "Equity delivery",
          "brokerage": {"type": "zero", "round": "paisa"},
          "stt": {"buy": 0.001, "sell": 0.001, "round": "rupee"},
          "exchange_txn": {"NSE": 3.07e-05, "BSE": 3.75e-05, "round": "paisa"},
          "sebi_turnover": {"rate": 1e-06, "round": "paisa"},
          "ipft": {"NSE": 1e-09, "BSE": 1e-09, "round": "paisa"},
          "stamp_duty": {"buy": 0.00015, "round": "rupee"},
          "gst": {"rate": 0.18,
                  "on": ["brokerage", "exchange_txn", "sebi_turnover", "ipft"],
                  "round": "paisa"},
          "dp_charge": {"amount": 15.34, "on": "sell", "basis": "per_scrip_per_day"}
        }
      }
    }
  ]
}
```

`round` carries real weight: STT and stamp duty round to the rupee on a
contract note while the rest go to the paisa, and reproducing that is the
difference between matching a broker's number and merely approximating it.

A trade dated before the earliest schedule still computes, but comes back
`approximated=true` so the UI can flag it. Older periods need their rates
verified against a contract note from that period — not guessed.

### 4.4 Accounting, margin, settlement

- **Cash ledger** with an opening balance the user sets to their *real*
  investable capital — not ₹10 lakh of fantasy money (§7).
- **CNC**: full cash blocked on buy. Sell proceeds usable for new buys the
  same day; withdrawable T+1. Holdings settle T+1 and only then are they
  freely sellable without the (simulated) short-delivery risk.
- **MIS**: leverage per a configurable table (SEBI peak-margin rules put this
  around 5× on liquid names). **Auto square-off at 15:20** with the same
  market-order fill path as everything else — so you feel the cost of not
  managing your own exit.
- **Corporate actions**: splits, bonuses and dividends applied on the ex-date
  to both the historical bars *and* any open position. Without this, every
  backtest that spans a split is garbage — a 1:5 split reads as an 80% crash.
- **F&O ban list**, series/segment eligibility, and lot sizes when derivatives
  land (§10, phase S7).

### 4.5 The three clocks

| Mode | Clock | Data | Use |
|---|---|---|---|
| **Live paper** | Wall clock, market hours aware | Live/delayed quotes from the user's own broker key, EOD fallback | Daily practice against today's market |
| **Replay** | Simulated, seekable, 1×–1000× | Historical bars, right edge hidden | 200 decisions an hour instead of 200 days |
| **Backtest** | Fast-forward, headless | Historical bars | Statistical validation of a codified rule |

Same engine object, injected with a different `Clock` and `DataFeed`. That's
the entire architectural trick, and it must be true from the first commit —
retrofitting it later is a rewrite.

---

## 5 · The chart-intelligence layer

Three tiers, each built on the one below. The layering matters: named patterns
that aren't grounded in geometry are unfalsifiable, and geometry without
regime context generates constant noise.

### Tier 1 — Deterministic geometry (the foundation)

- **Swing pivots** via ZigZag with an **ATR-scaled threshold** (not a fixed %,
  which mis-scales across a ₹40 stock and a ₹4,000 stock).
- **Support/resistance** from density-clustering of pivot prices, weighted by
  touch count, recency, and volume traded at the level.
- **Trendlines & channels** by regression through pivot sequences, scored on
  touches and R².
- **Gaps**, breakouts, retests, volume nodes, and the **delivery percentage**
  from the NSE bhavcopy — a genuinely useful, free, under-used India-specific
  signal that distinguishes a real accumulation from intraday churn.

### Tier 2 — Named patterns, as rules over Tier 1

Head & shoulders, double top/bottom, triangles (ascending/descending/
symmetrical), flags, pennants, wedges, cup & handle, rounding
bottoms — each expressed as an **explicit rule set over the pivot sequence**
with a confidence score, never a black-box classifier. When the app says
"ascending triangle," you can click through to *which five pivots* formed it
and *which rule* fired.

Candlestick patterns: TA-Lib covers 61 of them and is the pragmatic starting
point, with the caveat that its set was written ~15 years ago and it fires
constantly. So they are **gated, never raw**:

> A candlestick pattern is only surfaced if it is (a) in a defined trend
> context, (b) at a Tier-1 level, (c) volume-confirmed, and (d) carries a
> base rate over n ≥ 20 occurrences.

That gate typically removes 90%+ of raw signals. That removal *is* the
feature — a hammer in the middle of a range means nothing, and an app that
says so is teaching something.

### Tier 3 — Regime & context

- **Trend vs. range** classification: ADX, linear-regression R², Hurst
  exponent. Almost every pattern's edge is regime-conditional, and reporting
  the base rate *split by regime* is where the real learning happens.
- **Volatility regime**: ATR as a percentile of its own 2-year history.
- **Relative strength** vs. Nifty 50 and the stock's sector index.
- **Market breadth** (advance/decline, % above 50-DMA) from bhavcopy.
- **Event proximity**: earnings dates, ex-dividend, F&O expiry week, index
  rebalancing. "This breakout is two days before results" is decision-relevant
  and cheap to compute.

### Output contract

Every signal is a structured object, not a sentence:

```json
{
  "symbol": "RELIANCE", "interval": "1d", "as_of": "2026-08-14",
  "signal": "ascending_triangle_breakout",
  "direction": "bullish", "confidence": 0.72,
  "evidence": {
    "pivots": [["2026-06-02", 2840], ["2026-06-19", 2712], ...],
    "resistance": 2851.4, "touches": 4,
    "volume_confirmation": {"breakout_vol_x_avg": 2.3, "delivery_pct": 61.2},
    "regime": {"adx": 27.4, "class": "trending", "atr_pct_rank": 0.38}
  },
  "base_rate": {
    "n": 31, "win_rate_5d": 0.58, "median_return_5d": 0.018,
    "expectancy_r": 0.31, "worst_case": -0.072, "costs_included": true
  },
  "invalidation": {"level": 2712.0, "reason": "close below triangle base"}
}
```

`evidence` and `invalidation` are mandatory fields. A signal that can't say
what would prove it wrong doesn't get rendered.

---

## 6 · The skill loop — what makes this training, not a game

This is the part that most distinguishes the proposal from every platform in
§2.1, and it's mostly cheap to build.

### 6.1 Enforced pre-trade thesis

You cannot submit an order without filling in: **setup tag** (from your own
growing taxonomy), **why now**, **entry / target / stop**, **position size as
% of capital**, **planned horizon**, and a **confidence rating (1–5)**. Fifteen
seconds of friction, and it's the whole ballgame — it converts every trade
from an impulse into a falsifiable hypothesis, and it creates the labelled
dataset that §9 depends on.

### 6.2 Automatic post-trade forensics

The engine already knows what happened, so it classifies the outcome without
asking: *target hit · stopped out · gap-stopped · cut early (exited before
either level) · held past thesis horizon · size exceeded plan · added to a
loser · re-entered within N minutes of a loss.*

### 6.3 Trader scorecard

Not "portfolio value." The metrics that actually predict survival:

| Metric | Why it matters |
|---|---|
| **Expectancy (R)** | The only number that matters long-run: avg win×win% − avg loss×loss% |
| **Profit factor**, win rate, avg R won / lost | Decomposes expectancy — a 40% win rate with 3R winners beats 70% with 0.3R |
| **Max drawdown**, longest losing streak | What you must survive emotionally |
| **Plan-adherence rate** | % of trades exited where you said you would. The single best predictor of whether paper results transfer |
| **Costs as % of gross P&L** | The silent account-killer |
| **Behavioural flags** | Revenge trading, overtrading, size creep after wins, cutting winners early / letting losers run |
| **Performance by** setup tag, time of day, day of week, regime, holding period | Tells you *which* of your setups actually works — usually one or two of the eight you think do |

### 6.4 Deliberate-practice drills

Skill comes from reps with fast feedback, which live markets structurally
cannot provide. Replay mode makes them possible:

- **Hidden right edge** — chart pauses at a random past date, you call
  direction/entry/stop, it reveals and scores you. Hundreds of reps per hour.
- **Blind bar-by-bar** — trade a whole month of an unnamed, undated stock so
  you can't pattern-match from memory of what that stock actually did.
- **Crisis drills** — replay March 2020, the Feb 2021 budget rally, the 2024
  election-result day. Practise the days that actually break people.
- **Stop-discipline drill** — setups engineered to gap through your stop, so
  gap risk is learned in simulation rather than paid for in cash.
- **Cost-awareness drill** — same strategy, charges toggled off then on. Watch
  a profitable scalping system turn negative. Once seen, never forgotten.

### 6.5 Curriculum & mastery gates

Progression tied to *demonstrated* competence, not screen time: you don't
unlock the intraday module until your delivery-mode scorecard shows positive
expectancy over 30+ trades with >80% plan adherence. Self-imposed, but the app
holds the line. F&O stays locked longest — it's where undertrained capital
goes to die.

---

## 7 · Narrowing the paper-to-live gap

The 20–40% degradation is real. Design responses, all of them defaults:

| Gap | Response |
|---|---|
| Perfect fills | Pessimistic fill rules (§4.2) — on by default, and *tunable only upward in pessimism* |
| No costs | Exact statutory charges, always on, itemised per trade |
| Zero latency | Simulated 200–800ms order latency; no same-bar fills, ever |
| Fantasy capital | Starting capital defaults to your **real** investable amount. Position sizes you practise are sizes you can actually take |
| Infinite retries | Resets are permitted but **permanently logged**; lifetime stats span all resets, so you can't grind to a lucky run and call it skill |
| No emotion | Confidence/stress rating at entry and exit; the scorecard reports whether adherence degrades after losses. You can't feel the fear, but you *can* measure the behaviour it produces |
| Hindsight bias in replay | Right edge is hard-hidden; you may not scroll forward; decisions are timestamped and immutable once submitted |

And one honest framing kept visible in the UI: **paper trading proves a
strategy is not obviously broken. It cannot prove you'll execute it.** The
only bridge is a small real position, sized so a mistake is tuition rather
than a catastrophe.

---

## 8 · Compliance — read this before writing any code

This is a hard constraint, not boilerplate, and it changed recently.

**SEBI advisory, 4 November 2024:** entities offering *virtual trading /
paper trading / fantasy games to the public* based on the price data of listed
companies are stated to be in violation of the Securities Contracts
(Regulation) Act, 1956 and the SEBI Act, 1992. Separately, since **23 June
2024**, market infrastructure institutions (exchanges, depositories, clearing
corporations) are **barred from sharing real-time price data with such
platforms**. The August 2025 online real-money gaming ban tightened the
adjacent ground further.

What that means concretely for FinAI:

- **Personal use is a different thing from a public offering.** Building and
  running this for your own account, on your own machine, with no third-party
  users, no contests, no leaderboards and no money changing hands, is not what
  that advisory targets. Same logic as the RIA point already in
  [ROADMAP.md](ROADMAP.md#compliance).
- **But the roadmap plans mobile/Windows/EXE distribution.** The moment this
  ships to other people with virtual trading over live NSE prices, it lands
  squarely in the crosshairs. Treat "distribute the simulator" as a decision
  requiring actual legal advice — not a packaging task.
- **Design so distribution stays possible.** Concretely: no leaderboards, no
  contests, no prizes, no monetisation of the simulator; **EOD and delayed
  data by default**; live data only via the **user's own broker API key**
  (licensed to them, never redistributed by us); no rebroadcast or caching of
  real-time exchange data to any other user.
- Keep the existing "personal, informational use only — not investment advice"
  label, and add "simulated trading — not a brokerage service."

The design in this document already satisfies all of that, and the
data-architecture choice in §9 (EOD-first, bring-your-own-key for live) is
driven as much by this as by cost.

---

## 9 · Data & storage architecture

### 9.1 The forcing function

Paper trading needs minute bars. One symbol-year of 1-minute data is ~92,000
rows; 200 symbols × 5 years is roughly **90 million rows**. The current
JSON-file store (`backend/data/*.json`) cannot carry that — it's fine for a
few hundred transactions and nothing more. This feature is what forces the
storage migration the roadmap has so far deferred.

**Recommendation — split by workload, stay local-first:**

| Data | Store | Why |
|---|---|---|
| Orders, fills, positions, journal, scorecard, sessions | **SQLite** | Transactional, relational, queryable, one file, zero setup |
| OHLCV candles | **Parquet**, partitioned `symbol/year/interval` | Columnar, ~10× smaller than SQLite for this shape, reads in ms via DuckDB/pandas |
| Symbol master, corporate actions, charges config, circuit bands | SQLite + YAML | Small, versioned, human-inspectable |

No server, no Postgres, no cloud. Everything stays on the machine, which
remains the project's core promise.

### 9.2 Sources (India-first, free-first)

| Need | Source | Notes |
|---|---|---|
| Historical intraday (1m–1M), NSE equities/indices/F&O | **`openchart`** (PyPI) | Hits NSE's own charting backend; **no API key**; 1m to monthly. Unofficial and unaffiliated with NSE — treat as best-effort, cache aggressively, expect breakage |
| EOD OHLCV + **delivery %** + circuit bands | **NSE bhavcopy** archives | Free, official, daily zip. The delivery-percentage column is a real edge signal most tools ignore |
| Long-history EOD, split/dividend-adjusted | **`yfinance`** (`.NS` / `.BO`) | Good depth, adjustments included; occasionally messy for Indian small-caps |
| Live quotes (optional) | **User's own** Kite / Upstox / Dhan / SmartAPI key | Bring-your-own-key — the compliant path (§8). Upstox and Angel One have free developer tiers |
| Corporate actions | NSE corporate-actions feed | Mandatory — see §4.4 |
| MF NAV | AMFI daily file | Already relevant to the existing MF snapshot import |

Design rule: **every source sits behind one `DataFeed` interface**, so an
`openchart` outage swaps to `yfinance` or cached Parquet without touching the
engine. Given that the free NSE endpoints are unofficial and *will* break,
this is essential rather than tidy.

### 9.3 Charting

**TradingView `lightweight-charts`** (Apache-2.0, ~45 KB). It's the
purpose-built candlestick renderer, handles large series smoothly, works on
touch, and — importantly for this repo — can be vendored as a single JS file
with **no build step**, preserving the current static frontend. Alternatives
(Chart.js, Plotly, ECharts) are general-purpose charting libraries that make
candles, replay scrubbing, and drawing tools materially harder.

---

## 10 · Implementation plan

### 10.1 Module layout

Slots into the existing FastAPI structure without disturbing Phase 1:

```
backend/app/
  sim/
    __init__.py
    clock.py           # WallClock | ReplayClock | FastForwardClock
    feed.py            # DataFeed interface; OpenChartFeed, YFinanceFeed, ParquetFeed
    engine.py          # MatchingEngine — the fill algorithm (§4.2)
    orders.py          # Order/Fill models, state machine, validation & rejections
    portfolio.py       # cash ledger, positions, margin, settlement, square-off
    charges.py         # cost model; loads versioned charges.json
    corporate.py       # split/bonus/dividend adjustment
    session.py         # a paper-trading session: account + clock + feed + engine
    config/charges.json
  analysis/
    pivots.py          # ATR-scaled ZigZag → swing points
    levels.py          # support/resistance clustering, trendlines, channels
    patterns.py        # Tier-2 named patterns as rules over pivots
    candles.py         # TA-Lib wrappers + context gating
    regime.py          # ADX / R² / Hurst / ATR percentile / relative strength
    baserate.py        # historical hit-rate engine — reuses sim.engine for costs
  journal/
    thesis.py          # pre-trade thesis capture & validation
    forensics.py       # automatic post-trade classification
    scorecard.py       # expectancy, adherence, behavioural flags
  strategy/
    base.py            # Strategy interface: on_bar(ctx) -> [Order]
    backtest.py        # headless runner over MatchingEngine
    walkforward.py     # rolling in-sample/out-of-sample validation
  routers/
    sim.py  analysis.py  journal.py  strategy.py
  store/
    db.py              # SQLite schema & migrations
    candles.py         # Parquet read/write, partitioning, caching
```

### 10.2 Core schema (SQLite)

```sql
CREATE TABLE sim_account (
  id TEXT PRIMARY KEY, name TEXT NOT NULL,
  opening_balance REAL NOT NULL, cash REAL NOT NULL,
  mode TEXT NOT NULL,                 -- live | replay | backtest
  created_at TEXT NOT NULL, reset_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE sim_order (
  id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES sim_account(id),
  symbol TEXT NOT NULL, exchange TEXT NOT NULL,
  side TEXT NOT NULL, product TEXT NOT NULL, type TEXT NOT NULL,
  quantity REAL NOT NULL, filled_qty REAL NOT NULL DEFAULT 0,
  limit_price REAL, trigger_price REAL, validity TEXT NOT NULL,
  status TEXT NOT NULL, reject_reason TEXT,
  placed_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  thesis_id TEXT REFERENCES trade_thesis(id)   -- enforced non-null in UI
);

CREATE TABLE sim_fill (
  id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES sim_order(id),
  quantity REAL NOT NULL, price REAL NOT NULL, filled_at TEXT NOT NULL,
  slippage REAL NOT NULL, charges_json TEXT NOT NULL  -- itemised breakdown
);

CREATE TABLE trade_thesis (
  id TEXT PRIMARY KEY, account_id TEXT NOT NULL,
  setup_tag TEXT NOT NULL, rationale TEXT NOT NULL,
  planned_entry REAL, planned_target REAL, planned_stop REAL,
  planned_size_pct REAL, horizon_days INTEGER,
  confidence INTEGER, stress INTEGER, created_at TEXT NOT NULL
);
-- + sim_position, sim_trade (round trips), journal_review, signal_cache
```

### 10.3 API surface

```
POST   /api/sim/sessions              create (mode, capital, date range, symbols)
GET    /api/sim/account               cash, margin, day P&L, exposure
POST   /api/sim/orders                place (thesis_id required)
PATCH  /api/sim/orders/{id}           modify
DELETE /api/sim/orders/{id}           cancel
GET    /api/sim/orders|positions|trades
POST   /api/sim/clock                 replay: play | pause | speed | seek | step
GET    /api/sim/candles               symbol, interval, from, to  (right-edge clamped)

GET    /api/analysis/levels           pivots, S/R, trendlines
GET    /api/analysis/patterns         Tier-2 + gated candlesticks, with base rates
GET    /api/analysis/regime           trend/vol classification, relative strength
GET    /api/analysis/baserate         arbitrary setup → historical hit rate

POST   /api/journal/thesis            pre-trade thesis
GET    /api/journal/scorecard         expectancy, adherence, behavioural flags
GET    /api/journal/breakdown         performance by tag / time / regime

POST   /api/strategy/backtest         run a codified rule over the same engine
POST   /api/strategy/walkforward      rolling OOS validation
```

**Critical detail:** `/api/sim/candles` must clamp to the session clock
server-side. If the API can return a bar past the replay cursor, hindsight
leaks in through the browser devtools and every drill result is worthless.

### 10.4 Testing strategy

The engine is the one part of this that must be provably correct, because
every downstream number inherits its errors.

- **Golden scenario tests** — hand-computed cases verified to the paisa:
  buy 100 RELIANCE @ ₹2,850 CNC, sell @ ₹2,900 → exact gross, exact itemised
  charges (STT both sides, txn, SEBI, stamp, GST, DP ₹15.34), exact net.
- **Fill-rule tests** — one per rule: touch-doesn't-fill, gap-through-stop,
  circuit-lock-blocks, volume-cap partial fill, no same-bar fill, dead bar.
- **Lookahead audit** — a strategy that (illegally) reads the current bar's
  close must produce *identical* results to one that doesn't, or the engine is
  leaking the future. Run this in CI on every commit.
- **Cost-model regression** — charges.json versions locked with dated fixtures.
- **Determinism** — same seed, same data, same inputs → byte-identical output.
  Non-deterministic backtests can't be debugged.
- **Corporate-action tests** — a split spanning a held position.

Extends the existing `backend/tests/` + pytest setup; no new tooling.

---

## 11 · Roadmap

A new track alongside the existing phases. It depends on Phase 2 (market
data), so S0 either follows Phase 2 or absorbs its data-layer work — probably
the latter, since a candle store serves both.

**Build status as of 2026-08-16.** Two pieces of this track already exist, so
the estimates below are what *remains*:

- ✅ **Cost model** (`app/sim/charges.py`) — itemised statutory charges,
  versioned rate cards, breakeven solver, 24 golden tests. Exposed at
  `/api/charges/estimate` and `/api/charges/schedule`.
- ✅ **Paper trading** (`app/sim/paper.py`) — orders, pessimistic fills,
  positions and cash derived from an immutable fill log. UI at the Paper
  Trading tab.
- ✅ **Journal & scorecard** (`app/scorecard.py`) — S4. FIFO trade matching,
  expectancy in R, plan adherence, behavioural flags.
- ✅ **Corporate-action guard** (`app/corporate.py`) — discontinuities beyond
  NSE's widest price band are flagged and excluded from base-rate windows.
- ✅ **Replay** (`app/sim/replay.py`) — S3. Server-side hidden right edge,
  step/seek, fills on the next bar. Replay tab.
- ✅ **Intraday candles** (`app/intraday.py`) — S0. `openchart` was spiked and
  **does not work** (zero rows at every interval; the NSE endpoint it wraps has
  changed), so the feed is yfinance with its real ceilings encoded: 1m/7d,
  5m–30m/60d, 1h/730d. Over-long requests are clamped and the clamp reported.
- ✅ **Patterns & regime** (`app/patterns.py`) — S5. ATR-scaled ZigZag pivots,
  double tops/bottoms, head and shoulders, triangles, trend/volatility regime.
  Each pattern carries its pivots and an invalidation level.
- ✅ **Candlesticks** (`app/candlesticks.py`) — all 34 formations from the
  standard cheat sheet as explicit rules, each registered with the base-rate
  engine and each measured. Marked on the chart.
- ✅ **Fundamentals** (`app/fundamentals.py`) — valuation, ROE/ROCE computed
  from the statements, growth. Every derived ratio states its formula.
- ✅ **Capital-gains tax** (`app/tax.py`) — STCG/LTCG, the twelve-month
  cliff, correct loss set-off asymmetry. Built, not yet on a screen.
- ✅ **Base-rate engine** (`app/baserate.py`) — §3, built. Twelve setups
  mirroring the signals `analysis.py` emits, edge-triggered occurrence
  detection, forward outcomes net of charges, a shared baseline, and a
  two-sided binomial significance test. `/api/baserates/{symbol}`.
- ✅ **Daily bar cache** (`app/market_data.py`) — SQLite `price_bars` with a
  pluggable provider, staleness handling; plus `app/indicators.py`,
  `app/analysis.py`, `app/symbols.py` from the Phase 3 TA work. That covers a
  good slice of S0 and the bottom of S5.

| # | Phase | Deliverable | Est. | Key risk |
|---|---|---|---|---|
| **S0** | Data foundation | *Daily bars + SQLite cache done.* Remaining: minute bars via `openchart`, Parquet for the volume, bhavcopy ingest (delivery %, circuit bands), corporate-action adjustment, `DataFeed` fallback chain | 1–2 wk | Unofficial NSE endpoints break without notice — hence fallbacks + aggressive caching from day one |
| **S1** | Matching engine | Orders, fills, costs, positions, margin, settlement. **Headless, no UI.** Full golden-test suite green | 2–3 wk | Getting fill semantics wrong here silently corrupts everything downstream. Do not rush; test to the paisa |
| **S2** | Paper trading UI | `lightweight-charts` candles, order ticket, blotters, positions, day P&L with itemised charges | 2–3 wk | Chart perf with minute data over long ranges — windowed loading from the start |
| **S3** | Replay / time machine | ReplayClock, seek/speed/step, hard-hidden right edge, server-side clamping | 1–2 wk | Any hindsight leak invalidates the whole training premise |
| **S4** | Journal & scorecard | Enforced thesis, auto-forensics, expectancy/adherence/behavioural metrics, breakdowns by tag & regime | 2 wk | Friction fatigue — thesis entry must be ≤15 seconds or it gets abandoned |
| **S5** | Chart intelligence | *Indicators, support/resistance, per-signal reasoning and the base-rate engine (§3) done.* Remaining: ATR-scaled pivots, Tier-2 named patterns, Tier-3 regime, gated candlesticks | 1–2 wk | Signal spam. The gate is the feature; ship it conservative and loosen later |
| **S6** | Strategy bridge | Strategy interface, headless backtest on the same engine, walk-forward validation, paper-run a rule beside yourself | 3–4 wk | Overfitting. Walk-forward + OOS is mandatory, not optional |
| **S7** | Drills & curriculum | Hidden-right-edge, blind bar-by-bar, crisis replays, mastery gates | 2 wk | — |
| **S8** | F&O simulation | Options chain, greeks, SPAN+exposure margin, expiry/assignment, lot sizes, ban list | 4–6 wk | Margin modelling is genuinely hard. Defer until cash equity is solid |

**Total to a complete, useful product (S0–S7): ~16–20 weeks part-time.**
S0–S4 alone (~8–10 weeks) is already better than anything available in India,
and is the point at which real daily practice can start.

### Ordering advice

Resist building S2 first. The UI is the fun part and the temptation is real,
but an engine built to satisfy a UI acquires exactly the shortcuts in §2.3.
Build S1 headless, prove it with golden tests, *then* draw pictures on it.

---

## 11a · What the measurements actually found

Recorded here because it contradicts §3's optimism, and the evidence should
outrank the plan.

**Three families, none with an edge.** 12 indicator setups, chart patterns,
and 34 candlestick formations, across 7–8 major symbols at 1/5/20/60/120-day
horizons. Raw p-values flag roughly what chance predicts; after
Benjamini-Hochberg correction, **zero survive**. Several apparent winners
pointed opposite to the direction their own setup implies.

**Conditioning does not rescue them — it exhausts the sample.** Testing the
textbook claim properly (reversal pattern, in the opposing trend, on ≥1.5×
volume, at the range extreme) on ten years of RELIANCE:

| Condition | Testable combos | Median n | Survive FDR |
|---|---|---|---|
| Pattern alone | 236 | 77 | 1 (wrong direction) |
| + right trend | 70 | 32 | 0 |
| + volume | **0** | — | 0 |
| + range extreme | 0 | — | 0 |

"Bullish engulfing in a downtrend on high volume near the lows" happens
**four times in a decade**; a hammer in that full context, zero. The strict
version of the textbook setup is not merely unproven, it is
**unfalsifiable** — too rare to ever accumulate evidence either way.

**What does show up is holding period.** Unconditional win rate net of all
charges rises from ~43% at one day to 65–70% at 120 days. That is why §6's
skill loop (journal, expectancy in R, plan adherence) is the part worth
building on, and why forecasting stays deprioritised.

---

## 12 · Non-goals (deliberately out of scope)

- **Real-money order routing.** This never touches a live broker's trade API.
  Read-only holdings sync is Phase 2; order placement is not on the roadmap.
- **Multi-user, leaderboards, contests, social.** See §8 — and they'd corrupt
  the training loop anyway by rewarding variance over process.
- **Tick-level order book simulation.** Full L2/L3 depth would be more
  realistic, but the data isn't freely available for NSE and bar-based fills
  with honest rules capture ~90% of the lesson at ~10% of the complexity.
- **Price prediction.** Unchanged from ROADMAP §2 — this is decision support
  and skill measurement, not a crystal ball. Base rates, not forecasts.
- **HFT / sub-second strategies.** The data granularity and fill model don't
  support it, and the edge there isn't accessible to a retail participant.

---

## 13 · Immediate next steps

~~1. Write the cost model first~~ — **done** (`app/sim/charges.py`).

The order below is revised now that daily bars, indicators and signals exist.
The base-rate engine has jumped the queue: it needs only bars + signals +
costs, all three of which are now in the repo, and it is the single feature
that most advances the teaching mission.

~~1. Base-rate engine~~ — **done** (`app/baserate.py`).

Its first real finding is worth recording: over ten years of RELIANCE, **not
one of the twelve setups clears the significance bar**, and across TCS,
HDFCBANK, INFY and the Nifty only one does — about what pure chance predicts
from that many tests. Before building more signal detectors, that result
should temper how much any of them are trusted. It also raises the priority
of §6 (the skill loop): if the edge isn't in the indicators, it's in
position sizing, risk control and execution discipline, which is exactly
what the journal and scorecard measure.

**Corporate actions are smaller than feared.** Measured, not assumed: scanning
ten years for >35% single-day gaps across IRCTC (1:5 split), NESTLEIND (1:10),
INFY and ITC (bonus issues) finds **zero** — Yahoo serves split- and
bonus-adjusted prices at source. Only TMPV shows one, a −40% step on
2025-10-14, which is the Tata Motors **demerger**: value genuinely left the
entity, so no back-adjustment is even correct. So the job is not "rebuild
history"; it is "detect a discontinuity and stop counting it as a market
move" — which matters because a setup firing in the 20 sessions before that
date currently books a fake −40% into its base rate.

1. **Charge-aware portfolio views** — feed `charges.py` into the existing
   dashboard so cost basis, realised P&L and breakeven are true rather than
   gross. Small, and it makes the numbers you already look at honest.
3. **Minute bars + bhavcopy** — the rest of S0. Blocks the engine; nothing
   else depends on it.
4. **Then S1.** Headless matching engine, golden tests, no UI.

Note that (1) and (2) both deliver user-visible value *without* the matching
engine existing yet — which is the balanced path: the teaching platform keeps
improving while the simulator is built underneath it.

---

## Sources

- [SEBI — Advisory on unauthorized virtual trading / gaming platforms (4 Nov 2024)](https://www.sebi.gov.in/media-and-notifications/press-releases/nov-2024/advisory-on-unauthorized-virtual-trading-gaming-platforms_88200.html)
- [Khaitan & Co — SEBI cracks down on unauthorised gaming and trading platforms](https://www.khaitanco.com/thought-leadership/SEBI-Cracks-Down-on-Unauthorised-Gaming-and-Trading-Platforms)
- [Inc42 — SEBI bans exchanges from sharing data with fantasy stock market apps](https://inc42.com/buzz/sebi-bans-exchanges-from-sharing-data-with-fantasy-stock-market-apps/)
- [Zerodha — brokerage, charges & taxes](https://zerodha.com/charges/)
- [NSE — SEBI turnover fees, STT and other levies](https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies)
- [NSE — Pre-open session](https://www.nseindia.com/static/products-services/equity-market-pre-open)
- [Sahi — Closing Auction Session (CAS) explained, 2026](https://www.sahi.com/blogs/closing-auction-session-cas-explained-nse-bse-closing-price-rules-2026)
- [Oquilia — NSE individual stock circuit filter bands](https://www.oquilia.com/news/nse-individual-stock-circuit-filter-bands)
- [Zerodha — What is a GTT order](https://support.zerodha.com/category/trading-and-markets/charts-and-orders/gtt/articles/what-is-the-good-till-triggered-gtt-feature)
- [openchart — Python library for NSE/NFO historical data](https://github.com/marketcalls/openchart)
- [Upstox — Intraday candle data API v3](https://upstox.com/developer/api-documentation/v3/get-intra-day-candle-data/)
- [NautilusTrader — enhanced order-fill simulation](https://github.com/nautechsystems/nautilus_trader/issues/2194)
- [Backtrader — broker slippage model](https://www.backtrader.com/docu/slippage/slippage/)
- [QuantConnect — slippage reality modelling](https://www.quantconnect.com/docs/v2/writing-algorithms/reality-modeling/slippage/key-concepts)
- [LuxAlgo — backtesting limitations: slippage and liquidity](https://www.luxalgo.com/blog/backtesting-limitations-slippage-and-liquidity-explained/)
- [Bookmap — is paper trading worthwhile?](https://bookmap.com/blog/is-paper-trading-worthwhile)
- [Tradie — paper trading: simulators, journaling, setup](https://www.tradiecapital.com/blog/paper-trading)
- [MQL5 — Python candlestick recognition engine using TA-Lib](https://www.mql5.com/en/articles/18824)
- [AlgoTest — best paper trading websites in India (2026)](https://algotest.in/blog/paper-trading-websites-india/)
- [Invezz — best paper trading apps in India for 2026](https://invezz.com/trading/best-paper-trading-apps-in-india/)
</content>
