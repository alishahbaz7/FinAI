# Candlestick patterns

Implemented in `backend/app/patterns.py`. Call `detect(bars)` rather than
eyeballing — it returns each match with the geometry, the prior trend, the
trigger, and whether the next session confirmed it.

## Anatomy

For one bar: `body = |close − open|`, `range = high − low`,
`upper shadow = high − max(open, close)`, `lower shadow = min(open, close) − low`.
A bullish candle closes above its open, a bearish one below.

**All thresholds are fractions of the bar's own range, never rupees.** A
₹5 body means something on a ₹50 stock and nothing on a ₹5,000 one. Body
size is additionally checked against ATR, so a shadowless-but-tiny bar is
not reported as a Marubozu.

| Shape | Test |
|---|---|
| Doji | body ≤ 10% of range |
| Marubozu | body ≥ 90% of range, both shadows ≤ 5% |
| Spinning top | body ≤ 35% of range, both shadows ≥ 20%, roughly symmetric |
| Hammer / Hanging Man shape | lower shadow ≥ 60% of range **and** ≥ 2× body; upper shadow ≤ 10% |
| Inverted Hammer / Shooting Star shape | upper shadow ≥ 60% of range **and** ≥ 2× body; lower shadow ≤ 10% |

## Context decides the name

This is the single most-missed rule. Prior trend is measured as the
least-squares slope through the closes *before* the pattern, expressed as a
percentage of price — so it is comparable at any price level and on any
timeframe.

| Shape | After a decline | After a rise |
|---|---|---|
| Long lower shadow, small body on top | **Hammer** (bullish reversal) | **Hanging Man** (bearish reversal) |
| Long upper shadow, small body below | **Inverted Hammer** (bullish reversal) | **Shooting Star** (bearish reversal) |

A reversal pattern in a flat stretch has the shape and not the setup. Report
it, flag that the context does not support it, and do not dress it up. In
practice most detected patterns fall in this bucket — that is a real finding
about how common the shapes are, not a bug.

## The taxonomy

**Neutral / indecision.** Doji (open ≈ close — buyers and sellers finished
level; genuinely directionless, so do not assign it a direction). Spinning
Top (small body, meaningful shadows both sides — a wide session that settled
nowhere).

**One bar, directional.**

| Pattern | Reads as | Claim |
|---|---|---|
| Bullish / Bearish Marubozu | continuation | One side owned the session end to end |
| Hammer | bullish reversal | Driven down, bought back by the close |
| Hanging Man | bearish reversal | An intraday collapse that was bought back — after a rise, a warning |
| Inverted Hammer | bullish reversal | Pushed up and lost it, but the attempt follows a decline |
| Shooting Star | bearish reversal | A rally sold into, giving back the whole day |
| Dragonfly Doji | bullish reversal | Whole range below the close, all of it recovered |
| Gravestone Doji | bearish reversal | Whole advance given back before the bell |

**Two bars.**

| Pattern | Reads as | Claim |
|---|---|---|
| Bullish / Bearish Engulfing | reversal | The second body swallows the first entirely |
| Bullish / Bearish Kicker | reversal | Gaps clear through the previous open and never trades back into it — usually an overnight event |
| Piercing Line | bullish reversal | Opens below the prior close, recovers past its midpoint but not its open |
| Dark Cloud Cover | bearish reversal | Mirror of Piercing Line |
| Bullish / Bearish Harami | potential reversal | A small body wholly inside the previous one — momentum stalled, nothing turned yet |
| Tweezer Top / Bottom | reversal | Two sessions reject the same extreme — support/resistance compressed into two bars |

Engulfing is stronger than Piercing (full recovery beats partial), and both
beat Harami (which only says the trend could not extend). A Kicker is the
most abrupt of the group.

**Three bars.**

| Pattern | Reads as | Claim |
|---|---|---|
| Morning Star / Morning Doji Star | bullish reversal | Sell-off, a small-bodied pause clear of it, then a close back past the first body's midpoint |
| Evening Star / Evening Doji Star | bearish reversal | Mirror |
| Bullish / Bearish Abandoned Baby | reversal | A doji marooned by gaps on *both* sides, shadows included — the strict reading of the star, and the rarest |
| Three White Soldiers | reversal off a decline, continuation inside an uptrend | Three full bodies marching up, each opening inside the last and closing near its high |
| Three Black Crows | mirror | |

**Four bars.** Bullish / Bearish Three Line Strike — three same-colour
candles then one that swallows all three. Counter-intuitively a
**continuation**: the engulfing bar is read as one round of profit-taking
inside a trend that resumes.

**Confirmations.** Three Inside Up/Down is a Harami whose third bar follows
through; Three Outside Up/Down is an Engulfing whose third bar follows
through. Reported as patterns in their own right because a confirmed two-bar
reversal is materially stronger than an unconfirmed one.

## Precedence

Patterns nest by construction — nearly every three-bar pattern contains
two-bar ones. Each bar is described by the **longest** pattern ending there,
tried four bars first down to one. Reporting every nested match would give
one bar three or four "patterns" and turn the output into noise.

## Confirmation

Every directional pattern has a trigger level. Confirmation is the *next*
session closing through it — a close, not a shadow poking at it. The pattern
on the most recent bar is always pending, and saying "pending" is more
useful than treating it as a signal.

## Volume

Reported alongside every pattern as a multiple of its 20-bar average, never
folded into it. How many people took part is worth knowing separately from
what shape the bar made. A reversal on half the average volume is a weaker
claim than the same shape on double.
