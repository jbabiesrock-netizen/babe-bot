import pandas as pd

from signal_engine import Signal, generate_signal, round_trip_cost_fraction
from notifier import format_signal_alert


def test_cost_estimate_uses_both_sides_and_slippage():
    assert round_trip_cost_fraction({"paper_fee_rate": .004, "paper_slippage_rate": .0005}) == .009


def test_signal_alert_says_sell_is_exit_not_short():
    signal = Signal("EXIT_LONG", "BTC/USD", "6h", 100.0, None, None,
                    pd.Timestamp("2026-01-01T00:00:00Z"), "exit rationale")
    text = format_signal_alert(signal)
    assert "exit or avoid a long" in text
    assert "no order was placed" in text.lower()
    assert "confidence" not in text.lower()


def test_engine_needs_long_ema_warmup_and_valid_market_frame():
    config = {"paper_fee_rate": .004, "paper_slippage_rate": .0005}
    assert generate_signal(pd.DataFrame(), "BTC/USD", "6h", config) is None
    frame = pd.DataFrame({"open": [100] * 219, "high": [101] * 219,
                          "low": [99] * 219, "close": [100] * 219,
                          "volume": [10] * 219})
    assert generate_signal(frame, "BTC/USD", "6h", config) is None
