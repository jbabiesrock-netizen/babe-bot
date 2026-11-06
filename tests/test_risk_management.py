
import pytest

from risk_management import RiskManager


@pytest.fixture
def risk_manager():
    return RiskManager(initial_balance=10000)


def test_valid_buy_position_opens(risk_manager):
    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    assert position is not None
    assert position.symbol == "BTC/USDT"
    assert position.status == "open"
    assert len(risk_manager.positions) == 1


def test_valid_sell_position_opens(risk_manager):
    position = risk_manager.open_position(
        "ETH/USDT", "sell", 100, 105, 90
    )

    assert position is not None
    assert position.side == "sell"


@pytest.mark.parametrize(
    "symbol,side,entry,stop,target",
    [
        ("", "buy", 100, 95, 110),
        ("BTC/USDT", "hold", 100, 95, 110),
        ("BTC/USDT", "buy", 0, 95, 110),
        ("BTC/USDT", "buy", 100, 105, 110),
        ("BTC/USDT", "buy", 100, 95, 90),
        ("BTC/USDT", "sell", 100, 95, 90),
        ("BTC/USDT", "sell", 100, 105, 110),
    ],
)
def test_invalid_positions_are_rejected(
    risk_manager, symbol, side, entry, stop, target
):
    original_balance = risk_manager.current_balance

    position = risk_manager.open_position(
        symbol, side, entry, stop, target
    )

    assert position is None
    assert risk_manager.current_balance == original_balance
    assert len(risk_manager.positions) == 0


def test_position_reserves_margin(risk_manager):
    original_balance = risk_manager.current_balance

    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    assert position is not None
    assert risk_manager.current_balance == pytest.approx(
        original_balance - 100
    )


def test_duplicate_symbol_is_rejected(risk_manager):
    first = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    balance_after_first = risk_manager.current_balance

    second = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    assert first is not None
    assert second is None
    assert risk_manager.current_balance == balance_after_first
    assert len(risk_manager.positions) == 1


def test_maximum_open_positions_is_enforced(risk_manager):
    for symbol in ["BTC/USDT", "ETH/USDT", "SOL/USDT"]:
        position = risk_manager.open_position(
            symbol, "buy", 100, 95, 110
        )
        assert position is not None

    balance_after_three = risk_manager.current_balance

    fourth = risk_manager.open_position(
        "XRP/USDT", "buy", 100, 95, 110
    )

    assert fourth is None
    assert len(risk_manager.positions) == 3
    assert risk_manager.current_balance == balance_after_three


def test_insufficient_margin_is_rejected(risk_manager):
    risk_manager.current_balance = 500

    # Isolate the margin check from normal eligibility and sizing.
    risk_manager.can_open_position = (
        lambda symbol, side: (True, "Test only")
    )
    risk_manager.calculate_position_size = (
        lambda entry, stop, side: 100
    )

    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    assert position is None
    assert risk_manager.current_balance == 500
    assert len(risk_manager.positions) == 0

def test_closing_profitable_position_updates_balance(risk_manager):
    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    assert position is not None

    risk_manager.close_position(position, 105, "Test profit")

    assert position.status == "closed"
    assert position.realized_pnl == pytest.approx(50)
    assert risk_manager.current_balance == pytest.approx(10050)
    assert len(risk_manager.positions) == 0
    assert len(risk_manager.closed_positions) == 1
    assert risk_manager.total_trades == 1
    assert risk_manager.winning_trades == 1
    assert risk_manager.total_profit == pytest.approx(50)


def test_closing_losing_position_updates_balance(risk_manager):
    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    assert position is not None

    risk_manager.close_position(position, 95, "Test loss")

    assert position.status == "closed"
    assert position.realized_pnl == pytest.approx(-50)
    assert risk_manager.current_balance == pytest.approx(9950)
    assert len(risk_manager.positions) == 0
    assert len(risk_manager.closed_positions) == 1
    assert risk_manager.total_trades == 1
    assert risk_manager.losing_trades == 1
    assert risk_manager.total_loss == pytest.approx(50)


def test_already_closed_position_cannot_be_closed_twice(risk_manager):
    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    assert position is not None

    risk_manager.close_position(position, 105, "First close")

    balance_after_close = risk_manager.current_balance
    trades_after_close = risk_manager.total_trades

    risk_manager.close_position(position, 110, "Second close")

    assert risk_manager.current_balance == balance_after_close
    assert risk_manager.total_trades == trades_after_close
    assert len(risk_manager.closed_positions) == 1

def test_update_positions_calculates_unrealized_profit(risk_manager):
    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    risk_manager.update_positions({"BTC/USDT": 105})

    assert position.unrealized_pnl == pytest.approx(50)
    assert position.status == "open"


def test_update_positions_calculates_unrealized_loss(risk_manager):
    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    risk_manager.update_positions({"BTC/USDT": 98})

    assert position.unrealized_pnl == pytest.approx(-20)
    assert position.status == "open"


def test_buy_position_closes_at_stop_loss(risk_manager):
    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    risk_manager.update_positions({"BTC/USDT": 94})

    assert position.status == "closed"
    assert position.realized_pnl == pytest.approx(-60)
    assert len(risk_manager.positions) == 0


def test_buy_position_closes_at_take_profit(risk_manager):
    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    risk_manager.update_positions({"BTC/USDT": 111})

    assert position.status == "closed"
    assert position.realized_pnl == pytest.approx(110)
    assert len(risk_manager.positions) == 0


def test_multiple_positions_close_without_skipping(risk_manager):
    positions = []

    for symbol in ["BTC/USDT", "ETH/USDT", "SOL/USDT"]:
        position = risk_manager.open_position(
            symbol, "buy", 100, 95, 110
        )
        assert position is not None
        positions.append(position)

    risk_manager.update_positions({
        "BTC/USDT": 94,
        "ETH/USDT": 94,
        "SOL/USDT": 94,
    })

    assert all(p.status == "closed" for p in positions)
    assert len(risk_manager.positions) == 0
    assert len(risk_manager.closed_positions) == 3

def test_sell_position_closes_at_stop_loss(risk_manager):
    position = risk_manager.open_position(
        "ETH/USDT", "sell", 100, 105, 90
    )

    risk_manager.update_positions({"ETH/USDT": 106})

    assert position.status == "closed"
    assert position.realized_pnl == pytest.approx(-60)
    assert len(risk_manager.positions) == 0


def test_sell_position_closes_at_take_profit(risk_manager):
    position = risk_manager.open_position(
        "ETH/USDT", "sell", 100, 105, 90
    )

    risk_manager.update_positions({"ETH/USDT": 89})

    assert position.status == "closed"
    assert position.realized_pnl == pytest.approx(110)
    assert len(risk_manager.positions) == 0

def test_emergency_close_closes_all_positions(risk_manager):
    positions = []

    for symbol in ["BTC/USDT", "ETH/USDT", "SOL/USDT"]:
        position = risk_manager.open_position(
            symbol, "buy", 100, 95, 110
        )
        assert position is not None
        positions.append(position)

    risk_manager.close_all_positions({
        "BTC/USDT": 100,
        "ETH/USDT": 100,
        "SOL/USDT": 100,
    })

    assert all(p.status == "closed" for p in positions)
    assert len(risk_manager.positions) == 0
    assert len(risk_manager.closed_positions) == 3


def test_emergency_close_preserves_position_without_price(risk_manager):
    btc = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )
    eth = risk_manager.open_position(
        "ETH/USDT", "buy", 100, 95, 110
    )

    risk_manager.close_all_positions({"BTC/USDT": 100})

    assert btc.status == "closed"
    assert eth.status == "open"
    assert len(risk_manager.positions) == 1
    assert risk_manager.positions[0] is eth


def test_daily_loss_limit_stops_trading(risk_manager):
    risk_manager.max_daily_loss = 0.001

    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )
    assert position is not None

    risk_manager.close_position(position, 90, "Test loss")

    should_stop, reason = risk_manager.should_stop_trading()

    assert should_stop is True
    assert "Daily loss limit" in reason

def test_unrealized_daily_loss_limit_stops_trading(risk_manager):
    risk_manager.max_daily_loss = 0.001

    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )
    assert position is not None

    risk_manager.update_positions({"BTC/USDT": 96})

    assert position.status == "open"
    assert position.unrealized_pnl < -10

    should_stop, reason = risk_manager.should_stop_trading()

    assert should_stop is True
    assert "Daily loss limit" in reason


def test_maximum_drawdown_stops_trading(risk_manager):
    risk_manager.max_drawdown = 0.20

    should_stop, reason = risk_manager.should_stop_trading()

    assert should_stop is True
    assert "Maximum drawdown" in reason


def test_low_balance_stops_trading(risk_manager):
    risk_manager.current_balance = 4000

    should_stop, reason = risk_manager.should_stop_trading()

    assert should_stop is True
    assert "Balance too low" in reason

def test_closed_trade_is_saved_to_readable_journal(tmp_path):
    journal_file = tmp_path / "test_trade_history.csv"

    risk_manager = RiskManager(
        initial_balance=10000,
        trade_history_file=str(journal_file)
    )

    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )

    assert position is not None

    risk_manager.close_position(position, 105, "Profit target reached")

    assert journal_file.exists()

    with open(journal_file, newline="", encoding="utf-8") as file:
        journal = file.read()

    assert "Trading Pair" in journal
    assert "Direction" in journal
    assert "Profit / Loss" in journal
    assert "Profit target reached" in journal
    assert "BTC/USDT" in journal
    assert "Profit" in journal
    assert "50.0" in journal


def test_open_position_and_balance_restore_after_restart(tmp_path):
    state_file = tmp_path / "risk_state.json"
    history_file = tmp_path / "trade_history.csv"

    manager = RiskManager(
        initial_balance=10000,
        risk_state_file=str(state_file),
        trade_history_file=str(history_file),
    )

    position = manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )
    assert position is not None

    saved_balance = manager.current_balance

    restarted = RiskManager(
        initial_balance=10000,
        risk_state_file=str(state_file),
        trade_history_file=str(history_file),
    )

    assert restarted.current_balance == pytest.approx(saved_balance)
    assert len(restarted.positions) == 1
    assert restarted.positions[0].symbol == "BTC/USDT"
    assert restarted.positions[0].side == "buy"
    assert restarted.positions[0].status == "open"
    assert restarted.positions[0].entry_time == position.entry_time
    assert restarted.daily_trades == 1


def test_closed_trade_and_performance_restore_after_restart(tmp_path):
    state_file = tmp_path / "risk_state.json"
    history_file = tmp_path / "trade_history.csv"

    manager = RiskManager(
        initial_balance=10000,
        risk_state_file=str(state_file),
        trade_history_file=str(history_file),
    )

    position = manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )
    assert position is not None

    manager.close_position(position, 105, "Test profit")

    restarted = RiskManager(
        initial_balance=10000,
        risk_state_file=str(state_file),
        trade_history_file=str(history_file),
    )

    assert restarted.current_balance == pytest.approx(10050)
    assert len(restarted.positions) == 0
    assert len(restarted.closed_positions) == 1
    assert restarted.closed_positions[0].realized_pnl == pytest.approx(50)
    assert restarted.total_trades == 1
    assert restarted.winning_trades == 1
    assert restarted.total_profit == pytest.approx(50)


def test_daily_loss_entry_check_uses_daily_starting_equity():
    manager = RiskManager(initial_balance=15000)
    manager.daily_starting_equity = 10000
    manager.current_balance = 9400

    should_stop, stop_reason = manager.should_stop_trading()
    can_open, entry_reason = manager.can_open_position("BTC/USDT", "buy")

    assert should_stop is True
    assert "Daily loss limit" in stop_reason
    assert can_open is False, (
        "Entry check allowed trading after the daily loss limit: "
        f"{entry_reason}"
    )
    assert "Daily loss limit" in entry_reason


def test_unrealized_loss_and_drawdown_restore_after_price_update(tmp_path):
    state_file = tmp_path / "risk_state.json"
    history_file = tmp_path / "trade_history.csv"

    manager = RiskManager(
        initial_balance=10000,
        risk_state_file=str(state_file),
        trade_history_file=str(history_file),
    )

    position = manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110
    )
    assert position is not None

    manager.update_positions({"BTC/USDT": 96})

    assert position.status == "open"
    assert position.unrealized_pnl == pytest.approx(-40)
    assert manager.max_drawdown > 0

    expected_equity = manager.get_risk_metrics().total_balance
    expected_drawdown = manager.max_drawdown

    restarted = RiskManager(
        initial_balance=10000,
        risk_state_file=str(state_file),
        trade_history_file=str(history_file),
    )

    assert len(restarted.positions) == 1
    assert restarted.positions[0].unrealized_pnl == pytest.approx(-40)
    assert restarted.get_risk_metrics().total_balance == pytest.approx(
        expected_equity
    )
    assert restarted.max_drawdown == pytest.approx(expected_drawdown)


def test_corrupt_state_blocks_initialization_and_preserves_file(tmp_path):
    state_file = tmp_path / "risk_state.json"
    history_file = tmp_path / "trade_history.csv"
    corrupt_contents = '{"version": 2, "account":'

    state_file.write_text(corrupt_contents, encoding="utf-8")

    with pytest.raises(RuntimeError, match="Cannot safely restore risk state"):
        RiskManager(
            initial_balance=10000,
            risk_state_file=str(state_file),
            trade_history_file=str(history_file),
        )

    assert state_file.read_text(encoding="utf-8") == corrupt_contents
    assert not history_file.exists()


@pytest.mark.parametrize("contents", ["[]", "null", '"invalid"', "42"])
def test_non_object_state_blocks_initialization(tmp_path, contents):
    state_file = tmp_path / "risk_state.json"
    history_file = tmp_path / "trade_history.csv"
    state_file.write_text(contents, encoding="utf-8")

    with pytest.raises(RuntimeError, match="Cannot safely restore risk state"):
        RiskManager(
            initial_balance=10000,
            risk_state_file=str(state_file),
            trade_history_file=str(history_file),
        )

    assert state_file.read_text(encoding="utf-8") == contents


def test_missing_state_allows_fresh_paper_account(tmp_path):
    state_file = tmp_path / "risk_state.json"
    history_file = tmp_path / "trade_history.csv"
    assert not state_file.exists()

    manager = RiskManager(
        initial_balance=10000,
        risk_state_file=str(state_file),
        trade_history_file=str(history_file),
    )

    assert manager.current_balance == pytest.approx(10000)
    assert manager.daily_starting_equity == pytest.approx(10000)
    assert manager.positions == []
    assert manager.closed_positions == []
    assert manager.daily_trades == 0
    assert manager.total_trades == 0


@pytest.mark.parametrize("version", [None, 1, 3, "2", 2.0, True])
def test_unsupported_state_version_blocks_initialization(tmp_path, version):
    import json

    state_file = tmp_path / "risk_state.json"
    history_file = tmp_path / "trade_history.csv"

    manager = RiskManager(
        initial_balance=10000,
        risk_state_file=str(state_file),
        trade_history_file=str(history_file),
    )
    manager.save_risk_state()
    assert state_file.exists()

    state = json.loads(state_file.read_text(encoding="utf-8"))
    assert state["version"] == 2

    if version is None:
        state.pop("version")
    else:
        state["version"] = version

    contents = json.dumps(state)
    state_file.write_text(contents, encoding="utf-8")

    with pytest.raises(
        RuntimeError,
        match="Cannot safely restore risk state.*unsupported state version",
    ):
        RiskManager(
            initial_balance=10000,
            risk_state_file=str(state_file),
            trade_history_file=str(history_file),
        )

    assert state_file.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    "damage",
    [
        "missing_account",
        "null_account",
        "empty_account",
        "missing_balance",
        "negative_balance",
        "invalid_positions",
        "missing_performance",
    ],
)
def test_invalid_account_state_blocks_initialization(tmp_path, damage):
    import json

    state_file = tmp_path / "risk_state.json"
    history_file = tmp_path / "trade_history.csv"

    manager = RiskManager(
        initial_balance=10000,
        risk_state_file=str(state_file),
        trade_history_file=str(history_file),
    )
    manager.save_risk_state()
    assert state_file.exists()

    state = json.loads(state_file.read_text(encoding="utf-8"))

    if damage == "missing_account":
        state.pop("account")
    elif damage == "null_account":
        state["account"] = None
    elif damage == "empty_account":
        state["account"] = {}
    elif damage == "missing_balance":
        state["account"].pop("current_balance")
    elif damage == "negative_balance":
        state["account"]["current_balance"] = -1
    elif damage == "invalid_positions":
        state["account"]["positions"] = None
    elif damage == "missing_performance":
        state["account"].pop("performance")

    contents = json.dumps(state)
    state_file.write_text(contents, encoding="utf-8")

    with pytest.raises(
        RuntimeError,
        match="Cannot safely restore risk state.*invalid account state",
    ):
        RiskManager(
            initial_balance=10000,
            risk_state_file=str(state_file),
            trade_history_file=str(history_file),
        )

    assert state_file.read_text(encoding="utf-8") == contents
    assert not history_file.exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("date", "not-a-date"),
        ("daily_starting_equity", None),
        ("daily_starting_equity", 0),
        ("daily_starting_equity", -100),
        ("daily_starting_equity", "NaN"),
        ("daily_trades", -1),
        ("daily_trades", "invalid"),
        ("daily_loss", "NaN"),
        ("daily_loss", "Infinity"),
    ],
)
def test_invalid_daily_state_blocks_initialization(tmp_path, field, value):
    import json

    state_file = tmp_path / "risk_state.json"
    history_file = tmp_path / "trade_history.csv"
    manager = RiskManager(
        initial_balance=10000,
        risk_state_file=str(state_file),
        trade_history_file=str(history_file),
    )
    manager.save_risk_state()

    state = json.loads(state_file.read_text(encoding="utf-8"))
    state[field] = value
    contents = json.dumps(state)
    state_file.write_text(contents, encoding="utf-8")

    with pytest.raises(
        RuntimeError,
        match="Cannot safely restore risk state.*invalid daily state",
    ):
        RiskManager(
            initial_balance=10000,
            risk_state_file=str(state_file),
            trade_history_file=str(history_file),
        )

    assert state_file.read_text(encoding="utf-8") == contents


def test_previous_day_state_restores_account_and_resets_daily_metrics(tmp_path):
    import json
    from datetime import datetime, timedelta

    state_file = tmp_path / "risk_state.json"
    kwargs = {
        "initial_balance": 10000,
        "risk_state_file": str(state_file),
        "trade_history_file": str(tmp_path / "trade_history.csv"),
    }
    manager = RiskManager(**kwargs)
    position = manager.open_position("BTC/USDT", "buy", 100, 95, 110)
    assert position is not None
    manager.update_positions({"BTC/USDT": 96})

    expected_equity = manager.get_risk_metrics().total_balance
    today = datetime.now().date()
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state["date"] = (today - timedelta(days=1)).isoformat()
    state["daily_trades"] = 7
    state["daily_loss"] = 25
    state_file.write_text(json.dumps(state), encoding="utf-8")

    restarted = RiskManager(**kwargs)

    assert restarted.current_balance == pytest.approx(manager.current_balance)
    assert len(restarted.positions) == 1
    assert restarted.positions[0].unrealized_pnl == pytest.approx(-40)
    assert restarted.max_drawdown == pytest.approx(manager.max_drawdown)
    assert restarted.last_reset == today
    assert restarted.daily_starting_equity == pytest.approx(expected_equity)
    assert restarted.daily_trades == 0
    assert restarted.daily_loss == pytest.approx(0)
    assert restarted.get_risk_metrics().daily_pnl == pytest.approx(0)


def test_future_dated_state_blocks_initialization(tmp_path):
    import json
    from datetime import datetime, timedelta

    state_file = tmp_path / "risk_state.json"
    kwargs = {
        "initial_balance": 10000,
        "risk_state_file": str(state_file),
        "trade_history_file": str(tmp_path / "trade_history.csv"),
    }
    manager = RiskManager(**kwargs)
    manager.save_risk_state()

    state = json.loads(state_file.read_text(encoding="utf-8"))
    state["date"] = (datetime.now().date() + timedelta(days=1)).isoformat()
    contents = json.dumps(state)
    state_file.write_text(contents, encoding="utf-8")

    with pytest.raises(
        RuntimeError,
        match="Cannot safely restore risk state.*invalid daily state",
    ):
        RiskManager(**kwargs)

    assert state_file.read_text(encoding="utf-8") == contents


# --- Added: strategy logging and gap guard ---------------------------------
import pytest


def test_open_position_records_strategy(risk_manager):
    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110, strategy="RSI_OVERSOLD"
    )
    assert position is not None
    assert position.strategy == "RSI_OVERSOLD"


def test_old_saved_position_without_strategy_loads_as_unknown(risk_manager):
    position = risk_manager.open_position(
        "BTC/USDT", "buy", 100, 95, 110, strategy="RSI_OVERSOLD"
    )
    saved = risk_manager._position_to_dict(position)
    assert saved["strategy"] == "RSI_OVERSOLD"
    del saved["strategy"]
    restored = risk_manager._position_from_dict(saved)
    assert restored.strategy == "unknown"


def test_normal_close_fills_at_market_price(risk_manager):
    position = risk_manager.open_position("BTC/USDT", "buy", 100, 95, 110)
    risk_manager.update_positions({"BTC/USDT": 50})
    assert position.status == "closed"
    assert position.realized_pnl == pytest.approx((50 - 100) * position.size)


def test_gap_buy_stop_fills_at_stop_price(risk_manager):
    position = risk_manager.open_position("BTC/USDT", "buy", 100, 95, 110)
    risk_manager.update_positions({"BTC/USDT": 50}, gap=True)
    assert position.status == "closed"
    assert position.realized_pnl == pytest.approx((95 - 100) * position.size)


def test_gap_sell_stop_fills_at_stop_price(risk_manager):
    position = risk_manager.open_position("BTC/USDT", "sell", 100, 105, 90)
    risk_manager.update_positions({"BTC/USDT": 120}, gap=True)
    assert position.status == "closed"
    assert position.realized_pnl == pytest.approx((100 - 105) * position.size)


def test_gap_take_profit_fills_at_target_price(risk_manager):
    position = risk_manager.open_position("BTC/USDT", "buy", 100, 95, 110)
    risk_manager.update_positions({"BTC/USDT": 130}, gap=True)
    assert position.status == "closed"
    assert position.realized_pnl == pytest.approx((110 - 100) * position.size)


def test_gap_flag_leaves_positions_inside_their_range_open(risk_manager):
    position = risk_manager.open_position("BTC/USDT", "buy", 100, 95, 110)
    risk_manager.update_positions({"BTC/USDT": 101}, gap=True)
    assert position.status == "open"
