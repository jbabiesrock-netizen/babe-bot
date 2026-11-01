"""Candlestick pattern detection.

Detectors observe completed candles supplied by the caller.
They do not create trading signals or execute trades.
"""

from dataclasses import dataclass
from typing import Optional

import pandas as pd


@dataclass(frozen=True)
class PatternObservation:
    """A detected candlestick pattern and its plain-English explanation."""

    pattern: str
    direction: str
    timestamp: Optional[str]
    explanation: str


def detect_dragonfly_doji(
    candle: pd.Series,
    body_max_ratio: float = 0.10,
    lower_shadow_min_ratio: float = 0.60,
    upper_shadow_max_ratio: float = 0.10,
) -> Optional[PatternObservation]:
    """Detect a Dragonfly Doji in one completed OHLC candle.

    The body must be small relative to the full candle range, sit near
    the high, and have a long lower shadow with little upper shadow.
    Returns None when the candle does not match.
    """

    required = ("open", "high", "low", "close")
    if any(name not in candle.index for name in required):
        raise ValueError("Candle must contain open, high, low, and close.")

    try:
        open_price, high, low, close = (
            float(candle[name]) for name in required
        )
    except (TypeError, ValueError):
        return None

    prices = (open_price, high, low, close)
    if not all(pd.notna(price) for price in prices):
        return None

    if low <= 0 or high <= 0 or high < low:
        return None

    candle_range = high - low
    if candle_range <= 0:
        return None

    if not (
        0 <= body_max_ratio <= 1
        and 0 <= lower_shadow_min_ratio <= 1
        and 0 <= upper_shadow_max_ratio <= 1
    ):
        raise ValueError("Pattern thresholds must be between 0 and 1.")

    if not (low <= open_price <= high and low <= close <= high):
        return None

    body = abs(close - open_price)
    upper_shadow = high - max(open_price, close)
    lower_shadow = min(open_price, close) - low

    if body / candle_range > body_max_ratio:
        return None

    if lower_shadow / candle_range < lower_shadow_min_ratio:
        return None

    if upper_shadow / candle_range > upper_shadow_max_ratio:
        return None

    timestamp = str(candle.name) if candle.name is not None else None

    return PatternObservation(
        pattern="Dragonfly Doji",
        direction="potentially_bullish",
        timestamp=timestamp,
        explanation=(
            "Price moved lower during the candle, but buyers pushed it "
            "back near the opening price. This can suggest buying pressure, "
            "but it needs confirmation from later price action."
        ),
    )


def get_completed_candles(
    df: pd.DataFrame,
    timeframe: str,
    now: Optional[pd.Timestamp] = None,
) -> pd.DataFrame:
    """Return only candles whose full timeframe has elapsed.

    Naive candle timestamps are interpreted as UTC, matching
    Coinbase OHLCV timestamps.
    """
    import re

    match = re.fullmatch(r"(\d+)(m|h|d)", timeframe)
    if not match:
        raise ValueError(f"Unsupported candle timeframe: {timeframe}")

    amount, unit = int(match.group(1)), match.group(2)
    unit_map = {"m": "minutes", "h": "hours", "d": "days"}
    duration = pd.Timedelta(**{unit_map[unit]: amount})

    if not isinstance(df.index, pd.DatetimeIndex):
        raise ValueError("Candle data must have a DatetimeIndex.")

    if now is None:
        now = pd.Timestamp.now(tz="UTC")
    else:
        now = pd.Timestamp(now)
        if now.tzinfo is None:
            now = now.tz_localize("UTC")
        else:
            now = now.tz_convert("UTC")

    candle_times = df.index
    if candle_times.tz is None:
        candle_times = candle_times.tz_localize("UTC")
    else:
        candle_times = candle_times.tz_convert("UTC")

    completed_mask = candle_times + duration <= now
    return df.loc[completed_mask].copy()


def get_completed_candles(
    df: pd.DataFrame,
    timeframe: str,
    now: Optional[pd.Timestamp] = None,
) -> pd.DataFrame:
    """Return only candles whose full timeframe has elapsed.

    Naive candle timestamps are interpreted as UTC, matching
    Coinbase OHLCV timestamps.
    """
    import re

    match = re.fullmatch(r"(\d+)(m|h|d)", timeframe)
    if not match:
        raise ValueError(f"Unsupported candle timeframe: {timeframe}")

    amount, unit = int(match.group(1)), match.group(2)
    unit_map = {"m": "minutes", "h": "hours", "d": "days"}
    duration = pd.Timedelta(**{unit_map[unit]: amount})

    if not isinstance(df.index, pd.DatetimeIndex):
        raise ValueError("Candle data must have a DatetimeIndex.")

    if now is None:
        now = pd.Timestamp.now(tz="UTC")
    else:
        now = pd.Timestamp(now)
        if now.tzinfo is None:
            now = now.tz_localize("UTC")
        else:
            now = now.tz_convert("UTC")

    candle_times = df.index
    if candle_times.tz is None:
        candle_times = candle_times.tz_localize("UTC")
    else:
        candle_times = candle_times.tz_convert("UTC")

    completed_mask = candle_times + duration <= now
    return df.loc[completed_mask].copy()
