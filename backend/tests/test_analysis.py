import math
from datetime import date, timedelta

import pytest

from app.analysis import BEARISH, BULLISH, NEUTRAL, analyse, build_indicators, summarize
from app.market_data import Bar
from app.models import Signal


def series(closes: list[float], start: date = date(2025, 1, 1), volume: float = 1000.0) -> list[Bar]:
    return [
        Bar(
            date=start + timedelta(days=i),
            open=c,
            high=c * 1.01,
            low=c * 0.99,
            close=c,
            volume=volume,
        )
        for i, c in enumerate(closes)
    ]


def rising(n: int = 260) -> list[Bar]:
    return series([100.0 + i * 0.5 for i in range(n)])


def falling(n: int = 260) -> list[Bar]:
    return series([300.0 - i * 0.5 for i in range(n)])


def signal_named(signals: list[Signal], name: str) -> Signal:
    return next(s for s in signals if s.name == name)


def test_indicator_series_align_with_bars():
    bars = rising(120)
    indicators = build_indicators(bars)

    for name in ("sma_50", "sma_200", "ema_20", "rsi_14", "macd", "bb_upper", "atr_14"):
        assert len(getattr(indicators, name)) == len(bars), name


def test_analysis_reports_period_high_low_and_change():
    bars = series([100.0, 110.0, 105.0])
    result = analyse("TEST.NS", bars)

    assert result.last_close == 105.0
    assert result.period_high == pytest.approx(111.1)  # 110 * 1.01
    assert result.period_low == pytest.approx(99.0)  # 100 * 0.99
    assert result.change_pct == pytest.approx(-4.55, abs=0.01)
    assert result.as_of == bars[-1].date


def test_uptrend_reads_bullish_on_trend_signals():
    result = analyse("UP.NS", rising())
    trend = signal_named(result.signals, "Trend vs 50-day")
    cross = signal_named(result.signals, "50/200 crossover")

    assert trend.direction == BULLISH
    assert cross.direction == BULLISH


def test_downtrend_reads_bearish_on_trend_signals():
    result = analyse("DOWN.NS", falling())
    assert signal_named(result.signals, "Trend vs 50-day").direction == BEARISH
    assert signal_named(result.signals, "50/200 crossover").direction == BEARISH


def test_short_history_degrades_to_neutral_rather_than_failing():
    result = analyse("SHORT.NS", series([100.0, 101.0, 102.0]))

    cross = signal_named(result.signals, "50/200 crossover")
    assert cross.direction == NEUTRAL
    assert "history" in cross.detail.lower()


def test_every_signal_carries_a_traceable_detail():
    result = analyse("UP.NS", rising())
    for signal in result.signals:
        assert signal.detail.strip(), f"{signal.name} has no detail"
        assert signal.direction in (BULLISH, BEARISH, NEUTRAL)


def test_summary_names_disagreement_when_signals_split():
    signals = [
        Signal(name="a", direction=BULLISH, detail="x"),
        Signal(name="b", direction=BEARISH, detail="y"),
        Signal(name="c", direction=NEUTRAL, detail="z"),
    ]
    summary = summarize(signals)

    assert (summary.bullish, summary.bearish, summary.neutral) == (1, 1, 1)
    assert "disagree" in summary.note.lower()


def test_summary_reports_agreement_when_one_sided():
    signals = [Signal(name="a", direction=BULLISH, detail="x")] * 3
    assert "agree" in summarize(signals).note.lower()


def test_summary_never_emits_a_buy_or_sell_verdict():
    # The engine deliberately stops at describing the split; a recommendation
    # would be both unexplainable and a compliance problem.
    for signals in (
        [Signal(name="a", direction=BULLISH, detail="x")] * 4,
        [Signal(name="a", direction=BEARISH, detail="x")] * 4,
    ):
        note = summarize(signals).note.lower()
        assert "buy" not in note
        assert "sell" not in note


def test_volume_spike_confirms_the_direction_of_the_bar():
    bars = series([100.0] * 30)
    spike = bars[-1]
    bars[-1] = Bar(
        date=spike.date, open=100.0, high=105.0, low=99.0, close=104.0, volume=spike.volume * 5
    )
    result = analyse("VOL.NS", bars)
    volume = signal_named(result.signals, "Volume")

    assert volume.direction == BULLISH
    assert volume.value == pytest.approx(5.0, abs=0.1)


def test_analysis_rejects_empty_history():
    with pytest.raises(ValueError):
        analyse("NOTHING.NS", [])


def test_serialised_values_contain_no_nan():
    # NaN is not valid JSON — a leaked NaN breaks the frontend, not the API.
    result = analyse("UP.NS", rising(120))
    payload = result.model_dump()

    def check(value, path="root"):
        if isinstance(value, float):
            assert not math.isnan(value), f"NaN at {path}"
        elif isinstance(value, dict):
            for k, v in value.items():
                check(v, f"{path}.{k}")
        elif isinstance(value, list):
            for i, v in enumerate(value):
                check(v, f"{path}[{i}]")

    check(payload)
