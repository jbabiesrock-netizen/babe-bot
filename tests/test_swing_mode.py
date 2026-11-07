"""Tests for swing mode: slow signal candles, fast position monitoring."""

import asyncio
import json
import os
from datetime import timezone

import pandas as pd
import pytest

import main_trading_bot
from candlestick_patterns import timeframe_to_timedelta
from main_trading_bot import (
    SignalType,
    TradingSignal,
    TradingStrategy,
    ZenitramBot,
)

NOW = pd.Timestamp("2026-01-01T12:00:00Z")
REPO_CONFIG = os.path.join(os.path.dirname(__file__), "..", "config.json")


@pytest.fixture
def swing_bot(tmp_path, monkeypatch):
    monkeypatch.setattr(ZenitramBot, "initialize_exchange", lambda self: None)
    real = main_trading_bot.RiskManager

    def isolated(**kwargs):
        kwargs["trade_history_file"] = str(tmp_path / "trade_history.csv")
        kwargs["risk_state_file"] = str(tmp_path / "risk_state.json")
        kwargs["fee_rate"] = 0.0
        kwargs["slippage_rate"] = 0.0
        return real(**kwargs)

    monkeypatch.setattr(main_trading_bot, "RiskManager", isolated)
    bot = ZenitramBot()
    bot.timeframe = "6h"
    bot.monitor_timeframe = "1m"
    bot.config.update(
        timeframe="6h",
        monitor_timeframe="1m",
        paper_trading=True,
        paper_max_price_age_seconds=180,
        paper_max_signal_age_seconds=300,
        paper_max_entry_deviation_fraction=0.003,
    )
    monkeypatch.setattr(bot, "_paper_now", lambda: NOW)
    return bot


def one_minute_candles(close, low=None, high=None, minutes_ago=0.5):
    stamp = (NOW - pd.Timedelta(minutes=minutes_ago)).tz_convert(timezone.utc).tz_localize(None)
    return pd.DataFrame(
        {
            "open": [close],
            "high": [high if high is not None else close],
            "low": [low if low is not None else close],
            "close": [close],
        },
        index=pd.DatetimeIndex([stamp]),
    )


def make_signal(timestamp=NOW):
    return TradingSignal(
        symbol="BTC/USD",
        signal_type=SignalType.BUY,
        strategy=TradingStrategy.MA_CROSSOVER,
        confidence=0.9,
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        timestamp=timestamp.to_pydatetime(),
        reasoning="test",
    )


# ----------------------------------------------------------- timeframes

def test_timeframe_parsing():
    assert timeframe_to_timedelta("1m") == pd.Timedelta(minutes=1)
    assert timeframe_to_timedelta("6h") == pd.Timedelta(hours=6)
    assert timeframe_to_timedelta("1d") == pd.Timedelta(days=1)
    for bad in ("4", "h", "0m", "1w", "", "-1h"):
        with pytest.raises(ValueError):
            timeframe_to_timedelta(bad)


def test_unsupported_timeframe_is_rejected_at_startup(tmp_path, monkeypatch):
    class FakeExchange:
        timeframes = {"1m": "x", "1h": "x", "6h": "x", "1d": "x"}

    monkeypatch.setattr(ZenitramBot, "initialize_exchange", lambda self: FakeExchange())
    real = main_trading_bot.RiskManager
    monkeypatch.setattr(
        main_trading_bot, "RiskManager",
        lambda **kw: real(**{**kw,
                             "trade_history_file": str(tmp_path / "t.csv"),
                             "risk_state_file": str(tmp_path / "s.json")}),
    )
    config = json.load(open(REPO_CONFIG))
    config["timeframe"] = "4h"
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))

    with pytest.raises(ValueError, match="4h"):
        ZenitramBot(str(path))


def test_shipped_config_is_a_valid_swing_setup():
    config = json.load(open(REPO_CONFIG))
    assert config["timeframe"] in {"1h", "2h", "6h", "1d"}  # Coinbase has no 4h
    assert config["monitor_timeframe"] == "1m"
    assert config["min_reward_to_cost_ratio"] > 0
    assert config["strategies"]["scalping"]["enabled"] is False


def test_invalid_atr_multiplier_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(ZenitramBot, "initialize_exchange", lambda self: None)
    config = json.load(open(REPO_CONFIG))
    config["stop_atr_multiplier"] = 0
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError):
        ZenitramBot(str(path))


# ----------------------------------------------------------- monitoring feed

def test_execution_feed_depends_on_monitor_timeframe(swing_bot):
    assert swing_bot._execution_feed() is swing_bot.monitor_data
    swing_bot.monitor_timeframe = "6h"
    assert swing_bot._execution_feed() is swing_bot.price_data


def test_refresh_fetches_fine_candles_for_every_pair(swing_bot, monkeypatch):
    calls = []

    async def fake_fetch(symbol, limit=100, timeframe=None):
        calls.append((symbol, timeframe, limit))
        return None if symbol == "XRP/USD" else one_minute_candles(100)

    monkeypatch.setattr(swing_bot, "fetch_market_data", fake_fetch)
    asyncio.run(swing_bot.refresh_monitor_data())

    assert {c[0] for c in calls} == set(swing_bot.symbols)
    assert all(c[1] == "1m" for c in calls)
    assert swing_bot.monitor_data["XRP/USD"].empty  # failed fetch -> empty, no crash
    assert not swing_bot.monitor_data["BTC/USD"].empty


def test_entry_uses_the_fresh_fine_price_not_the_old_signal_candle(swing_bot):
    # The 6h candle opened 5 hours ago, far too old by the 180s price rule.
    swing_bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [100.0]},
        index=pd.DatetimeIndex([(NOW - pd.Timedelta(hours=5)).tz_localize(None)]),
    )
    swing_bot.monitor_data = {"BTC/USD": one_minute_candles(100.0)}

    swing_bot.execute_paper_signals([make_signal()])

    assert len(swing_bot.risk_manager.positions) == 1


def test_stale_fine_feed_blocks_entries(swing_bot):
    swing_bot.monitor_data = {"BTC/USD": one_minute_candles(100.0, minutes_ago=10)}

    swing_bot.execute_paper_signals([make_signal()])

    assert swing_bot.risk_manager.positions == []


def test_wick_on_the_fine_feed_triggers_the_stop(swing_bot):
    manager = swing_bot.risk_manager
    position = manager.open_position("BTC/USD", "buy", 100, 95, 110, "TEST")
    entry_utc = pd.Timestamp(position.entry_time.astimezone(timezone.utc)).tz_localize(None)

    # A one-minute candle that opened after the entry and wicked below the stop.
    swing_bot.monitor_data = {"BTC/USD": pd.DataFrame(
        {"open": [100.0], "high": [100.5], "low": [94.0], "close": [100.0]},
        index=pd.DatetimeIndex([entry_utc + pd.Timedelta(minutes=1)]),
    )}
    swing_bot._paper_now = lambda: entry_utc.tz_localize("UTC") + pd.Timedelta(minutes=1, seconds=30)

    swing_bot.execute_paper_signals([])

    assert position.status == "closed"
    assert position.realized_pnl < 0


def test_a_signal_is_only_acted_on_once(swing_bot):
    swing_bot.monitor_data = {"BTC/USD": one_minute_candles(100.0)}
    signal = make_signal()

    swing_bot.execute_paper_signals([signal])
    position = swing_bot.risk_manager.positions[0]
    swing_bot.risk_manager.close_position(position, 95, "Stop loss hit")
    swing_bot.execute_paper_signals([signal])  # same candle's signal again

    assert [p for p in swing_bot.risk_manager.positions if p.status == "open"] == []


def test_a_newer_signal_can_be_acted_on(swing_bot):
    swing_bot.monitor_data = {"BTC/USD": one_minute_candles(100.0)}
    swing_bot.execute_paper_signals([make_signal()])
    swing_bot.risk_manager.close_position(
        swing_bot.risk_manager.positions[0], 95, "Stop loss hit"
    )

    later = NOW + pd.Timedelta(seconds=30)
    swing_bot._paper_now = lambda: later
    swing_bot.monitor_data = {"BTC/USD": one_minute_candles(100.0, minutes_ago=0.1)}
    swing_bot.monitor_data["BTC/USD"].index = pd.DatetimeIndex(
        [(later - pd.Timedelta(seconds=6)).tz_localize(None)]
    )
    swing_bot.execute_paper_signals([make_signal(timestamp=later)])

    assert len([p for p in swing_bot.risk_manager.positions if p.status == "open"]) == 1


# ----------------------------------------------------------- stops and targets

def test_atr_multipliers_set_stop_and_target_distance(swing_bot):
    index = pd.date_range("2026-01-01", periods=30, freq="6h")
    swing_bot.price_data["BTC/USD"] = pd.DataFrame(
        {"high": 101.0, "low": 99.0, "close": 100.0}, index=index
    )  # every candle spans 2.0, so ATR is 2.0
    swing_bot.stop_atr_multiplier = 1.5
    swing_bot.target_atr_multiplier = 4.5

    signal = swing_bot.create_signal(
        "BTC/USD", SignalType.BUY, TradingStrategy.MA_CROSSOVER, 100.0, "test"
    )

    assert signal.stop_loss == pytest.approx(100 - 1.5 * 2.0)
    assert signal.take_profit == pytest.approx(100 + 4.5 * 2.0)
