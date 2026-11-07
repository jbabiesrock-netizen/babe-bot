import pandas as pd

from signal_engine import Signal, generate_signal, round_trip_cost_fraction
from signal_backtest import pair_report
from notifier import format_signal_alert


def test_kraken_cost_estimate_uses_taker_fee_both_sides_and_slippage():
    # Kraken Pro base-tier assumptions; users should replace with their own tier.
    assert round_trip_cost_fraction({"paper_fee_rate": .008, "paper_slippage_rate": .0005}) == .017


def test_buy_alert_is_compact_and_does_not_claim_probability():
    signal = Signal("BUY", "BTC/USD", "6h", 100.0, 95.0, 110.0,
                    pd.Timestamp("2026-01-01T00:00:00Z"), "EMA20 reclaim")
    text = format_signal_alert(signal)
    assert "BUY · BTC/USD · 6h" in text
    assert "Entry 100.0000 | SL 95.0000 | TP 110.0000" in text
    assert "confidence" not in text.lower()
    assert "signal only" in text


def test_sell_alert_is_explicitly_not_short_entry():
    signal = Signal("EXIT_LONG", "BTC/USD", "6h", 100.0, None, None,
                    pd.Timestamp("2026-01-01T00:00:00Z"), "exit rationale")
    text = format_signal_alert(signal)
    assert "Exit / avoid a long" in text
    assert "not a short entry" in text


def test_pair_report_includes_metrics_and_cost_filter():
    trades = [{"symbol": "BTC/USD", "closed": pd.Timestamp("2026-01-02Z"),
               "net": 20.0, "r_multiple": 1.0}]
    report = pair_report(trades, {"BTC/USD": {"candidates": 2, "rejected": 1},
                                  "ETH/USD": {"candidates": 0, "rejected": 0}})
    btc = report.set_index("pair").loc["BTC/USD"]
    assert btc["trades"] == 1
    assert btc["win_rate_pct"] == 100
    assert btc["avg_R"] == 1
    assert btc["cost_rejected_pct"] == 50
    assert report.set_index("pair").loc["ETH/USD", "trades"] == 0


def test_engine_needs_long_ema_warmup_and_valid_market_frame():
    config = {"paper_fee_rate": .008, "paper_slippage_rate": .0005}
    assert generate_signal(pd.DataFrame(), "BTC/USD", "6h", config) is None
    frame = pd.DataFrame({"open": [100] * 219, "high": [101] * 219,
                          "low": [99] * 219, "close": [100] * 219,
                          "volume": [10] * 219})
    assert generate_signal(frame, "BTC/USD", "6h", config) is None
