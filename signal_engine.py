"""Small, explicit signal engine: 6-hour trend-filtered pullbacks, spot/long only."""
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
                    config: dict, diagnostics: Optional[list] = None) -> Optional[Signal]:
    """Evaluate the latest completed candle and return a long-only signal.

    BUY requires a bullish 50/200 EMA regime, a 20-EMA pullback/reclaim, RSI
    confirmation, valid ATR levels, and a target that clears the cost filter.
    Add a list as ``diagnostics`` to record otherwise-qualified cost rejects.
    """
    required = {"open", "high", "low", "close", "volume"}
    if not isinstance(df, pd.DataFrame) or not required.issubset(df.columns) or len(df) < 220:
        return None
    close, high, low = (df[c].astype(float) for c in ("close", "high", "low"))
    if (not np.isfinite(close.to_numpy()).all() or not np.isfinite(high.to_numpy()).all()
            or not np.isfinite(low.to_numpy()).all() or (close <= 0).any()):
        return None

    ema20 = _indicator(talib.EMA, close, timeperiod=20)
    ema50 = _indicator(talib.EMA, close, timeperiod=50)
    ema200 = _indicator(talib.EMA, close, timeperiod=200)
    rsi_period = int(config.get("rsi_period", 14))
    rsi = _indicator(talib.RSI, close, timeperiod=rsi_period)
    atr = pd.Series(talib.ATR(high.to_numpy(), low.to_numpy(), close.to_numpy(), timeperiod=14), index=df.index)

    i = len(df) - 1
    values = (ema20.iloc[i], ema50.iloc[i], ema200.iloc[i], rsi.iloc[i], atr.iloc[i],
              ema20.iloc[i - 1], close.iloc[i - 1])
    if not all(np.isfinite(v) for v in values):
        return None
    price = float(close.iloc[i])
    stamp = pd.Timestamp(df.index[i])
    stamp = stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")

    # This is an exit/avoid-long alert, never an instruction to short.
    exit_rsi = float(config.get("rsi_exit_max", 45))
    if price < ema20.iloc[i] and rsi.iloc[i] < exit_rsi:
        return Signal("EXIT_LONG", symbol, timeframe, price, None, None, stamp,
                      f"Close is below EMA20 and RSI({rsi_period}) is {rsi.iloc[i]:.1f}; exit or avoid a spot long.")

    if not (price > ema200.iloc[i] and ema50.iloc[i] > ema200.iloc[i]):
        return None
    if not (float(config.get("rsi_entry_min", 50)) < rsi.iloc[i] < float(config.get("rsi_entry_max", 70))):
        return None

    # Pullback candle wick must test a bounded zone around EMA20; requiring a
    # prior close below/on EMA20 and current close back above defines reclaim.
    lookback = max(1, int(config.get("pullback_lookback", 3)))
    tolerance = float(config.get("pullback_tolerance_fraction", 0.01))
    start = max(0, i - lookback + 1)
    ema_slice = ema20.iloc[start:i + 1]
    low_slice = low.iloc[start:i + 1]
    touched_zone = ((low_slice <= ema_slice * (1 + tolerance)) &
                    (low_slice >= ema_slice * (1 - tolerance))).any()
    reclaimed = price > ema20.iloc[i] and close.iloc[i - 1] <= ema20.iloc[i - 1]
    if not (touched_zone and reclaimed):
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
    ratio = reward_fraction / cost if cost > 0 else float("inf")
    if ratio < min_ratio:
        if diagnostics is not None:
            diagnostics.append({"symbol": symbol, "reason": "reward_to_cost", "ratio": ratio})
        return None
    return Signal("BUY", symbol, timeframe, price, stop, target, stamp,
                  f"Bull trend (close > EMA200; EMA50 > EMA200); EMA20 pullback reclaimed; RSI({rsi_period})={rsi.iloc[i]:.1f}; estimated reward/cost {ratio:.1f}x.")
