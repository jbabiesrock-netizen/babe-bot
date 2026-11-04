import pandas as pd
import pytest

from main_trading_bot import (
    QuotexTradingBot,
    SignalType,
    TradingSignal,
    TradingStrategy,
)


@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setattr(
        QuotexTradingBot,
        "initialize_exchange",
        lambda self: None,
    )
    instance = QuotexTradingBot()
    instance.config["paper_trading"] = True
    instance.risk_manager.trade_history_file = str(
        tmp_path / "trade_history.csv"
    )
    instance.risk_manager.risk_state_file = str(
        tmp_path / "risk_state.json"
    )
    return instance


def make_signal(signal_type=SignalType.BUY):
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
        timestamp=pd.Timestamp.now().to_pydatetime(),
        reasoning="Paper execution test",
    )


def test_buy_signal_opens_paper_position(bot):
    bot.price_data["BTC/USD"] = pd.DataFrame({
        "close": [100.0]
    })

    bot.execute_paper_signals([make_signal(SignalType.BUY)])

    assert len(bot.risk_manager.positions) == 1
    position = bot.risk_manager.positions[0]
    assert position.symbol == "BTC/USD"
    assert position.side == "buy"
    assert position.status == "open"


def test_sell_signal_opens_paper_position(bot):
    bot.price_data["BTC/USD"] = pd.DataFrame({
        "close": [100.0]
    })

    bot.execute_paper_signals([make_signal(SignalType.SELL)])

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


def test_missing_open_position_price_blocks_new_entries(bot):
    manager = bot.risk_manager
    btc = manager.open_position("BTC/USD", "buy", 100, 95, 110)
    eth = manager.open_position("ETH/USD", "buy", 100, 95, 110)
    assert btc is not None
    assert eth is not None

    bot.price_data["BTC/USD"] = pd.DataFrame()
    bot.price_data["ETH/USD"] = pd.DataFrame({"close": [101.0]})
    bot.price_data["SOL/USD"] = pd.DataFrame({"close": [100.0]})

    signal = make_signal()
    signal.symbol = "SOL/USD"

    bot.execute_paper_signals([signal])

    assert eth.unrealized_pnl == pytest.approx((101.0 - eth.entry_price) * eth.size)
    assert btc.status == "open"
    assert eth.status == "open"
    assert not any(p.symbol == "SOL/USD" for p in manager.positions), (
        "A new entry was allowed while an existing position had no price"
    )
    assert manager.daily_trades == 2
