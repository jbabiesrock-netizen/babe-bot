"""Small, explicit signal engine: trend-filtered pullbacks, spot/long only."""
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd
import talib


@dataclass(frozen=True)
class Signal:
    action: str  # BUY or EXIT_LONG; never a short-entry instruction
    symbol: str
    timeframe: str
    entry_price: float
    stop_loss: Optional[float]
    take_profit: Optional[float]
    timestamp: pd.Timestamp
    rationale: str
    strategy: str = "TREND_PULLBACK"


def _indicator(fn, values, **kwargs):
    return pd.Series(fn(values.to_numpy(dtype=float), **kwargs), index=values.index)


def round_trip_cost_fraction(config: dict) -> float:
    """Conservative round-trip estimate: taker fee both sides + two slips."""
    return 2 * float(config["paper_fee_rate"]) + 2 * float(config["paper_slippage_rate"])


def generate_signal(df: pd.DataFrame, symbol: str, timeframe: str,
                    config: dict) -> Optional[Signal]:
    """Evaluate the latest fully completed candle; return one actionable event.

    BUY requires a bullish 50/200 EMA regime, a recent pullback to EMA20,
    recovery above EMA20, RSI confirmation, valid ATR levels, and a target
    large enough to pass the configured cost filter. SELL is only EXIT_LONG.
    """
    required = {"open", "high", "low", "close", "volume"}
    if not isinstance(df, pd.DataFrame) or not required.issubset(df.columns):
        return None
    if len(df) < 220:
        return None
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    if not np.isfinite(close.to_numpy()).all() or (close <= 0).any():
        return None

    ema20 = _indicator(talib.EMA, close, timeperiod=20)
    ema50 = _indicator(talib.EMA, close, timeperiod=50)
    ema200 = _indicator(talib.EMA, close, timeperiod=200)
    rsi = _indicator(talib.RSI, close, timeperiod=int(config.get("rsi_period", 14)))
    atr = pd.Series(talib.ATR(high.to_numpy(), low.to_numpy(), close.to_numpy(), timeperiod=14), index=df.index)

    i = len(df) - 1
    values = (ema20.iloc[i], ema50.iloc[i], ema200.iloc[i], rsi.iloc[i], atr.iloc[i])
    prev_values = (ema20.iloc[i - 1], close.iloc[i - 1])
    if not all(np.isfinite(v) for v in values + prev_values):
        return None
    price = float(close.iloc[i])
    stamp = pd.Timestamp(df.index[i])
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    else:
        stamp = stamp.tz_convert("UTC")

    # Exit/avoid long only. It never means opening a short.
    exit_rsi = float(config.get("rsi_exit_max", 45))
    if price < ema20.iloc[i] and rsi.iloc[i] < exit_rsi:
        return Signal("EXIT_LONG", symbol, timeframe, price, None, None, stamp,
                      f"Close {price:.6g} is below EMA20 and RSI({config.get('rsi_period', 14)}) is {rsi.iloc[i]:.1f}; exit/avoid a spot long.")

    if not (price > ema200.iloc[i] and ema50.iloc[i] > ema200.iloc[i]):
        return None
    if not (float(config.get("rsi_entry_min", 50)) < rsi.iloc[i] < float(config.get("rsi_entry_max", 70))):
        return None
    # A recent candle low must have tested the 20 EMA zone. The newest close
    # must recover above it; prior close was at/below its own EMA20.
    lookback = max(1, int(config.get("pullback_lookback", 3)))
    tolerance = float(config.get("pullback_tolerance_fraction", 0.005))
    start = max(0, i - lookback + 1)
    touched = bool((low.iloc[start:i + 1] <= ema20.iloc[start:i + 1] * (1 + tolerance)).any())
    recovered = price > ema20.iloc[i] and prev_values[1] <= prev_values[0]
    if not (touched and recovered):
        return None

    stop_mult = float(config.get("stop_atr_multiplier", 1.5))
    target_mult = float(config.get("target_atr_multiplier", 3.0))
    stop = price - stop_mult * float(atr.iloc[i])
    target = price + target_mult * float(atr.iloc[i])
    if stop <= 0 or not stop < price < target:
        return None
    cost = round_trip_cost_fraction(config)
    reward_fraction = (target - price) / price
    min_ratio = float(config.get("min_reward_to_cost_ratio", 2.0))
    if cost > 0 and reward_fraction / cost < min_ratio:
        return None
    return Signal("BUY", symbol, timeframe, price, stop, target, stamp,
                  f"Bull trend: close above EMA200 and EMA50 above EMA200. Recent EMA20 pullback recovered; RSI({config.get('rsi_period', 14)})={rsi.iloc[i]:.1f}. Stop {stop_mult:g} ATR; target {target_mult:g} ATR; estimated reward/cost {reward_fraction / cost:.1f}x.")
