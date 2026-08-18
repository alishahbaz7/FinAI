"""Market structure: swings, trendlines, channels, level zones, timeframes.

Where indicators.py answers "what is momentum doing", this answers "what
shape is the chart". The two fail differently and that is the point — an
oscillator can read oversold for weeks inside an intact downtrend, and a
trendline says nothing about whether the move is stretched.

Four things live here, each corresponding to something the naive version
gets wrong:

**Trendlines** are fitted to swing points, not to every bar, because a
trendline connects highs or lows — the interior of a candle is not a
touch. The regression is then translated outward until nothing breaches
it, so a support line actually sits under the lows rather than through
them.

**Channels** come from a regression of closes with parallel rails at the
extreme residuals. Ascending, descending, and horizontal are the same
construct at different slopes.

**Level zones** cluster nearby swing points instead of reporting each one.
Six swing highs within half an ATR of each other are one level tested six
times, and that is a far stronger statement than six separate levels —
which is exactly what a naive list of swing prices reports.

**Polarity** tracks levels that broke and then held from the other side.
A support that becomes resistance is not a new level; it is the same
level, and knowing it flipped is what makes it worth watching.

Timeframe resampling sits here too, because reading a daily signal against
its weekly parent is a structural check, not a momentum one.
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional, Sequence

from app.indicators import atr, latest
from app.market_data import Bar

Kind = Literal["support", "resistance"]

ASCENDING = "ascending"
DESCENDING = "descending"
HORIZONTAL = "horizontal"

# A slope flatter than this, as a percentage of price per bar, is a
# horizontal channel rather than a shallow trend.
FLAT_SLOPE_PCT = 0.05

# Distances are measured in ATRs so the same tolerances work at any price.
TOUCH_TOLERANCE_ATR = 0.5
CLUSTER_TOLERANCE_ATR = 0.75
BREAK_TOLERANCE_ATR = 0.25

# How many recent swings a trendline is fitted to. A trendline is a local
# construct; see `trendline` for why fitting all of history breaks it.
MAX_TRENDLINE_PIVOTS = 6


@dataclass(frozen=True)
class Swing:
    index: int
    date: date
    price: float
    kind: Kind


@dataclass(frozen=True)
class Trendline:
    """A fitted trendline and the evidence for it.

    `touches` is the number that matters: two points define a line, so a
    two-touch trendline is a coincidence with a ruler through it. Three or
    more is a pattern. `broken` follows Q36 — a close through the line by a
    meaningful margin, with the volume on that bar reported so "significant
    volume" can be judged rather than assumed.
    """

    kind: Kind
    slope: float                  # price units per bar
    slope_pct_per_bar: float
    intercept: float
    touches: int
    from_index: int               # bar the line is anchored at, for drawing
    from_date: date
    to_date: date
    from_value: float
    current_value: float
    distance_pct: float           # last close against the line
    broken: bool
    break_date: Optional[date] = None
    break_volume_ratio: Optional[float] = None

    def value_at(self, index: int) -> float:
        return self.slope * index + self.intercept


@dataclass(frozen=True)
class Channel:
    """Parallel rails around a regression of closes (Q37, Q38)."""

    direction: str                # ascending | descending | horizontal
    slope_pct_per_bar: float
    upper_start: float            # rail values at the first bar, for drawing
    lower_start: float
    upper_now: float
    lower_now: float
    width_pct: float              # rail separation as a share of price
    position_pct: float           # where the last close sits, 0 = lower rail
    touches_upper: int
    touches_lower: int


@dataclass(frozen=True)
class LevelZone:
    """A price area that has mattered more than once.

    Clustered rather than exact, because price respects areas and not
    decimals. `flipped` records a change in polarity (Q32, Q33): the level
    was broken and then held from the far side, which makes it the same
    level playing the opposite role.
    """

    price: float
    kind: Kind
    touches: int
    first_touch: date
    last_touch: date
    distance_pct: float
    flipped: bool
    note: str


# =========================================================================
# Swings
# =========================================================================


def swings(bars: Sequence[Bar], swing: int = 5) -> list[Swing]:
    """Local extremes with `swing` bars clear on either side, oldest first.

    A wider `swing` gives fewer, more meaningful pivots. Bars within
    `swing` of either end are skipped: a high cannot be confirmed as a
    swing high until enough sessions have passed to fail to exceed it, and
    pretending otherwise would report the last bar as a pivot every time.
    """
    if swing <= 0:
        raise ValueError("swing must be positive")

    found: list[Swing] = []
    for i in range(swing, len(bars) - swing):
        neighbourhood = range(i - swing, i + swing + 1)
        if all(bars[i].high >= bars[j].high for j in neighbourhood):
            found.append(Swing(i, bars[i].date, bars[i].high, "resistance"))
        if all(bars[i].low <= bars[j].low for j in neighbourhood):
            found.append(Swing(i, bars[i].date, bars[i].low, "support"))
    return found


def _regression(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float]:
    """Least-squares slope and intercept; zero slope if x has no spread."""
    n = len(xs)
    if n < 2:
        return 0.0, (ys[0] if ys else 0.0)
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    variance = sum((x - mean_x) ** 2 for x in xs)
    if variance <= 0:
        return 0.0, mean_y
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / variance
    return slope, mean_y - slope * mean_x


def _atr_now(bars: Sequence[Bar], period: int = 14) -> float:
    """Current ATR, falling back to mean bar range on a short series."""
    value = latest(
        atr([b.high for b in bars], [b.low for b in bars], [b.close for b in bars], period)
    )
    if value and value > 0:
        return value
    spans = [b.high - b.low for b in bars]
    mean_span = sum(spans) / len(spans) if spans else 0.0
    return mean_span if mean_span > 0 else 1e-9


# =========================================================================
# Trendlines
# =========================================================================


def trendline(
    bars: Sequence[Bar],
    kind: Kind = "support",
    *,
    swing_size: int = 5,
    min_touches: int = 2,
    max_pivots: int = MAX_TRENDLINE_PIVOTS,
) -> Optional[Trendline]:
    """Fit a trendline to the recent swing points of one side.

    The regression through the swings sets the *slope*; the line is then
    translated outward until no swing breaches it, so the result sits under
    the lows (support) or over the highs (resistance) as a hand-drawn line
    would. Slope and offset are separated deliberately: the slope is the
    trend, and the offset is where the trend's floor currently is.

    Only the most recent `max_pivots` swings are used, because that is what
    a trendline is. Fitting every pivot across two years of history gives a
    line that describes the whole period and touches almost none of it —
    after translation it grazes one extreme low and sits far below the
    rest, so the touch count collapses and no line is reported at all. A
    trader draws the line off the last few higher lows; so does this.

    Returns None when there are too few swings on that side to fit
    anything — better than a line through two arbitrary points.
    """
    pivots = [s for s in swings(bars, swing_size) if s.kind == kind]
    if len(pivots) < min_touches:
        return None
    pivots = pivots[-max_pivots:]

    xs = [float(p.index) for p in pivots]
    ys = [p.price for p in pivots]
    slope, intercept = _regression(xs, ys)

    # Translate until nothing breaches: support goes under the lowest
    # residual, resistance over the highest.
    residuals = [y - (slope * x + intercept) for x, y in zip(xs, ys)]
    intercept += min(residuals) if kind == "support" else max(residuals)

    tolerance = TOUCH_TOLERANCE_ATR * _atr_now(bars)
    touches = sum(
        1 for x, y in zip(xs, ys) if abs(y - (slope * x + intercept)) <= tolerance
    )
    if touches < min_touches:
        return None

    last_index = len(bars) - 1
    current = slope * last_index + intercept
    last_close = bars[-1].close

    # Q36: a break is a *close* through the line by a meaningful margin,
    # not a shadow that poked at it.
    break_margin = BREAK_TOLERANCE_ATR * _atr_now(bars)
    break_index: Optional[int] = None
    for i in range(pivots[0].index, len(bars)):
        line = slope * i + intercept
        through = (
            bars[i].close < line - break_margin
            if kind == "support"
            else bars[i].close > line + break_margin
        )
        if through:
            break_index = i
            break

    volume_ratio = None
    if break_index is not None:
        start = max(0, break_index - 20)
        baseline = [b.volume for b in bars[start:break_index]]
        average = sum(baseline) / len(baseline) if baseline else 0.0
        if average > 0:
            volume_ratio = round(bars[break_index].volume / average, 2)

    mean_price = sum(b.close for b in bars) / len(bars)
    return Trendline(
        kind=kind,
        slope=round(slope, 4),
        slope_pct_per_bar=round(slope / mean_price * 100, 3) if mean_price else 0.0,
        intercept=round(intercept, 4),
        touches=touches,
        from_index=pivots[0].index,
        from_date=pivots[0].date,
        to_date=pivots[-1].date,
        from_value=round(slope * pivots[0].index + intercept, 2),
        current_value=round(current, 2),
        distance_pct=round((last_close - current) / current * 100, 2) if current else 0.0,
        broken=break_index is not None,
        break_date=bars[break_index].date if break_index is not None else None,
        break_volume_ratio=volume_ratio,
    )


# =========================================================================
# Channels
# =========================================================================


def channel(bars: Sequence[Bar], *, min_bars: int = 20) -> Optional[Channel]:
    """Parallel rails around the regression of closes.

    Rails sit at the extreme residuals of the *highs* and *lows*, so the
    channel contains the whole price action rather than just its closes.
    The direction label is the same construct read at three slopes:
    ascending is Q38's strong uptrend, horizontal is Q37's range.
    """
    if len(bars) < min_bars:
        return None

    xs = [float(i) for i in range(len(bars))]
    slope, intercept = _regression(xs, [b.close for b in bars])

    upper_offset = max(b.high - (slope * i + intercept) for i, b in enumerate(bars))
    lower_offset = min(b.low - (slope * i + intercept) for i, b in enumerate(bars))

    last = len(bars) - 1
    centre_now = slope * last + intercept
    upper_now = centre_now + upper_offset
    lower_now = centre_now + lower_offset

    mean_price = sum(b.close for b in bars) / len(bars)
    slope_pct = slope / mean_price * 100 if mean_price else 0.0
    if slope_pct > FLAT_SLOPE_PCT:
        direction = ASCENDING
    elif slope_pct < -FLAT_SLOPE_PCT:
        direction = DESCENDING
    else:
        direction = HORIZONTAL

    width = upper_now - lower_now
    last_close = bars[-1].close
    position = ((last_close - lower_now) / width * 100) if width > 0 else 50.0

    tolerance = TOUCH_TOLERANCE_ATR * _atr_now(bars)
    touches_upper = sum(
        1 for i, b in enumerate(bars)
        if abs(b.high - (slope * i + intercept + upper_offset)) <= tolerance
    )
    touches_lower = sum(
        1 for i, b in enumerate(bars)
        if abs(b.low - (slope * i + intercept + lower_offset)) <= tolerance
    )

    return Channel(
        direction=direction,
        slope_pct_per_bar=round(slope_pct, 3),
        upper_start=round(intercept + upper_offset, 2),
        lower_start=round(intercept + lower_offset, 2),
        upper_now=round(upper_now, 2),
        lower_now=round(lower_now, 2),
        width_pct=round(width / last_close * 100, 2) if last_close else 0.0,
        position_pct=round(max(0.0, min(100.0, position)), 1),
        touches_upper=touches_upper,
        touches_lower=touches_lower,
    )


# =========================================================================
# Level zones and polarity
# =========================================================================


def level_zones(
    bars: Sequence[Bar],
    *,
    swing_size: int = 5,
    max_zones: int = 6,
) -> list[LevelZone]:
    """Swing points clustered into zones, strongest first.

    Clustering is the whole value: `support_resistance` in indicators.py
    returns raw swing prices and leaves grouping to the caller, and read
    literally that turns one much-tested level into six weak ones. Zones
    are merged when they fall within `CLUSTER_TOLERANCE_ATR` of each other
    and ranked by touch count, since a level tested four times is a
    stronger statement than one tested twice — however recent.

    Each zone is then labelled support or resistance by where it sits
    relative to the current price, not by which kind of swing formed it.
    That is what makes polarity visible: a level built from lows that now
    sits above price is a support that flipped to resistance (Q32, Q33).
    """
    pivots = swings(bars, swing_size)
    if not pivots:
        return []

    tolerance = CLUSTER_TOLERANCE_ATR * _atr_now(bars)
    last_close = bars[-1].close

    clusters: list[list[Swing]] = []
    for pivot in sorted(pivots, key=lambda s: s.price):
        if clusters and abs(pivot.price - clusters[-1][-1].price) <= tolerance:
            clusters[-1].append(pivot)
        else:
            clusters.append([pivot])

    zones: list[LevelZone] = []
    for group in clusters:
        price = sum(s.price for s in group) / len(group)
        by_date = sorted(group, key=lambda s: s.index)
        # Where the level sits *now* decides its role, regardless of which
        # kind of swing built it.
        role: Kind = "resistance" if price > last_close else "support"
        formed_from = {s.kind for s in group}
        flipped = role not in formed_from

        if flipped and role == "resistance":
            note = "Was support; price broke below and it now caps from above — polarity flipped."
        elif flipped and role == "support":
            note = "Was resistance; price broke above and it now holds from below — polarity flipped."
        else:
            # The touch count is already the zone's headline number; spending
            # the note on repeating it wastes the line. When it was last
            # tested is the part the count does not tell you — a level held
            # four times two years ago is not the same as four times this
            # quarter.
            span = "" if by_date[0].date == by_date[-1].date else f" from {by_date[0].date:%b %Y}"
            note = f"Held as {role}{span}, last tested {by_date[-1].date:%d %b %Y}."

        zones.append(
            LevelZone(
                price=round(price, 2),
                kind=role,
                touches=len(group),
                first_touch=by_date[0].date,
                last_touch=by_date[-1].date,
                distance_pct=round((price - last_close) / last_close * 100, 2),
                flipped=flipped,
                note=note,
            )
        )

    # Most-tested first, nearest as the tie-break.
    zones.sort(key=lambda z: (-z.touches, abs(z.distance_pct)))
    return zones[:max_zones]


# =========================================================================
# Timeframes
# =========================================================================


def resample(bars: Sequence[Bar], period: Literal["W", "M"]) -> list[Bar]:
    """Roll daily bars up into weekly or monthly ones.

    Q39/Q40: a signal is worth more when the timeframe above it agrees, and
    the cheapest way to check that is to build the parent bars from the
    same data rather than fetch a second series — which would also risk the
    two disagreeing for reasons that have nothing to do with the market.

    Each aggregate takes the first open, the extreme high and low, the last
    close, and the summed volume, and is dated by its final session so it
    lines up with the daily series it came from. The newest bucket is
    partial whenever the week or month is still running; that is
    intentional, since the current week's high is a real number.
    """
    if period not in ("W", "M"):
        raise ValueError("period must be 'W' or 'M'")

    def bucket(d: date) -> tuple[int, int]:
        if period == "M":
            return d.year, d.month
        iso = d.isocalendar()
        return iso[0], iso[1]

    out: list[Bar] = []
    group: list[Bar] = []
    key: Optional[tuple[int, int]] = None

    for bar in bars:
        current = bucket(bar.date)
        if key is not None and current != key:
            out.append(_merge(group))
            group = []
        key = current
        group.append(bar)
    if group:
        out.append(_merge(group))
    return out


def _merge(group: Sequence[Bar]) -> Bar:
    return Bar(
        date=group[-1].date,
        open=group[0].open,
        high=max(b.high for b in group),
        low=min(b.low for b in group),
        close=group[-1].close,
        volume=sum(b.volume for b in group),
    )
