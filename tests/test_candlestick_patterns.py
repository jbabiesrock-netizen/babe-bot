import pandas as pd
import pytest

from candlestick_patterns import detect_dragonfly_doji


def test_detects_dragonfly_doji():
    candle = pd.Series(
        {"open": 100.0, "high": 100.2, "low": 95.0, "close": 100.1},
        name="2026-10-31 12:00:00",
    )

    result = detect_dragonfly_doji(candle)

    assert result is not None
    assert result.pattern == "Dragonfly Doji"
    assert result.direction == "potentially_bullish"
    assert result.timestamp == "2026-10-31 12:00:00"
    assert "confirmation" in result.explanation


def test_rejects_candle_with_large_body():
    candle = pd.Series(
        {"open": 98.0, "high": 100.0, "low": 90.0, "close": 100.0}
    )

    assert detect_dragonfly_doji(candle) is None


def test_rejects_candle_with_large_upper_shadow():
    candle = pd.Series(
        {"open": 99.0, "high": 102.0, "low": 90.0, "close": 99.1}
    )

    assert detect_dragonfly_doji(candle) is None


def test_rejects_invalid_ohlc_prices():
    candle = pd.Series(
        {"open": 105.0, "high": 100.0, "low": 90.0, "close": 99.0}
    )

    assert detect_dragonfly_doji(candle) is None


def test_requires_all_ohlc_fields():
    candle = pd.Series({"open": 100.0, "high": 101.0, "low": 95.0})

    with pytest.raises(ValueError, match="open, high, low, and close"):
        detect_dragonfly_doji(candle)


from candlestick_patterns import get_completed_candles


def test_completed_candles_excludes_still_forming_candle():
    times = pd.to_datetime([
        "2026-10-31 12:00:00",
        "2026-10-31 12:01:00",
        "2026-10-31 12:02:00",
    ])
    df = pd.DataFrame({"close": [100, 101, 102]}, index=times)

    result = get_completed_candles(
        df, "1m", now=pd.Timestamp("2026-10-31 12:02:59", tz="UTC")
    )

    assert result["close"].tolist() == [100, 101]


def test_candle_closing_exactly_now_is_included():
    times = pd.to_datetime(["2026-10-31 12:00:00"])
    df = pd.DataFrame({"close": [100]}, index=times)

    result = get_completed_candles(
        df, "1m", now=pd.Timestamp("2026-10-31 12:01:00", tz="UTC")
    )

    assert len(result) == 1


def test_original_dataframe_is_not_modified():
    times = pd.to_datetime([
        "2026-10-31 12:00:00",
        "2026-10-31 12:01:00",
    ])
    df = pd.DataFrame({"close": [100, 101]}, index=times)
    original_length = len(df)

    result = get_completed_candles(
        df, "1m", now=pd.Timestamp("2026-10-31 12:01:30", tz="UTC")
    )

    assert len(df) == original_length
    assert len(result) == 1


def test_unsupported_timeframe_raises_error():
    df = pd.DataFrame(
        {"close": [100]},
        index=pd.to_datetime(["2026-10-31 12:00:00"]),
    )

    with pytest.raises(ValueError, match="Unsupported candle timeframe"):
        get_completed_candles(df, "1x")
