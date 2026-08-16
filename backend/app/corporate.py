"""Detect price discontinuities that aren't market moves.

Splits and bonus issues arrive already adjusted from our price provider —
verified by scanning ten years of IRCTC (1:5), NESTLEIND (1:10), INFY and ITC
for outsized gaps and finding none. What does *not* arrive adjusted, and
cannot be, is a **demerger**: when Tata Motors split into TMPV and TMCV on
14 Oct 2025, TMPV fell 40% overnight because the commercial-vehicle business
genuinely left the company. Shareholders lost nothing — they received TMCV
shares — but the price series records a crash that never happened to anyone.

Left alone, that one bar poisons everything downstream. Any setup firing in
the twenty sessions before it books a fake −40% into its base rate, and the
indicators around it read a collapse that no trader experienced.

**The detection rule leans on Indian market structure.** NSE applies daily
price bands of 2/5/10/20% to cash-segment stocks, so an overnight move beyond
the widest band is not something the market was allowed to do in one session.
Beyond that threshold the move is a corporate action, a data error, or a
listing change — none of which is a tradeable return. That is a far more
principled line than a hand-picked percentage, though it is not free of
judgement: stocks in the F&O segment are not subject to those bands, so the
threshold sits above 20% to leave real volatility room.

This flags and excludes. It deliberately does not rewrite history: back-
adjusting a demerger is wrong (the value really did leave), and silently
altering stored bars would make the cache disagree with the source.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional, Sequence

from app.market_data import Bar

#: Widest NSE daily price band is 20%. A larger overnight move means the
#: session-to-session comparison is not measuring market activity.
DISCONTINUITY_THRESHOLD = 0.25


@dataclass(frozen=True)
class Discontinuity:
    """A bar-to-bar jump too large to be a market move."""

    date: date
    previous_close: float
    close: float
    change_pct: float

    @property
    def direction(self) -> str:
        return "down" if self.change_pct < 0 else "up"


def detect(
    bars: Sequence[Bar], threshold: float = DISCONTINUITY_THRESHOLD
) -> list[Discontinuity]:
    """Sessions whose move exceeds what the market could legitimately do."""
    found: list[Discontinuity] = []
    for previous, current in zip(bars, bars[1:]):
        if not previous.close:
            continue
        change = (current.close - previous.close) / previous.close
        if abs(change) > threshold:
            found.append(
                Discontinuity(
                    date=current.date,
                    previous_close=previous.close,
                    close=current.close,
                    change_pct=round(change * 100, 2),
                )
            )
    return found


def discontinuity_indices(
    bars: Sequence[Bar], threshold: float = DISCONTINUITY_THRESHOLD
) -> set[int]:
    """Bar positions of each discontinuity, for window-overlap checks."""
    flagged: set[int] = set()
    for index in range(1, len(bars)):
        previous, current = bars[index - 1], bars[index]
        if not previous.close:
            continue
        if abs((current.close - previous.close) / previous.close) > threshold:
            flagged.add(index)
    return flagged


def spans_discontinuity(flagged: set[int], start: int, end: int) -> bool:
    """Whether a holding window from `start` to `end` crosses a flagged bar.

    The bar itself carries the jump, so a window that *ends* before it is
    clean while one that ends on or after it is not.
    """
    if not flagged:
        return False
    return any(start < index <= end for index in flagged)


def describe(discontinuities: Sequence[Discontinuity]) -> Optional[str]:
    """One line for the UI, or None when the series is clean."""
    if not discontinuities:
        return None
    if len(discontinuities) == 1:
        event = discontinuities[0]
        return (
            f"{event.change_pct:+.0f}% on {event.date:%d %b %Y} looks like a corporate "
            "action (demerger, spin-off or a data error) rather than a market move — "
            "windows crossing it are excluded."
        )
    return (
        f"{len(discontinuities)} price discontinuities detected "
        f"({', '.join(f'{d.date:%b %Y}' for d in discontinuities[:3])}"
        f"{', …' if len(discontinuities) > 3 else ''}) — windows crossing them are excluded."
    )
