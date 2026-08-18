# Financial ratios — six families, Indian bases

Implemented in `backend/app/fundamentals.py`. `GET /api/fundamentals/definitions`
serves the live registry, so the documented numerator is by construction the
computed one. Verified against ITC Limited's FY24 disclosures in
`backend/tests/test_fundamentals.py`.

## The statutory table

Schedule III to the Companies Act 2013, with SEBI LODR Schedule V(B), fixes
these bases for Indian listed companies. Reproduced from ITC's own FY24
disclosure because this is the authority a computed figure has to agree with.

| Ratio | Numerator | Denominator |
|---|---|---|
| Current Ratio | Current Assets | Current Liabilities |
| Return on Equity | Profit for the year (**before exceptional items**) | **Average** Shareholders' Equity |
| Inventory Turnover | **Gross revenue** from sale of products & services | **Average** Inventory |
| Trade Receivables Turnover | Gross revenue | **Average** Trade Receivables |
| Trade Payables Turnover | COGS + Other Expenses − Non-Cash Expenditure | **Average** Trade Payables |
| Net Capital Turnover | Gross revenue | Working Capital (CA − CL) |
| Net Profit Ratio | Profit before exceptional items | Gross revenue |
| Return on Capital Employed | Profit before exceptional items, interest and tax | **Average** Capital Employed |

**Three traps in that table.**

1. *Average, not closing.* A company that doubled its inventory on the last
   day of the year has not doubled its inventory days. Using the closing
   balance for ITC's FY24 inventory turnover gives 5.50 against the
   disclosed 5.98.
2. *Revenue, not COGS.* Indian inventory turnover divides revenue by average
   inventory; the international convention divides COGS. For ITC these are
   5.98 and 2.73 — the same inventory, and not remotely comparable. Compute
   both and label which is which. Use the COGS basis against a non-Indian
   peer, and for days-of-inventory (days of *cost* held is the economically
   meaningful question).
3. *Which revenue line.* "Gross revenue from sale of products and services"
   excludes other operating revenue, so it differs from the P&L's revenue
   from operations — about 1% for a large FMCG company, which is the
   difference between reconciling with the annual report and not.

An average-denominator ratio **cannot exist for the earliest period** in a
series: there is no opening balance. Report it unavailable with that reason.

## The six families

**Liquidity** — Current Ratio, Quick Ratio (acid test), Cash Ratio,
Operating Cash Flow Ratio. Can the company meet the next year's obligations?

**Profitability** — Gross / EBITDA / Operating / Net / PBT margins, ROA,
ROE, ROCE, Cash Conversion (CFO ÷ PAT). How much of revenue survives to the
bottom line, and what the capital earns.

**Leverage & solvency** — Debt/Equity, Debt Ratio, Equity Ratio, Interest
Coverage, DSCR, Cash Flow to Debt, Capitalization. Can it survive a bad year?

**Efficiency** — Inventory / Receivables / Payables turnover and their day
equivalents (DIO, DSO, DPO), Asset and Fixed Asset turnover, Net Capital
Turnover, Operating Cycle, Cash Conversion Cycle. How hard the balance sheet
works.

**Valuation** — P/E, P/B, P/S, P/CF, P/FCF, EV/EBITDA, EV/Sales, Dividend
Yield. What you are paying for it.

**Market performance** — EPS, Book Value per Share, Dividend Payout,
Retention, Dividend Cover, Market-to-Book.

## The margin cascade

Strike every margin on **one** revenue denominator so they nest:

```
Revenue
  − COGS                        → Gross Profit      → Gross Margin
  − Employee cost − Other opex  → EBITDA            → EBITDA Margin
  − Depreciation                → Operating Profit  → Operating Margin
  + Other income − Finance cost
  ± Exceptional items           → PBT               → PBT Margin
  − Tax                         → PAT               → Net Margin
```

**Exclude other income from operating profit.** Interest on a cash pile is
not operating performance. ITC discloses a 38.0% "operating profit margin"
that includes ₹3,538 crores of other income; on operations alone it is
32.6%. Both are defensible, they are not the same measure, and only one is
comparable with a peer that has no treasury.

Why the cascade matters, from the course's own teaching model: a competitor
with a **50%** gross margin against our 40% ends with a **4%** net margin
against our 8%, because interest eats what the gross margin earned. Either
margin read alone gets the ranking backwards.

## DuPont

```
ROE = Net Margin × Asset Turnover × Equity Multiplier
    = PAT/Revenue × Revenue/Avg Assets × Avg Assets/Avg Equity
```

Where the three statements meet, and the only way to answer the question a
bare ROE cannot: did the return rise because the business earns more, or
because it borrowed more? A rising ROE with a flat margin and a climbing
equity multiplier is the same return at more risk. Use averages throughout
so the product reconciles to the Schedule III ROE exactly.

## Conventions worth keeping

- **Include lease liabilities in debt.** Ind AS 116 moved operating leases
  onto the balance sheet from FY20; a pre-FY20 debt figure that excludes
  them is not comparable with a post-FY20 one that does, and for a retailer
  or hotel chain the leases are most of the debt.
- **Negligible debt makes leverage ratios empty.** Indian issuers disclose
  Debt/Equity and coverage as "not relevant" when debt is immaterial.
  Compute them anyway — the figure is informative — but flag that an
  interest cover of 499× means only that finance costs round to nothing.
- **CAGR across a sign change is meaningless.** No constant rate takes a
  loss to a profit. Withhold it rather than computing from absolute values
  and presenting it as growth.
- **Three or five annual periods will not support a fitted trend.** Count
  favourable steps; do not regress five points and present the slope as a
  finding.
- **Neither direction is good for some ratios.** Days Payable Outstanding
  rising funds working capital cheaply *and* strains suppliers. Report the
  movement, not an improvement.
