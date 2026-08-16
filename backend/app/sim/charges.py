"""Statutory and broker charges on Indian equity trades.

The point of this module is not bookkeeping — it's teaching. Two facts do more
damage to a new trader's account than any bad chart read, and both are
invisible until you compute them:

  * The DP charge is *flat* (Rs 15.34 per scrip per day on a delivery sell).
    Selling Rs 3,000 of one stock hands over 0.5% before anything else.
  * An intraday round trip costs roughly 0.06–0.10% all-in. A scalping system
    aiming at 0.15% moves is giving most of its gross edge to the government
    and the exchange.

So every result here is *itemised* and every round trip reports its breakeven
price. "You need +0.72% just to get your money back" is a lesson that lands
once and sticks.

Rates live in config/charges.json, versioned by effective date — see the
_readme block in that file for why.

All arithmetic runs in Decimal. Charges are rounded at each line the way a
contract note rounds them, and binary floats get that wrong: 285000 *
0.000001 is 0.28499999999999998, which rounds to 0.28 where a broker bills
0.29. Values are converted back to float only at the model boundary, after
rounding, so JSON stays simple.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict

CONFIG_FILE = Path(__file__).resolve().parent / "config" / "charges.json"

Side = Literal["buy", "sell"]
Product = Literal["CNC", "MIS"]
Exchange = Literal["NSE", "BSE"]

_QUANTUM = {"rupee": Decimal("1"), "paisa": Decimal("0.01")}


class ChargeConfigError(ValueError):
    """The charge schedule is missing something the caller asked for."""


def _dec(value: float | int | str | Decimal) -> Decimal:
    """Decimal carrying the value a human meant, not its binary approximation.

    Via str(): Decimal(0.285) is 0.28499999999999998, Decimal("0.285") is
    0.285. Rate cards are written in decimal, so decimal is what we compute in.
    """
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _round(amount: Decimal, mode: str = "paisa") -> float:
    """Round the way a contract note does — half-up, not banker's."""
    quantum = _QUANTUM.get(mode)
    if quantum is None:
        raise ChargeConfigError(f"Unknown rounding mode {mode!r}.")
    return float(amount.quantize(quantum, rounding=ROUND_HALF_UP))


class ChargeBreakdown(BaseModel):
    """Every charge on one executed order leg, itemised.

    Itemised on purpose: a single "charges: Rs 654" number teaches nothing,
    while seeing STT dwarf brokerage teaches you that zero-brokerage doesn't
    mean cheap.
    """

    model_config = ConfigDict(frozen=True)

    side: Side
    product: Product
    exchange: Exchange
    quantity: float
    price: float
    turnover: float

    brokerage: float
    stt: float
    exchange_txn: float
    sebi_turnover: float
    ipft: float
    stamp_duty: float
    gst: float
    dp_charge: float
    total: float

    #: Which dated rate card produced these numbers.
    schedule_effective_from: date
    #: True when the trade predates every schedule we hold, so the oldest one
    #: was applied. Surface this — the numbers are indicative, not exact.
    approximated: bool

    @property
    def pct_of_turnover(self) -> float:
        return round(self.total / self.turnover * 100, 4) if self.turnover else 0.0


class RoundTripCosts(BaseModel):
    """Buy leg + sell leg, and what they do to the P&L."""

    model_config = ConfigDict(frozen=True)

    buy: ChargeBreakdown
    sell: ChargeBreakdown
    total_charges: float
    gross_pnl: float
    net_pnl: float
    #: The sell price at which this trade nets exactly zero.
    breakeven_price: float
    #: How far the price must move from the buy price just to break even.
    breakeven_move_pct: float
    charges_pct_of_turnover: float
    #: None when the trade was a gross loss — a ratio against a negative
    #: denominator reads as a nonsense percentage rather than a warning.
    charges_pct_of_gross_pnl: Optional[float]


class ChargeBook:
    """A set of dated rate cards, and the maths that applies them."""

    def __init__(self, schedules: list[dict[str, Any]]) -> None:
        if not schedules:
            raise ChargeConfigError("No charge schedules configured.")
        # Newest first, so schedule_for() can take the first match.
        self._schedules = sorted(schedules, key=lambda s: s["effective_from"], reverse=True)

    @classmethod
    def from_file(cls, path: Path = CONFIG_FILE) -> "ChargeBook":
        raw = json.loads(path.read_text())
        return cls(raw["schedules"])

    def schedule_for(
        self, trade_date: date, segment: str = "equity"
    ) -> tuple[dict[str, Any], bool]:
        """Rate card in force on `trade_date`, and whether it's approximated."""
        matches = [s for s in self._schedules if s["segment"] == segment]
        if not matches:
            raise ChargeConfigError(f"No charge schedule for segment {segment!r}.")
        for schedule in matches:  # newest first
            if date.fromisoformat(schedule["effective_from"]) <= trade_date:
                return schedule, False
        # Trade predates everything we hold. Fall back to the oldest card
        # rather than refusing — but say so.
        return matches[-1], True

    def charges_for_leg(
        self,
        *,
        side: Side,
        product: Product,
        quantity: float,
        price: float,
        trade_date: Optional[date] = None,
        exchange: Exchange = "NSE",
        apply_dp: bool = True,
        segment: str = "equity",
    ) -> ChargeBreakdown:
        """Charges on ONE executed order leg.

        Brokerage is billed per executed order, so this models a single order.
        If a position was built with three separate orders, call this three
        times and sum — that is genuinely what your broker does, and it is why
        scaling into a position intraday costs more than one big order.

        `apply_dp` exists because the DP charge is per scrip per *day*, not per
        trade: selling the same scrip twice in one day is billed once. Pass
        False on subsequent sells of the same scrip on the same day.
        """
        if quantity <= 0 or price <= 0:
            raise ValueError("quantity and price must be positive.")

        trade_date = trade_date or date.today()
        schedule, approximated = self.schedule_for(trade_date, segment)

        products = schedule.get("products", {})
        if product not in products:
            raise ChargeConfigError(
                f"Product {product!r} not in the {schedule['effective_from']} schedule."
            )
        cfg = products[product]
        turnover = _dec(quantity) * _dec(price)

        brokerage = self._brokerage(cfg.get("brokerage", {}), turnover)
        stt = self._rate_charge(cfg.get("stt"), side, turnover)
        stamp_duty = self._rate_charge(cfg.get("stamp_duty"), side, turnover)
        exchange_txn = self._per_exchange(cfg.get("exchange_txn"), exchange, turnover)
        ipft = self._per_exchange(cfg.get("ipft"), exchange, turnover)

        sebi_cfg = cfg.get("sebi_turnover") or {}
        sebi_turnover = _round(
            turnover * _dec(sebi_cfg.get("rate", 0)), sebi_cfg.get("round", "paisa")
        )

        # GST applies to the broker/exchange/regulator fees, never to STT or
        # stamp duty — those are taxes in their own right.
        gst_cfg = cfg.get("gst") or {}
        taxable = {
            "brokerage": brokerage,
            "exchange_txn": exchange_txn,
            "sebi_turnover": sebi_turnover,
            "ipft": ipft,
        }
        gst_base = sum((_dec(taxable[k]) for k in gst_cfg.get("on", [])), Decimal(0))
        gst = _round(_dec(gst_cfg.get("rate", 0)) * gst_base, gst_cfg.get("round", "paisa"))

        dp_cfg = cfg.get("dp_charge") or {}
        dp_charge = (
            float(dp_cfg.get("amount", 0.0)) if apply_dp and dp_cfg.get("on") == side else 0.0
        )

        components = [
            brokerage,
            stt,
            exchange_txn,
            sebi_turnover,
            ipft,
            stamp_duty,
            gst,
            dp_charge,
        ]
        total = _round(sum((_dec(c) for c in components), Decimal(0)))

        return ChargeBreakdown(
            side=side,
            product=product,
            exchange=exchange,
            quantity=quantity,
            price=price,
            turnover=_round(turnover),
            brokerage=brokerage,
            stt=stt,
            exchange_txn=exchange_txn,
            sebi_turnover=sebi_turnover,
            ipft=ipft,
            stamp_duty=stamp_duty,
            gst=gst,
            dp_charge=dp_charge,
            total=total,
            schedule_effective_from=date.fromisoformat(schedule["effective_from"]),
            approximated=approximated,
        )

    def breakeven_price(
        self,
        *,
        product: Product,
        quantity: float,
        buy_price: float,
        buy_date: Optional[date] = None,
        sell_date: Optional[date] = None,
        exchange: Exchange = "NSE",
    ) -> float:
        """Sell price at which the trade nets exactly zero.

        Solved by fixed-point iteration: sell-side charges depend on the sell
        price, which depends on the charges. Converges in 2–3 passes because
        charges are ~0.1% of turnover, and the result is rounded *up* to the
        next paisa — rounding down would leave you a paisa short of breaking
        even, which rather defeats the purpose.
        """
        buy = self.charges_for_leg(
            side="buy",
            product=product,
            quantity=quantity,
            price=buy_price,
            trade_date=buy_date,
            exchange=exchange,
        )
        entry = _dec(buy_price)
        qty = _dec(quantity)
        price = entry
        for _ in range(25):
            sell = self.charges_for_leg(
                side="sell",
                product=product,
                quantity=quantity,
                price=float(price),
                trade_date=sell_date,
                exchange=exchange,
            )
            new_price = entry + (_dec(buy.total) + _dec(sell.total)) / qty
            if abs(new_price - price) < Decimal("0.000001"):
                price = new_price
                break
            price = new_price
        return float(price.quantize(Decimal("0.01"), rounding=ROUND_CEILING))

    def round_trip(
        self,
        *,
        product: Product,
        quantity: float,
        buy_price: float,
        sell_price: float,
        buy_date: Optional[date] = None,
        sell_date: Optional[date] = None,
        exchange: Exchange = "NSE",
    ) -> RoundTripCosts:
        """Full cost of a completed trade, plus what it took to break even."""
        buy = self.charges_for_leg(
            side="buy",
            product=product,
            quantity=quantity,
            price=buy_price,
            trade_date=buy_date,
            exchange=exchange,
        )
        sell = self.charges_for_leg(
            side="sell",
            product=product,
            quantity=quantity,
            price=sell_price,
            trade_date=sell_date,
            exchange=exchange,
        )
        total_charges = _round(_dec(buy.total) + _dec(sell.total))
        gross_pnl = _round((_dec(sell_price) - _dec(buy_price)) * _dec(quantity))
        net_pnl = _round(_dec(gross_pnl) - _dec(total_charges))
        breakeven = self.breakeven_price(
            product=product,
            quantity=quantity,
            buy_price=buy_price,
            buy_date=buy_date,
            sell_date=sell_date,
            exchange=exchange,
        )
        turnover = _dec(buy.turnover) + _dec(sell.turnover)

        return RoundTripCosts(
            buy=buy,
            sell=sell,
            total_charges=total_charges,
            gross_pnl=gross_pnl,
            net_pnl=net_pnl,
            breakeven_price=breakeven,
            breakeven_move_pct=round((breakeven - buy_price) / buy_price * 100, 4),
            charges_pct_of_turnover=(
                float(round(_dec(total_charges) / turnover * 100, 4)) if turnover else 0.0
            ),
            charges_pct_of_gross_pnl=(
                round(total_charges / gross_pnl * 100, 2) if gross_pnl > 0 else None
            ),
        )

    # -- internals ---------------------------------------------------------

    @staticmethod
    def _brokerage(cfg: dict[str, Any], turnover: Decimal) -> float:
        kind = cfg.get("type", "zero")
        rounding = cfg.get("round", "paisa")
        if kind == "zero":
            return 0.0
        if kind == "min_pct_or_flat":
            return _round(min(_dec(cfg["pct"]) * turnover, _dec(cfg["flat"])), rounding)
        if kind == "pct":
            return _round(_dec(cfg["pct"]) * turnover, rounding)
        if kind == "flat":
            return _round(_dec(cfg["flat"]), rounding)
        raise ChargeConfigError(f"Unknown brokerage type {kind!r}.")

    @staticmethod
    def _rate_charge(cfg: Optional[dict[str, Any]], side: Side, turnover: Decimal) -> float:
        """A charge levied on one or both sides — STT, stamp duty."""
        if not cfg:
            return 0.0
        return _round(turnover * _dec(cfg.get(side, 0)), cfg.get("round", "paisa"))

    @staticmethod
    def _per_exchange(
        cfg: Optional[dict[str, Any]], exchange: Exchange, turnover: Decimal
    ) -> float:
        if not cfg:
            return 0.0
        if exchange not in cfg:
            raise ChargeConfigError(f"No rate configured for exchange {exchange!r}.")
        return _round(turnover * _dec(cfg[exchange]), cfg.get("round", "paisa"))


@lru_cache(maxsize=1)
def default_book() -> ChargeBook:
    """The shipped rate card. Cached — the config is read-only at runtime."""
    return ChargeBook.from_file()


def charges_for_leg(**kwargs: Any) -> ChargeBreakdown:
    return default_book().charges_for_leg(**kwargs)


def round_trip(**kwargs: Any) -> RoundTripCosts:
    return default_book().round_trip(**kwargs)


def breakeven_price(**kwargs: Any) -> float:
    return default_book().breakeven_price(**kwargs)
