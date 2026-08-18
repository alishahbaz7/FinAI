---
name: equity-analysis
description: Analyse an Indian stock or mutual fund — technical, fundamental, or both. Use when asked to analyse/review/evaluate a ticker or scheme, read a candlestick chart or pattern, compute or interpret financial ratios from statements, judge valuation, or explain what an indicator or annual-report line means. Also use when extending FinAI's analysis code, so new work follows the same India-exact definitions and no-verdict discipline as the existing engine.
---

# Equity & fund analysis

This skill encodes the method FinAI's analysis engine implements, so a
written analysis and a computed one agree. Two rules override everything
else here.

**Compute, don't guess.** The repo already contains the engines. Use them
rather than doing arithmetic in your head or from memory of a formula:

| Need | Module | Entry point |
|---|---|---|
| Indicators (SMA/EMA/RSI/MACD/Bollinger/ATR/OBV) | `backend/app/indicators.py` | one function per indicator |
| Candlestick patterns | `backend/app/patterns.py` | `detect(bars)` |
| Trendlines, channels, level zones, timeframes | `backend/app/structure.py` | `trendline`, `channel`, `level_zones`, `resample` |
| Ratios, trends, DuPont, flags | `backend/app/fundamentals.py` | `analyse(company, periods)` |
| Has this setup ever worked here? | `backend/app/baserate.py` | `base_rates(bars)` |
| Cross-lens observations and limits | `backend/app/reading.py` | `build_reading(...)` |
| Everything, assembled | `backend/app/analysis.py` | `analyse(symbol, bars)` |

`GET /api/fundamentals/definitions` lists every ratio with the numerator and
denominator actually used. Consult it rather than reciting a formula.

**Never issue a verdict.** No buy, sell, hold, target price, or score.
Report what each measure says, with the number behind it, and name the
disagreement when measures conflict — that disagreement is usually the most
informative thing available. The user is analysing their own portfolio;
under SEBI's Investment Adviser Regulations 2013 this stays personal
informational use, and advice framing is both wrong and a compliance
problem. Say "RSI is 34.2, in the neutral band" — not "oversold, good
entry".

## Workflow

1. **Establish what kind of question it is.** Technical (price action, a
   trade horizon of weeks), fundamental (business quality, a horizon of
   quarters), or both. A mutual fund has a NAV, not a traded price series —
   candlesticks and price indicators do not apply to it; analyse its
   holdings, category, expense ratio, and rolling returns instead.

2. **Run the engine, then read its output.** Don't paraphrase a chart from
   memory. If price data is unavailable, say so rather than reasoning about
   levels you have not computed.

3. **Read every measure against its own context.** A ratio is meaningless
   without the company's own history and its sector's norms; a candlestick
   is meaningless without the trend it interrupts. See
   `references/interpretation.md` for the specific traps.

4. **State what you could not compute, and why.** A ratio needing an
   opening balance is unavailable for the earliest period *by definition*.
   Blank is a finding; zero is a fabrication.

5. **Close with the disagreements, not a summary verdict.** Where the
   daily and weekly timeframes conflict, where margin and ROE tell
   different stories, where a pattern formed without its setup.

## The four technical lenses, and why they stay separate

They fail differently, so blending them hides exactly what you need:

- **Momentum** (RSI, MACD, moving averages) — can sit oversold for weeks
  inside an intact downtrend.
- **Structure** (trendlines, channels, support/resistance) — says nothing
  about whether a move is stretched.
- **Patterns** (candlesticks) — one or three sessions' argument, no more.
- **Timeframe** — a daily signal against its weekly trend is a
  counter-trend trade whether or not it was meant as one.

Report them as four reads. If three agree and one does not, that is the
finding.

## Non-negotiable specifics

These are the points where a plausible-looking analysis goes quietly wrong.

**Context names a candlestick, not its shape.** A small body with a long
lower shadow is a Hammer after a decline and a Hanging Man after a rise —
identical geometry, opposite meaning. Same for Inverted Hammer / Shooting
Star. Never name one without checking the prior trend. Full taxonomy and
recognition rules: `references/candlesticks.md`.

**A pattern is a hypothesis until the next bar votes.** Report the trigger
level and whether price closed through it. The newest pattern is always
pending.

**Recognition is not the same as whether recognition pays.** Before quoting
a pattern or indicator as a reason, check `base_rates(bars)` for that setup
on that symbol. A win rate without its baseline is the easiest way to fool
yourself, and most setups honestly return "no measurable edge". Quote the
occurrence count, the baseline, the p-value, and whether the result survives
costs — never the win rate alone. Note that ~60 tests run per symbol, so
expect around three false positives from chance; a lone significant result
deserves suspicion, one repeating across horizons deserves attention.

**Indian ratio definitions differ from the textbook.** Schedule III to the
Companies Act 2013 and SEBI LODR require specific bases:

- Turnover and return ratios divide by the **average** balance, not the
  closing one.
- Inventory turnover uses **revenue** as its numerator, where the US
  convention uses COGS — the two are not comparable.
- Return on equity is struck on profit **before exceptional items**, over
  **average** equity.

Get any of these wrong and your figure misses the company's own disclosure
by a visible margin. Full table with exact numerators: `references/ratios.md`.

**Corporate actions break historical series.** An unadjusted EPS or price
series reads a 1:2 bonus issue as a 50% fall. Check for bonuses, splits, and
rights issues before comparing across years; annual reports publish both
actual and adjusted figures for exactly this reason.

**Margins need one denominator.** Strike gross, EBITDA, operating, and net
margins on the same revenue line so they nest. Exclude other income from
operating profit — treasury income on a large cash pile is not operating
performance, and including it is the commonest way an operating margin gets
overstated.

**Every number carries its basis.** ROCE on total-assets-less-current-
liabilities differs from ROCE on a netted-off base by percentage points
without either being wrong. State the basis or the comparison is worthless.

## References

- `references/candlesticks.md` — the full pattern taxonomy, recognition
  geometry, and what each one claims
- `references/ratios.md` — six families, India-exact definitions, the
  Schedule III disclosure table
- `references/interpretation.md` — the traps: cross-industry comparison,
  accounting policy, liquidity that is not liquid, earnings that are not cash
- `references/market-mechanics.md` — Indian market structure: sessions,
  circuit filters, order types, corporate actions, bhavcopy, participants
