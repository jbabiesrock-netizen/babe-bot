import pandas as pd
import pytest

import main_trading_bot

from main_trading_bot import (
    ZenitramBot,
    SignalType,
    TradingSignal,
    TradingStrategy,
)


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ZenitramBot,
        "initialize_exchange",
        lambda self: None,
    )

    # Override production-root paths before RiskManager loads persisted state.
    # This keeps tests isolated from the user's real paper account.
    real_risk_manager = main_trading_bot.RiskManager

    def isolated_risk_manager(**kwargs):
        kwargs["trade_history_file"] = str(tmp_path / "trade_history.csv")
        kwargs["risk_state_file"] = str(tmp_path / "risk_state.json")
        # These older tests check exact profit-and-loss numbers, so they run
        # without trading costs. Cost behaviour is tested in test_trading_costs.py.
        kwargs["fee_rate"] = 0.0
        kwargs["slippage_rate"] = 0.0
        return real_risk_manager(**kwargs)

    monkeypatch.setattr(
        main_trading_bot, "RiskManager", isolated_risk_manager
    )

    instance = ZenitramBot()
    instance.config["paper_trading"] = True
    # Pin the 1-minute behaviour these tests were written for, so they do not
    # depend on whatever is in the repo's config.json.
    instance.timeframe = instance.monitor_timeframe = "1m"
    instance.config.update(
        timeframe="1m",
        monitor_timeframe="1m",
        paper_max_signal_age_seconds=180,
        paper_max_entry_deviation_fraction=0.005,
        min_reward_to_cost_ratio=0,
    )
    assert instance.risk_manager.risk_state_file == str(
        tmp_path / "risk_state.json"
    )
    assert instance.risk_manager.trade_history_file == str(
        tmp_path / "trade_history.csv"
    )
    assert instance.risk_manager.positions == []
    return instance

def make_signal(signal_type=SignalType.BUY, timestamp=None):
    if signal_type == SignalType.BUY:
        entry, stop, target = 100, 95, 110
    else:
        entry, stop, target = 100, 105, 90

    return TradingSignal(
        symbol="BTC/USD",
        signal_type=signal_type,
        strategy=TradingStrategy.MA_CROSSOVER,
        confidence=0.9,
        entry_price=entry,
        stop_loss=stop,
        take_profit=target,
        timestamp=(
            pd.Timestamp.now(tz="UTC").to_pydatetime()
            if timestamp is None
            else timestamp
        ),
        reasoning="Paper execution test",
    )


def test_buy_signal_opens_paper_position(bot, monkeypatch):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180
    bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [100.0]},
        index=pd.DatetimeIndex([now - pd.Timedelta(seconds=30)]),
    )

    bot.execute_paper_signals([make_signal(SignalType.BUY, timestamp=now.to_pydatetime())])

    assert len(bot.risk_manager.positions) == 1
    position = bot.risk_manager.positions[0]
    assert position.symbol == "BTC/USD"
    assert position.side == "buy"
    assert position.status == "open"


def test_sell_signal_opens_paper_position(bot, monkeypatch):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180
    bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [100.0]},
        index=pd.DatetimeIndex([now - pd.Timedelta(seconds=30)]),
    )

    bot.execute_paper_signals([make_signal(SignalType.SELL, timestamp=now.to_pydatetime())])

    assert len(bot.risk_manager.positions) == 1
    assert bot.risk_manager.positions[0].side == "sell"


def test_paper_execution_blocked_when_disabled(bot):
    bot.config["paper_trading"] = False

    bot.execute_paper_signals([make_signal()])

    assert len(bot.risk_manager.positions) == 0


def test_empty_signals_do_not_open_positions(bot):
    bot.execute_paper_signals([])

    assert len(bot.risk_manager.positions) == 0
def test_rejected_conflicting_signal_preserves_existing_signal(bot,
monkeypatch):
    buy_signal = make_signal(SignalType.BUY)
    sell_signal = make_signal(SignalType.SELL)
    sell_signal.confidence = 0.95

    def mock_can_open_position(symbol, side):
        if side == "buy":
            return True, "Allowed"
        return False, "Rejected for test"

    monkeypatch.setattr(
        bot.risk_manager,
        "can_open_position",
        mock_can_open_position,
    )

    filtered = bot.filter_signals([buy_signal, sell_signal])

    assert len(filtered) == 1
    assert filtered[0].signal_type == SignalType.BUY


def test_failed_refresh_does_not_execute_against_cached_price(bot, monkeypatch):
    import asyncio

    position = bot.risk_manager.open_position(
        "BTC/USD", "buy", 100, 95, 110
    )
    assert position is not None

    bot.price_data["BTC/USD"] = pd.DataFrame({"close": [94.0]})

    async def failed_fetch(symbol, limit=100):
        return None

    monkeypatch.setattr(bot, "fetch_market_data", failed_fetch)

    signals = asyncio.run(bot.analyze_symbol("BTC/USD"))
    assert signals == []

    bot.execute_paper_signals(signals)

    assert position.status == "open", (
        "A failed refresh allowed an old cached price to close the position"
    )
    assert position.unrealized_pnl == pytest.approx(0)
    assert bot.risk_manager.total_trades == 0


def test_missing_open_position_price_blocks_new_entries(bot, monkeypatch):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)

    manager = bot.risk_manager
    btc = manager.open_position("BTC/USD", "buy", 100, 95, 110)
    eth = manager.open_position("ETH/USD", "buy", 100, 95, 110)
    assert btc is not None
    assert eth is not None

    bot.price_data["BTC/USD"] = pd.DataFrame()
    fresh_index = pd.DatetimeIndex([now - pd.Timedelta(seconds=30)])
    bot.price_data["ETH/USD"] = pd.DataFrame(
        {"close": [101.0]}, index=fresh_index
    )
    bot.price_data["SOL/USD"] = pd.DataFrame(
        {"close": [100.0]}, index=fresh_index
    )

    signal = make_signal(timestamp=now.to_pydatetime())
    signal.symbol = "SOL/USD"

    bot.execute_paper_signals([signal])

    assert eth.unrealized_pnl == pytest.approx((101.0 - eth.entry_price) * eth.size)
    assert btc.status == "open"
    assert eth.status == "open"
    assert not any(p.symbol == "SOL/USD" for p in manager.positions), (
        "A new entry was allowed while an existing position had no price"
    )
    assert manager.daily_trades == 2


def test_stale_open_position_price_blocks_entries_without_stopping_fresh_updates(bot, monkeypatch):
    manager = bot.risk_manager
    btc = manager.open_position("BTC/USD", "buy", 100, 95, 110)
    eth = manager.open_position("ETH/USD", "buy", 100, 95, 110)
    assert btc is not None
    assert eth is not None

    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180

    bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [94.0]},
        index=pd.DatetimeIndex([now - pd.Timedelta(days=1)]),
    )
    bot.price_data["ETH/USD"] = pd.DataFrame(
        {"close": [101.0]},
        index=pd.DatetimeIndex([now - pd.Timedelta(seconds=30)]),
    )
    bot.price_data["SOL/USD"] = pd.DataFrame(
        {"close": [100.0]},
        index=pd.DatetimeIndex([now - pd.Timedelta(seconds=30)]),
    )

    signal = make_signal(timestamp=now.to_pydatetime())
    signal.symbol = "SOL/USD"

    bot.execute_paper_signals([signal])

    assert btc.status == "open", (
        "A stale price was allowed to close the BTC position"
    )
    assert btc.unrealized_pnl == pytest.approx(0)
    assert eth.status == "open"
    assert eth.unrealized_pnl == pytest.approx(
        (101.0 - eth.entry_price) * eth.size
    )
    assert not any(p.symbol == "SOL/USD" for p in manager.positions), (
        "A new entry was allowed while an open position had only a stale price"
    )
    assert manager.total_trades == 0
    assert manager.daily_trades == 2


@pytest.mark.parametrize("price_case", ["missing", "stale", "no_timestamp"])
def test_entry_requires_accepted_price(bot, monkeypatch, price_case):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180

    if price_case == "missing":
        bot.price_data["BTC/USD"] = pd.DataFrame()
    elif price_case == "stale":
        bot.price_data["BTC/USD"] = pd.DataFrame(
            {"close": [100.0]},
            index=pd.DatetimeIndex([now - pd.Timedelta(days=1)]),
        )
    else:
        bot.price_data["BTC/USD"] = pd.DataFrame({"close": [100.0]})

    assert not bot.risk_manager.positions

    bot.execute_paper_signals([make_signal(timestamp=now.to_pydatetime())])

    assert not bot.risk_manager.positions, (
        f"A new entry was allowed with {price_case} price data"
    )
    assert bot.risk_manager.daily_trades == 0


@pytest.mark.parametrize(
    "timestamp,accepted",
    [
        pytest.param("2026-01-01T12:00:00Z", True, id="age-zero"),
        pytest.param("2026-01-01T11:57:00Z", True, id="exact-age-limit"),
        pytest.param(
            "2026-01-01T11:56:59.999Z", False, id="just-too-old"
        ),
        pytest.param(
            "2026-01-01T12:00:00.001Z", False, id="future"
        ),
        pytest.param(None, False, id="missing-timestamp"),
        pytest.param(
            "2026-01-01T11:59:30", True, id="naive-utc"
        ),
        pytest.param(
            "2026-01-01T06:59:30-05:00", True, id="other-timezone"
        ),
    ],
)
def test_paper_price_timestamp_policy(bot, monkeypatch, timestamp, accepted):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180

    candle_time = pd.NaT if timestamp is None else pd.Timestamp(timestamp)
    bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [100.0]},
        index=pd.DatetimeIndex([candle_time]),
    )

    bot.execute_paper_signals([make_signal(timestamp=now.to_pydatetime())])

    assert len(bot.risk_manager.positions) == int(accepted)
    assert bot.risk_manager.daily_trades == int(accepted)


def test_stale_signal_does_not_open_position_with_fresh_price(bot, monkeypatch):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180
    bot.config["paper_max_signal_age_seconds"] = 180

    bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [100.0]},
        index=pd.DatetimeIndex([now - pd.Timedelta(seconds=30)]),
    )

    signal = make_signal()
    signal.timestamp = (now - pd.Timedelta(days=1)).to_pydatetime()

    bot.execute_paper_signals([signal])

    assert not bot.risk_manager.positions, (
        "A stale signal opened a position despite having a fresh market price"
    )
    assert bot.risk_manager.daily_trades == 0


@pytest.mark.parametrize(
    "timestamp,accepted",
    [
        pytest.param("2026-01-01T12:00:00Z", True, id="age-zero"),
        pytest.param("2026-01-01T11:57:00Z", True, id="exact-age-limit"),
        pytest.param(
            "2026-01-01T11:56:59.999Z", False, id="just-too-old"
        ),
        pytest.param(
            "2026-01-01T12:00:00.001Z", False, id="future"
        ),
        pytest.param(None, False, id="missing"),
        pytest.param(pd.NaT, False, id="nat"),
        pytest.param(
            "2026-01-01T11:59:30", False, id="naive"
        ),
        pytest.param(
            "2026-01-01T06:59:30-05:00", True, id="other-timezone"
        ),
        pytest.param("not-a-timestamp", False, id="malformed"),
        pytest.param(123, False, id="numeric"),
    ],
)
def test_paper_signal_timestamp_policy(bot, monkeypatch, timestamp, accepted):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180
    bot.config["paper_max_signal_age_seconds"] = 180

    bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [100.0]},
        index=pd.DatetimeIndex([now - pd.Timedelta(seconds=30)]),
    )

    signal = make_signal(timestamp=now.to_pydatetime())
    if isinstance(timestamp, str) and timestamp != "not-a-timestamp":
        signal.timestamp = pd.Timestamp(timestamp).to_pydatetime()
    else:
        signal.timestamp = timestamp

    bot.execute_paper_signals([signal])

    assert len(bot.risk_manager.positions) == int(accepted)
    assert bot.risk_manager.daily_trades == int(accepted)


def test_stale_signal_preserves_position_updates_and_fresh_entries(bot, monkeypatch):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180
    bot.config["paper_max_signal_age_seconds"] = 180

    manager = bot.risk_manager
    eth = manager.open_position("ETH/USD", "buy", 100, 95, 110)
    assert eth is not None

    fresh_index = pd.DatetimeIndex([now - pd.Timedelta(seconds=30)])
    for symbol, price in (
        ("ETH/USD", 101.0),
        ("BTC/USD", 100.0),
        ("SOL/USD", 100.0),
    ):
        bot.price_data[symbol] = pd.DataFrame(
            {"close": [price]}, index=fresh_index
        )

    stale_signal = make_signal(
        timestamp=(now - pd.Timedelta(days=1)).to_pydatetime()
    )
    fresh_signal = make_signal(timestamp=now.to_pydatetime())
    fresh_signal.symbol = "SOL/USD"

    bot.execute_paper_signals([stale_signal, fresh_signal])

    assert eth.status == "open"
    assert eth.unrealized_pnl == pytest.approx(
        (101.0 - eth.entry_price) * eth.size
    )
    assert not any(p.symbol == "BTC/USD" for p in manager.positions)
    sol_positions = [p for p in manager.positions if p.symbol == "SOL/USD"]
    assert len(sol_positions) == 1
    assert sol_positions[0].status == "open"
    assert manager.daily_trades == 2


@pytest.mark.parametrize(
    "invalid_limit",
    [
        pytest.param(None, id="none"),
        pytest.param("invalid", id="text"),
        pytest.param(0, id="zero"),
        pytest.param(-1, id="negative"),
        pytest.param(float("nan"), id="nan"),
        pytest.param(float("inf"), id="positive-infinity"),
        pytest.param(float("-inf"), id="negative-infinity"),
    ],
)
def test_invalid_signal_age_limit_blocks_entries_but_updates_positions(
    bot, monkeypatch, invalid_limit
):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180
    bot.config["paper_max_signal_age_seconds"] = invalid_limit

    manager = bot.risk_manager
    eth = manager.open_position("ETH/USD", "buy", 100, 95, 110)
    assert eth is not None

    fresh_index = pd.DatetimeIndex([now - pd.Timedelta(seconds=30)])
    bot.price_data["ETH/USD"] = pd.DataFrame(
        {"close": [101.0]}, index=fresh_index
    )
    bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [100.0]}, index=fresh_index
    )

    signal = make_signal(timestamp=now.to_pydatetime())

    bot.execute_paper_signals([signal])

    assert eth.status == "open"
    assert eth.unrealized_pnl == pytest.approx(
        (101.0 - eth.entry_price) * eth.size
    )
    assert len(manager.positions) == 1
    assert manager.positions[0] is eth
    assert manager.daily_trades == 1
    assert manager.total_trades == 0


@pytest.mark.parametrize(
    "invalid_limit",
    [
        pytest.param(None, id="none"),
        pytest.param("invalid", id="text"),
        pytest.param(0, id="zero"),
        pytest.param(-1, id="negative"),
        pytest.param(float("nan"), id="nan"),
        pytest.param(float("inf"), id="positive-infinity"),
        pytest.param(float("-inf"), id="negative-infinity"),
    ],
)
def test_invalid_price_age_limit_blocks_execution(
    bot, monkeypatch, invalid_limit
):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = invalid_limit
    bot.config["paper_max_signal_age_seconds"] = 180

    manager = bot.risk_manager
    eth = manager.open_position("ETH/USD", "buy", 100, 95, 110)
    assert eth is not None

    fresh_index = pd.DatetimeIndex([now - pd.Timedelta(seconds=30)])
    bot.price_data["ETH/USD"] = pd.DataFrame(
        {"close": [94.0]}, index=fresh_index
    )
    bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [100.0]}, index=fresh_index
    )

    update_calls = []
    original_update = manager.update_positions

    def record_update(prices, **kwargs):
        update_calls.append(dict(prices))
        return original_update(prices, **kwargs)

    monkeypatch.setattr(manager, "update_positions", record_update)

    signal = make_signal(timestamp=now.to_pydatetime())
    bot.execute_paper_signals([signal])

    assert update_calls == [], (
        "Positions were updated despite an invalid price freshness policy"
    )
    assert eth.status == "open"
    assert eth.unrealized_pnl == pytest.approx(0)
    assert len(manager.positions) == 1
    assert manager.positions[0] is eth
    assert manager.daily_trades == 1
    assert manager.total_trades == 0


@pytest.mark.parametrize(
    "signal_type",
    [
        pytest.param(SignalType.BUY, id="buy"),
        pytest.param(SignalType.SELL, id="sell"),
    ],
)
@pytest.mark.parametrize(
    "market_price",
    [
        pytest.param(98.0, id="market-below-entry"),
        pytest.param(102.0, id="market-above-entry"),
    ],
)
def test_excessive_entry_price_deviation_blocks_entry_but_updates_positions(
    bot, monkeypatch, signal_type, market_price
):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180
    bot.config["paper_max_signal_age_seconds"] = 180
    bot.config["paper_max_entry_deviation_fraction"] = 0.005

    manager = bot.risk_manager
    eth = manager.open_position("ETH/USD", "buy", 100, 95, 110)
    assert eth is not None

    fresh_index = pd.DatetimeIndex([now - pd.Timedelta(seconds=30)])
    bot.price_data["ETH/USD"] = pd.DataFrame(
        {"close": [101.0]}, index=fresh_index
    )
    bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [market_price]}, index=fresh_index
    )

    signal = make_signal(
        signal_type,
        timestamp=now.to_pydatetime(),
    )

    bot.execute_paper_signals([signal])

    assert eth.status == "open"
    assert eth.unrealized_pnl == pytest.approx(
        (101.0 - eth.entry_price) * eth.size
    )
    assert not any(p.symbol == "BTC/USD" for p in manager.positions), (
        "An entry opened despite exceeding the configured price deviation"
    )
    assert len(manager.positions) == 1
    assert manager.daily_trades == 1
    assert manager.total_trades == 0


@pytest.mark.parametrize("signal_type", [SignalType.BUY, SignalType.SELL])
@pytest.mark.parametrize(
    "market_price,limit,accepted",
    [
        pytest.param(100.0, 0.005, True, id="exact-match"),
        pytest.param(100.25, 0.005, True, id="inside-upper"),
        pytest.param(99.75, 0.005, True, id="inside-lower"),
        pytest.param(100.5, 0.005, True, id="exact-upper-limit"),
        pytest.param(99.5, 0.005, True, id="exact-lower-limit"),
        pytest.param(100.5001, 0.005, False, id="above-upper-limit"),
        pytest.param(99.4999, 0.005, False, id="below-lower-limit"),
        pytest.param(100.0, 0.0, True, id="zero-limit-match"),
        pytest.param(100.0001, 0.0, False, id="zero-limit-mismatch"),
    ],
)
def test_paper_entry_deviation_policy(
    bot, monkeypatch, signal_type, market_price, limit, accepted
):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180
    bot.config["paper_max_signal_age_seconds"] = 180
    bot.config["paper_max_entry_deviation_fraction"] = limit

    bot.price_data["BTC/USD"] = pd.DataFrame(
        {"close": [market_price]},
        index=pd.DatetimeIndex([now - pd.Timedelta(seconds=30)]),
    )
    signal = make_signal(
        signal_type, timestamp=now.to_pydatetime()
    )
    original_levels = (
        signal.entry_price,
        signal.stop_loss,
        signal.take_profit,
    )

    bot.execute_paper_signals([signal])

    manager = bot.risk_manager
    assert len(manager.positions) == int(accepted)
    assert manager.daily_trades == int(accepted)
    assert (
        signal.entry_price,
        signal.stop_loss,
        signal.take_profit,
    ) == original_levels

    if accepted:
        position = manager.positions[0]
        assert position.status == "open"
        assert (
            position.entry_price,
            position.stop_loss,
            position.take_profit,
        ) == original_levels
        assert position.side == (
            "buy" if signal_type == SignalType.BUY else "sell"
        )


@pytest.mark.parametrize(
    "invalid_limit",
    [
        pytest.param(None, id="none"),
        pytest.param("invalid", id="text"),
        pytest.param(True, id="true"),
        pytest.param(False, id="false"),
        pytest.param(-0.01, id="negative"),
        pytest.param(1.0, id="one"),
        pytest.param(2.0, id="above-one"),
        pytest.param(float("nan"), id="nan"),
        pytest.param(float("inf"), id="positive-infinity"),
        pytest.param(float("-inf"), id="negative-infinity"),
    ],
)
def test_invalid_entry_deviation_limit_blocks_entries_but_updates_positions(
    bot, monkeypatch, invalid_limit
):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180
    bot.config["paper_max_signal_age_seconds"] = 180
    bot.config["paper_max_entry_deviation_fraction"] = invalid_limit

    manager = bot.risk_manager
    eth = manager.open_position("ETH/USD", "buy", 100, 95, 110)
    assert eth is not None

    fresh_index = pd.DatetimeIndex([now - pd.Timedelta(seconds=30)])
    for symbol, price in (("ETH/USD", 101.0), ("BTC/USD", 100.0)):
        bot.price_data[symbol] = pd.DataFrame(
            {"close": [price]}, index=fresh_index
        )

    bot.execute_paper_signals([
        make_signal(timestamp=now.to_pydatetime())
    ])

    assert eth.status == "open"
    assert eth.unrealized_pnl == pytest.approx(
        (101.0 - eth.entry_price) * eth.size
    )
    assert len(manager.positions) == 1
    assert manager.positions[0] is eth
    assert manager.daily_trades == 1
    assert manager.total_trades == 0


def test_deviation_rejection_does_not_block_another_eligible_entry(
    bot, monkeypatch
):
    now = pd.Timestamp("2026-01-01T12:00:00Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)
    bot.config["paper_max_price_age_seconds"] = 180
    bot.config["paper_max_signal_age_seconds"] = 180
    bot.config["paper_max_entry_deviation_fraction"] = 0.005

    fresh_index = pd.DatetimeIndex([now - pd.Timedelta(seconds=30)])
    for symbol, price in (("BTC/USD", 102.0), ("SOL/USD", 100.25)):
        bot.price_data[symbol] = pd.DataFrame(
            {"close": [price]}, index=fresh_index
        )

    rejected_signal = make_signal(timestamp=now.to_pydatetime())
    eligible_signal = make_signal(timestamp=now.to_pydatetime())
    eligible_signal.symbol = "SOL/USD"

    bot.execute_paper_signals([rejected_signal, eligible_signal])

    manager = bot.risk_manager
    assert len(manager.positions) == 1
    position = manager.positions[0]
    assert position.symbol == "SOL/USD"
    assert position.status == "open"
    assert position.entry_price == 100
    assert manager.daily_trades == 1
    assert manager.total_trades == 0

def test_analyze_symbol_uses_completed_candles_and_preserves_raw_data(
    bot, monkeypatch
):
    import asyncio

    now = pd.Timestamp("2026-01-01T12:02:30Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)

    # 50 completed candles and one still-forming candle.
    index = pd.date_range(
        end="2026-01-01T12:02:00",
        periods=51,
        freq="min",
    )

    raw_df = pd.DataFrame(
        {
            "open": [100.0] * 51,
            "high": [101.0] * 51,
            "low": [99.0] * 51,
            "close": [100.5] * 51,
            "volume": [10.0] * 51,
        },
        index=index,
    )

    requested_limits = []

    async def fake_fetch(symbol, limit=100):
        requested_limits.append(limit)
        return raw_df.copy()

    monkeypatch.setattr(bot, "fetch_market_data", fake_fetch)
    monkeypatch.setattr(
        bot, "observe_candlestick_patterns", lambda symbol, df: []
    )

    received_frames = []

    def fake_strategy(df, symbol):
        received_frames.append(df.copy())
        return None

    monkeypatch.setattr(bot, "calculate_ma_crossover_signal", fake_strategy)
    monkeypatch.setattr(bot, "calculate_rsi_signal", fake_strategy)
    monkeypatch.setattr(
        bot, "calculate_bollinger_breakout_signal", fake_strategy
    )
    monkeypatch.setattr(
        bot, "calculate_mean_reversion_signal", fake_strategy
    )
    monkeypatch.setattr(bot, "calculate_scalping_signal", fake_strategy)

    signals = asyncio.run(bot.analyze_symbol("BTC/USD"))

    assert signals == []
    assert requested_limits == [202]

    # All five strategies received completed candles only.
    assert len(received_frames) == 5
    for frame in received_frames:
        assert list(frame.index) == list(index[:50])
        assert frame.index[-1] == index[49]

    # Raw data, including the forming candle, remains available for execution.
    assert len(bot.price_data["BTC/USD"]) == 51
    assert bot.price_data["BTC/USD"].index[-1] == index[-1]

def test_analyze_symbol_timestamps_signal_at_completed_candle_close(
    bot, monkeypatch
):
    import asyncio
    from types import SimpleNamespace

    now = pd.Timestamp("2026-01-01T12:02:30Z")
    monkeypatch.setattr(bot, "_paper_now", lambda: now)

    index = pd.date_range(
        end="2026-01-01T12:02:00",
        periods=51,
        freq="min",
    )

    raw_df = pd.DataFrame(
        {
            "open": [100.0] * 51,
            "high": [101.0] * 51,
            "low": [99.0] * 51,
            "close": [100.5] * 51,
            "volume": [10.0] * 51,
        },
        index=index,
    )

    async def fake_fetch(symbol, limit=100):
        return raw_df.copy()

    monkeypatch.setattr(bot, "fetch_market_data", fake_fetch)
    monkeypatch.setattr(
        bot, "observe_candlestick_patterns", lambda symbol, df: []
    )

    signal = SimpleNamespace(timestamp=None)
    strategy_calls = []

    def fake_strategy(df, symbol):
        strategy_calls.append(df.copy())
        if len(strategy_calls) == 1:
            return signal
        return None

    monkeypatch.setattr(bot, "calculate_ma_crossover_signal", fake_strategy)
    monkeypatch.setattr(bot, "calculate_rsi_signal", fake_strategy)
    monkeypatch.setattr(
        bot, "calculate_bollinger_breakout_signal", fake_strategy
    )
    monkeypatch.setattr(
        bot, "calculate_mean_reversion_signal", fake_strategy
    )
    monkeypatch.setattr(bot, "calculate_scalping_signal", fake_strategy)

    signals = asyncio.run(bot.analyze_symbol("BTC/USD"))

    assert signals == [signal]

    # The last completed candle opened at 12:01 and closed at 12:02 UTC.
    assert signal.timestamp == pd.Timestamp(
        "2026-01-01T12:02:00Z"
    ).to_pydatetime()

def test_mean_reversion_returns_none_when_price_std_is_zero(bot):
    import warnings

    df = pd.DataFrame(
        {
            "close": [100.0] * 50,
            "volume": [10.0] * 50,
        }
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        signal = bot.calculate_mean_reversion_signal(df, "BTC/USD")

    assert signal is None
    assert caught == []

def test_mean_reversion_returns_none_when_price_data_is_nan(bot):
    df = pd.DataFrame(
        {
            "close": [100.0] * 49 + [float("nan")],
            "volume": [10.0] * 50,
        }
    )

    signal = bot.calculate_mean_reversion_signal(df, "BTC/USD")

    assert signal is None

def test_mean_reversion_uses_configured_lookback_period(bot):
    config = bot.config["strategies"]["mean_reversion"]
    config["lookback_period"] = 10
    config["threshold"] = 3.5

    prices = [100.0] * 49 + [90.0]
    df = pd.DataFrame(
        {
            "close": prices,
            "volume": [10.0] * 50,
        }
    )

    signal = bot.calculate_mean_reversion_signal(df, "BTC/USD")

    assert signal is None



def test_scalping_generates_buy_signal_with_upward_momentum(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = 2.0

    prices = [100.0] * 9 + [100.6]
    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": [10.0] * 9 + [30.0],
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is not None
    assert signal.signal_type == SignalType.BUY
    assert signal.strategy == TradingStrategy.SCALPING


def test_scalping_respects_configured_volume_multiplier(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = 3.0

    prices = [100.0] * 9 + [100.6]
    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": [10.0] * 9 + [40.0],
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None

def test_scalping_generates_sell_signal_with_downward_momentum(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = 2.0

    prices = [100.0] * 9 + [99.4]
    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": [10.0] * 9 + [30.0],
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is not None
    assert signal.signal_type == SignalType.SELL
    assert signal.strategy == TradingStrategy.SCALPING


def test_scalping_rejects_momentum_below_min_profit(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = 2.0

    prices = [100.0] * 9 + [100.3]
    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": [10.0] * 9 + [30.0],
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_momentum_without_volume_confirmation(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = 2.0

    prices = [100.0] * 9 + [100.6]
    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": [10.0] * 10,
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_insufficient_candles(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True

    prices = [100.0] * 9
    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": [30.0] * 9,
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_zero_reference_price(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True

    prices = [100.0] * 10
    prices[-3] = 0.0
    prices[-1] = 100.6

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": [10.0] * 9 + [30.0],
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_negative_reference_price(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True

    prices = [100.0] * 10
    prices[-3] = -10.0
    prices[-1] = 100.6

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": [10.0] * 9 + [30.0],
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_nan_reference_price(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True

    prices = [100.0] * 10
    prices[-3] = float("nan")
    prices[-1] = 100.6

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": [10.0] * 9 + [30.0],
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_infinite_latest_price(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True

    prices = [100.0] * 10
    prices[-1] = float("inf")

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": [10.0] * 9 + [30.0],
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_nan_latest_volume(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = 2.0

    prices = [100.0] * 9 + [100.6]
    volumes = [10.0] * 9 + [float("nan")]

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": volumes,
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_infinite_latest_volume(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = 2.0

    prices = [100.0] * 9 + [100.6]
    volumes = [10.0] * 9 + [float("inf")]

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": volumes,
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_negative_latest_volume(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = 2.0

    prices = [100.0] * 9 + [100.6]
    volumes = [10.0] * 9 + [-30.0]

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": volumes,
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_negative_recent_volume(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = 2.0

    prices = [100.0] * 9 + [100.6]
    volumes = [10.0] * 7 + [-10.0, 10.0, 10.0]

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": volumes,
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_zero_volume_multiplier(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = 0.0

    prices = [100.0] * 9 + [100.6]
    volumes = [10.0] * 9 + [30.0]

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": volumes,
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_nan_volume_multiplier(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = float("nan")

    prices = [100.0] * 9 + [100.6]
    volumes = [10.0] * 9 + [30.0]

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": volumes,
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None


def test_scalping_rejects_infinite_volume_multiplier(bot):
    config = bot.config["strategies"]["scalping"]
    config["enabled"] = True
    config["min_profit"] = 0.5
    config["volume_multiplier"] = float("inf")

    prices = [100.0] * 9 + [100.6]
    volumes = [10.0] * 9 + [30.0]

    df = pd.DataFrame({
        "open": prices,
        "high": [price + 0.5 for price in prices],
        "low": [price - 0.5 for price in prices],
        "close": prices,
        "volume": volumes,
    })

    signal = bot.calculate_scalping_signal(df, "BTC/USD")

    assert signal is None
