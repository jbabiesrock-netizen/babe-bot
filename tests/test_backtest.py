"""Tests for backtest.py: cost maths must match the live paper-trading engine."""

import pandas as pd
import pytest

import backtest
from main_trading_bot import SignalType, TradingSignal, TradingStrategy
from risk_management import RiskManager

TAKER, MAKER, SLIP = 0.009, 0.005, 0.0003


def candles(rows):
    """rows: list of (open, high, low, close), one per hour."""
    index = pd.date_range("2026-01-01", periods=len(rows), freq="1h")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index).assign(volume=1.0)


def one_shot_signal(at_close_index, side=SignalType.BUY, stop=95.0, target=110.0):
    """A signal_fn that fires once, when the window ends at the given row."""
    fired = {"done": False}

    def fn(window, symbol):
        if fired["done"] or len(window) != at_close_index + 1:
            return []
        fired["done"] = True
        return [TradingSignal(
            symbol=symbol, signal_type=side, strategy=TradingStrategy.MEAN_REVERSION,
            confidence=0.8, entry_price=float(window["close"].iloc[-1]),
            stop_loss=stop, take_profit=target,
            timestamp=pd.Timestamp.now(tz="UTC").to_pydatetime(), reasoning="t",
        )]

    return fn


def run_sim(rows, **kwargs):
    df = candles(rows)
    return backtest.simulate(
        df, "BTC/USD", one_shot_signal(4, **kwargs),
        fee_rate=TAKER, maker_fee_rate=MAKER, slippage_rate=SLIP, window=5,
    )


FLAT = [(100, 100, 100, 100)] * 5


def paper_engine(tmp_path):
    return RiskManager(
        initial_balance=10_000,
        trade_history_file=str(tmp_path / "t.csv"),
        risk_state_file=str(tmp_path / "s.json"),
        fee_rate=TAKER, maker_fee_rate=MAKER, slippage_rate=SLIP,
    )


def test_take_profit_trade_matches_the_paper_engine_exactly(tmp_path):
    trades = run_sim(FLAT + [(100, 111, 99, 108)])
    assert len(trades) == 1 and trades[0]["reason"] == "Take profit hit"

    engine = paper_engine(tmp_path)
    position = engine.open_position("BTC/USD", "buy", 100, 95, 110, "t")
    engine.close_position(position, 110, "Take profit hit")

    assert trades[0]["net"] == pytest.approx(position.realized_pnl)
    assert trades[0]["fees"] == pytest.approx(position.fees)
    assert trades[0]["gross"] == pytest.approx(position.gross_pnl)


def test_stop_loss_trade_matches_the_paper_engine_exactly(tmp_path):
    trades = run_sim(FLAT + [(100, 101, 94, 96)])
    assert trades[0]["reason"] == "Stop loss hit"

    engine = paper_engine(tmp_path)
    position = engine.open_position("BTC/USD", "buy", 100, 95, 110, "t")
    engine.close_position(position, 95, "Stop loss hit")

    assert trades[0]["net"] == pytest.approx(position.realized_pnl)


def test_short_trade_matches_the_paper_engine(tmp_path):
    trades = run_sim(FLAT + [(100, 101, 89, 92)], side=SignalType.SELL, stop=105.0, target=90.0)
    assert trades[0]["reason"] == "Take profit hit"

    engine = paper_engine(tmp_path)
    position = engine.open_position("BTC/USD", "sell", 100, 105, 90, "t")
    engine.close_position(position, 90, "Take profit hit")

    assert trades[0]["net"] == pytest.approx(position.realized_pnl)


def test_a_candle_touching_both_levels_counts_as_a_stop():
    trades = run_sim(FLAT + [(100, 111, 94, 100)])
    assert trades[0]["reason"] == "Stop loss hit"


def test_entry_is_the_next_candles_open_not_the_signal_close():
    rows = FLAT[:4] + [(100, 100, 100, 100), (101, 111, 100, 108)]  # signal close 100, next open 101
    trades = run_sim(rows)
    assert trades[0]["entry"] == pytest.approx(101 * (1 + SLIP))
    assert trades[0]["opened"] == candles(rows).index[5]


def test_trade_is_skipped_when_the_open_already_jumped_past_the_stop():
    assert run_sim(FLAT + [(94, 95, 93, 94)]) == []


def test_open_trade_is_closed_at_the_end_of_the_data():
    trades = run_sim(FLAT + [(100, 102, 99, 101), (101, 103, 100, 102)])
    assert trades[0]["reason"] == "End of data"
    assert trades[0]["closed"] == candles(FLAT + [(0, 0, 0, 0)] * 2).index[-1]


def test_position_size_is_capped_at_ten_percent_of_balance():
    trades = run_sim(FLAT + [(100, 111, 99, 108)])
    assert trades[0]["notional"] == pytest.approx(1000.0)


def test_summary_numbers():
    trades = [
        {"closed": pd.Timestamp("2026-01-01"), "net": 10.0, "gross": 12.0, "fees": 2.0},
        {"closed": pd.Timestamp("2026-01-02"), "net": -4.0, "gross": -2.0, "fees": 2.0},
        {"closed": pd.Timestamp("2026-01-03"), "net": -4.0, "gross": -2.0, "fees": 2.0},
    ]
    s = backtest.summarize(trades)
    assert s["trades"] == 3
    assert s["net"] == pytest.approx(2.0)
    assert s["win_rate"] == pytest.approx(100 / 3)
    assert s["profit_factor"] == pytest.approx(10 / 8)
    assert s["max_drawdown"] == pytest.approx(8.0)
    assert backtest.summarize([])["trades"] == 0


def test_history_download_pages_through_results_and_removes_duplicates():
    step = 3_600_000
    start = 1_700_000_000_000

    class FakeExchange:
        def __init__(self):
            self.calls = 0

        def milliseconds(self):
            return start + 700 * step

        def fetch_ohlcv(self, symbol, timeframe, since=None, limit=None):
            self.calls += 1
            first = max(since, start)
            stamps = [first + k * step for k in range(limit)
                      if first + k * step <= start + 650 * step]
            return [[t, 1, 2, 0.5, 1.5, 10] for t in stamps]

    exchange = FakeExchange()
    df = backtest.fetch_history(exchange, "BTC/USD", "1h", days=1000, pause=0)

    assert len(df) == 651
    assert df.index.is_monotonic_increasing and df.index.is_unique
    assert exchange.calls >= 3  # needed several pages of at most 300


def test_command_line_runs_end_to_end_on_cached_history(tmp_path, monkeypatch, capsys):
    """Strategies, filtering and reporting all wire together (no network)."""
    import os
    import numpy as np

    repo_config = os.path.join(os.path.dirname(__file__), "..", "config.json")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "backtest_data").mkdir()

    rng = np.random.default_rng(3)
    n = 450
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.012, n)))
    opens = np.r_[100, close[:-1]]
    wick = np.abs(rng.normal(0, 0.008, n)) * close
    frame = pd.DataFrame({
        "open": opens,
        "high": np.maximum(opens, close) + wick,
        "low": np.minimum(opens, close) - wick,
        "close": close,
        "volume": rng.lognormal(3, 0.6, n),
    }, index=pd.date_range("2025-01-01", periods=n, freq="6h"))
    frame.index.name = "timestamp"
    frame.to_csv(tmp_path / "backtest_data" / "BTC-USD_6h_720d.csv")

    code = backtest.main(["--config", repo_config, "--symbols", "BTC/USD", "--timeframes", "6h"])

    out = capsys.readouterr().out
    assert code == 0
    assert "6h candles" in out and "NET" in out and "trades" in out
