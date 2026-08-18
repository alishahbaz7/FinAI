# Indian market mechanics

Facts that change how a number should be read. Kept here because most of them
only matter once — but when they matter, getting them wrong invalidates the
analysis.

## Exchanges and indices

BSE is the older exchange (est. Bombay, late 19th century, from brokers
meeting under a banyan tree); NSE is the larger by volume, which is why NSE
is the default for equity trading and why FinAI's tickers use the `.NS`
suffix (`.BO` for BSE).

As at 31 Jan 2024: BSE ~5,309 listed companies, NSE ~2,266; market
capitalisation roughly ₹447 and ₹456 lakh crore respectively as at July 2024.

Indices — NSE: Nifty 50, Bank Nifty, Nifty Midcap, Fin Nifty. BSE: Sensex,
BSE Midcap, BSE 100. Commodities trade on MCX. Overseas reference points:
DJIA, Nasdaq, S&P 500 (US); FTSE, CAC, DAX (Europe); GIFT Nifty, Nikkei 225,
Hang Seng, KOSPI, Straits Times, Shanghai Composite (Asia).

## Participants

**FII** (foreign institutional), **DII** (domestic institutional), and
**retail**. Plus market makers, brokers, depositories (CDSL/NSDL) and their
participants, merchant bankers, issuers, and SEBI as regulator. Flow data by
participant category is published daily and is a sentiment input, not a
signal.

## Sessions

| Session | Timing | What happens |
|---|---|---|
| Pre-open | 09:00–09:15 | 09:00–09:08 order entry and modification; 09:08–09:15 matching, which determines the opening price |
| Normal | 09:15–15:30 | Continuous trading, cash and derivatives |
| Post-close | 15:40–16:00 | The closing price is computed here |

The **closing price is not the last traded price** — it is the volume-weighted
average of the last half hour, determined in the post-close session. This
matters for any calculation that uses "close".

## Circuit filters

Index-level circuit breakers halt the whole market at 10%, 15%, and 20%
moves, with the halt length depending on when the trigger fires:

| Trigger | Before 13:00 | 13:00–14:30 | After 14:30 |
|---|---|---|---|
| 10% | 45 min halt | 15 min halt | No halt |
| 15% | 1 hr 45 min | 45 min (before 14:00) | Rest of day (on/after 14:00) |
| 20% | Rest of day | Rest of day | Rest of day |

Each halt is followed by a 15-minute pre-open call auction (not applicable
where trading stops for the day).

Individual scrips also carry price bands (commonly 2%, 5%, 10%, 20%). A
scrip locked at its circuit can print `open == high == low == close` with
almost no volume — a real bar with zero range. Any indicator that divides by
range must handle it rather than raising.

## Order types

- **Market** — executes immediately at the prevailing price. No price
  certainty.
- **Limit** — executes only at the specified price or better. No execution
  certainty.
- **Stop-loss** — triggers at a level, to cap a loss. A stop-loss is not a
  guaranteed exit price: a gap opens past it.

**Bid** is the best buy price, **ask** the best sell, and the **spread**
between them is a real cost on every round trip — wide spreads make a
backtest that assumes mid-price fills fictional. The order book shows depth
at each level, and total buy/sell quantity.

**Long** profits when price rises; **short** profits when it falls, and its
loss is unbounded.

## Corporate actions

Dividend, bonus issue, stock split, rights issue, buyback. All of them break
raw historical series — see `interpretation.md`. A bonus or split needs the
prior series adjusted before any per-share or return comparison across the
date; a dividend needs including in total return.

## Bhavcopy

The exchange's end-of-day snapshot, published daily after close: open, high,
low, close, last traded price, and volume for every scrip and contract, plus
circuit limits. It is the authoritative daily record and does not contain
dividend history or corporate-action detail — those come separately.

## Instruments

Equity, ETFs, derivatives (futures and options), bonds (government/G-Sec,
corporate, municipal), and Treasury bills (short-term central government
paper, up to one year, introduced 1917). Bonds are lending, not ownership —
bondholders are creditors with no voting rights.

The money market covers T-bills, call money, certificates of deposit,
commercial bills and paper; the capital market covers shares, debentures,
commodities and derivatives on the securities side, and mutual funds, bank
deposits, provident funds and small savings on the non-securities side.

## Data sources

| Need | Source | Note |
|---|---|---|
| Prices | `yfinance` (currently), broker APIs later | NSE has no stable free public API; scraping it is fragile |
| Holdings | Kite Connect / Upstox / Angel One SmartAPI | Kite charges a monthly fee; Upstox and Angel One have free tiers |
| Consolidated holdings | CDSL / NSDL CAS PDF | Free, covers all demat accounts in one file |
| Mutual fund NAV | AMFI daily file | Plain text, simple to ingest on a schedule |
| Fundamentals | Screener.in export, or paid (Tijori, Trendlyne) | No public API; automated scraping is deliberately avoided — hence the paste/upload path |
| Annual reports | Company investor-relations pages, BSE/NSE filings | The authority for any ratio reconciliation |

## Compliance

Under SEBI's Investment Adviser Regulations 2013, giving investment advice
*to other people for consideration* requires registering as an Investment
Adviser. Building and using this for your own portfolio is unaffected — it
becomes relevant only on sharing, selling, or letting someone else act on
the output. SEBI's November 2024 advisory on virtual trading platforms
similarly constrains distribution of simulated trading, not personal use.

Keep the "for personal, informational use only — not investment advice"
label visible regardless, and keep the output free of verdicts.
