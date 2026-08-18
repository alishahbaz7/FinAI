# Interpretation — how a correct number leads to a wrong conclusion

Every trap below is a case where the arithmetic is right and the reading is
wrong. Most are implemented as flags in `fundamentals.py`; the point of
having them written down is that the flag tells you *that* something is off
and this tells you *what it means*.

## Two caveats that always apply

**Ratios do not travel across industries.** A 2.9 current ratio and a 6×
inventory turnover mean different things in FMCG, banking, and construction.
A bank's balance sheet makes leverage ratios unrecognisable; a jeweller's
inventory turns over slowly by nature. Read every figure against the same
company's own history and its own sector's peers — never against a general
rule of thumb.

**Accounting policy moves ratios without the business moving.**
Depreciation method, inventory valuation, lease treatment, and revenue
recognition all shift these numbers. Two companies performing identically can
report different ratios, and one company can show a break in its own series
from a standards change rather than a change in trade. Ind AS 116 (FY20) is
the obvious example in India: it moved leases onto balance sheets and reset
every leverage ratio.

Neither caveat is conditional on the numbers. State both.

## Pairs that must be read together

**A comfortable current ratio with a thin quick ratio.** Current ratio 1.67
looks healthy; strip inventory and it is 0.44. Short-term cover then depends
on *selling stock* — which is exactly what a company under pressure cannot
do at book value. Always read the two together, and look at inventory as a
share of current assets.

**Profit that is not turning into cash.** CFO well below PAT for one year is
working-capital timing. Sustained, it points at earnings that exist on the
income statement and not in the bank. Cash conversion (CFO ÷ PAT) below ~0.7
deserves an explanation before anything else in the analysis is trusted.

**Receivables or inventory outgrowing revenue.** Receivables compounding
faster than sales means either credit terms are loosening or the balance is
not as collectable as it looks — revenue booked but never collected still
counts as revenue. Inventory outgrowing sales is either a deliberate build
ahead of demand or goods that are not moving and will be written down.

**Rising ROE with a flat margin.** Check the DuPont split. If the equity
share of the balance sheet fell while ROE rose, leverage did the work: the
same return carrying more risk.

**Negative working capital.** For a cash retailer this is strength —
suppliers fund the business, and the cash conversion cycle is negative.
Elsewhere it is a funding gap. Which one it is depends on the industry, not
on the number.

**Material exceptional items.** Margins struck before exceptional items will
not agree with a headline figure taken from elsewhere. Say which basis you
used. When exceptional items exceed a few percent of profit, the reported
bottom line is not the run rate.

**Dividend payout above 100%.** Funded from reserves or borrowing rather
than the year's profit. It cannot continue indefinitely, whatever the yield
looks like.

## Valuation

**A low P/E is not cheap and a high one is not expensive.** P/E prices
expected growth. A 12× P/E on an earnings stream about to halve is dear; a
40× P/E on one about to triple is not. Compare against the company's own
history and its sector, and always alongside the growth and return figures
that justify or condemn it.

**Prefer EV/EBITDA when capital structures differ.** It is neutral to
leverage, so it compares a levered company with an unlevered one more fairly
than P/E can.

**Cross-check earnings-based multiples against cash-based ones.** If P/E
looks reasonable and P/FCF does not, the earnings are not converting.

## Technical reading

**Trend context before anything else.** Momentum oscillators read oversold
for weeks inside intact downtrends. RSI below 30 says stretched, not
"about to turn".

**Support and resistance are areas, not decimals.** Cluster nearby swings
into zones; a price tested six times is one level tested six times, not six
levels. Touch count is the evidence, and when it was last tested matters —
a level held four times two years ago is not the same as four times this
quarter.

**Polarity flips.** A support that breaks tends to start acting as
resistance, and vice versa. It is not a new level; it is the same level
playing the opposite role, which is what makes it worth watching.

**A trendline break needs a close and volume.** A shadow poking through is
not a break. A close through it on below-average volume is a weak break —
report the volume multiple so the reader can discount it rather than assume
significance.

**Two touches is a coincidence with a ruler through it.** Three or more is a
pattern. A trendline is also a *local* construct: fit it to recent pivots,
because a line fitted across two years of a steepening trend ends up far
below the market and describes nothing about now.

**Volume divergence compares rates, not levels.** OBV is a running total, so
in any advance its latest reading is its highest — comparing levels finds
divergence nowhere. Compare how much each leg accumulated. And a leg whose
up-volume and down-volume roughly cancel has no net accumulation to diverge
from.

**Multi-timeframe.** Roll the parent bars up from the same dailies rather
than fetching a second series, so a disagreement is about the market and not
about two vendors. A daily signal against its weekly trend is a
counter-trend trade whether or not it was intended as one.

## Corporate actions

Without adjustment, historical series silently lie:

- A **1:2 bonus issue** reads as a 50% fall in EPS and price.
- A **stock split** does the same.
- A **rights issue** dilutes without a price break in the raw series.

Annual reports publish actual *and* adjusted EPS/DPS for exactly this
reason — ITC's FY17 1:2 bonus is the worked example in its Ten Years at a
Glance. Check for actions before comparing any per-share figure or computing
any return across the date.

## Mutual funds

A scheme has a NAV, not a traded price series: candlesticks, volume, and
price-based indicators do not apply. Analyse instead the category and
benchmark, rolling returns over several windows (not just since inception),
expense ratio and direct-vs-regular plan, portfolio concentration and
overlap with directly held stocks, and AUM relative to the strategy's
capacity. AMFI publishes daily NAVs as a plain-text file.

## Framing

No model — yours or a vendor's — reliably predicts prices at these horizons.
This is decision support: trend, momentum, scenario context. Where a forecast
is given at all, give a range with a confidence band, never a point number,
and record it so it can be checked against what actually happened.
