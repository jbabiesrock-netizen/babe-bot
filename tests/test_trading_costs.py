"""Tests for simulated fees, slippage, wick-aware stops, the trade journal
format, and the signal fixes (RSI period, duplicates, confidence)."""

import csv
import os
from datetime import datetime, timezone

import pandas as pd
import pytest

import main_trading_bot
from main_trading_bot import (
    SignalType,
    TradingSignal,
    TradingStrategy,
    ZenitramBot,
)
from risk_management import TRADE_FIELDS, RiskManager


FEE = 0.001
SLIP = 0.0003


@pytest.fixture
def manager(tmp_path):
    return RiskManager(
        initial_balance=10000,
        trade_history_file=str(tmp_path / "trade_history.csv"),
        risk_state_file=str(tmp_path / "risk_state.json"),
        fee_rate=FEE,
        slippage_rate=SLIP,
    )


def open_buy(manager, entry=100, stop=95, target=110):
    return manager.open_position("BTC/USD", "buy", entry, stop, target, "TEST")


def entry_utc(position):
    """Entry time as naive UTC, matching how candle timestamps are stored."""
    stamp = pd.Timestamp(position.entry_time.astimezone(timezone.utc))
    return stamp.tz_localize(None)


def candles_after(position, rows):
    """rows: list of (low, high); one candle per minute starting a minute after entry."""
    start = entry_utc(position) + pd.Timedelta(minutes=1)
    index = pd.date_range(start, periods=len(rows), freq="1min")
    return {
        "BTC/USD": pd.DataFrame(
            {
                "low": [r[0] for r in rows],
                "high": [r[1] for r in rows],
                "close": [(r[0] + r[1]) / 2 for r in rows],
            },
            index=index,
        )
    }


# ---------------------------------------------------------------- fees and slippage

def test_buy_entry_fills_above_signal_price_and_pays_fee(manager):
    position = open_buy(manager)

    assert position.signal_price == 100
    assert position.entry_price == pytest.approx(100 * (1 + SLIP))
    assert position.entry_fee == pytest.approx(
        position.size * position.entry_price * FEE
    )


def test_sell_entry_fills_below_signal_price(manager):
    position = manager.open_position("ETH/USD", "sell", 100, 105, 90, "TEST")

    assert position.entry_price == pytest.approx(100 * (1 - SLIP))


def test_take_profit_fills_at_its_price_but_still_pays_fees(manager):
    position = open_buy(manager)
    manager.close_position(position, 110, "Take profit hit")

    exit_fee = position.size * 110 * FEE
    gross = (110 - position.entry_price) * position.size
    assert position.gross_pnl == pytest.approx(gross)
    assert position.fees == pytest.approx(position.entry_fee + exit_fee)
    assert position.realized_pnl == pytest.approx(gross - position.fees)


def test_stop_loss_slips_against_the_trader(manager):
    position = open_buy(manager)
    manager.close_position(position, 95, "Stop loss hit")

    journal = list(csv.DictReader(open(manager.trade_history_file)))
    assert float(journal[0]["Closing Price"]) == pytest.approx(
        95 * (1 - SLIP), abs=1e-6
    )
    assert position.realized_pnl < position.gross_pnl < 0


def test_tiny_winner_becomes_a_net_loss_after_costs(manager):
    position = open_buy(manager, entry=100, stop=99, target=100.2)
    manager.close_position(position, 100.2, "Take profit hit")

    assert position.gross_pnl > 0
    assert position.realized_pnl < 0
    assert manager.losing_trades == 1 and manager.winning_trades == 0


def test_balance_reflects_net_profit(manager):
    position = open_buy(manager)
    before = manager.current_balance
    margin = position.size * position.entry_price * 0.1
    manager.close_position(position, 110, "Take profit hit")

    assert manager.current_balance == pytest.approx(
        before + margin + position.realized_pnl
    )


def test_invalid_cost_settings_are_rejected(tmp_path):
    for bad in (-0.001, 0.2, float("nan")):
        with pytest.raises(ValueError):
            RiskManager(
                initial_balance=10000,
                trade_history_file=str(tmp_path / "t.csv"),
                risk_state_file=str(tmp_path / "s.json"),
                fee_rate=bad,
            )


def test_fee_fields_survive_a_restart(manager, tmp_path):
    position = open_buy(manager)
    restarted = RiskManager(
        initial_balance=10000,
        trade_history_file=manager.trade_history_file,
        risk_state_file=manager.risk_state_file,
        fee_rate=FEE,
        slippage_rate=SLIP,
    )

    restored = restarted.positions[0]
    assert restored.entry_fee == pytest.approx(position.entry_fee)
    assert restored.signal_price == 100


# ---------------------------------------------------------------- maker vs taker

def make_split_fee_manager(tmp_path):
    return RiskManager(
        initial_balance=10000,
        trade_history_file=str(tmp_path / "trade_history.csv"),
        risk_state_file=str(tmp_path / "risk_state.json"),
        fee_rate=0.009,
        maker_fee_rate=0.005,
    )


def test_take_profit_pays_the_maker_fee_and_entry_the_taker_fee(tmp_path):
    manager = make_split_fee_manager(tmp_path)
    position = open_buy(manager)
    manager.close_position(position, 110, "Take profit hit")

    expected = position.size * position.entry_price * 0.009 + position.size * 110 * 0.005
    assert position.fees == pytest.approx(expected)


def test_stop_loss_pays_the_taker_fee_on_both_sides(tmp_path):
    manager = make_split_fee_manager(tmp_path)
    position = open_buy(manager)
    manager.close_position(position, 95, "Stop loss hit")

    expected = position.size * (position.entry_price + 95) * 0.009
    assert position.fees == pytest.approx(expected)


def test_maker_fee_defaults_to_the_taker_fee(manager):
    assert manager.maker_fee_rate == manager.fee_rate


def test_invalid_maker_fee_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        RiskManager(
            initial_balance=10000,
            trade_history_file=str(tmp_path / "t.csv"),
            risk_state_file=str(tmp_path / "s.json"),
            maker_fee_rate=0.5,
        )


# ---------------------------------------------------------------- wick-aware exits

def test_wick_through_the_stop_between_scans_closes_the_trade(manager):
    position = open_buy(manager)
    candles = candles_after(position, [(94, 101), (99, 101)])

    manager.update_positions({"BTC/USD": 100}, candles=candles)

    assert position.status == "closed"
    journal = list(csv.DictReader(open(manager.trade_history_file)))
    assert journal[0]["Why It Closed"] == "Stop loss hit"
    assert float(journal[0]["Closing Price"]) == pytest.approx(95 * (1 - SLIP), abs=1e-6)


def test_wick_through_the_target_closes_at_the_target(manager):
    position = open_buy(manager)
    candles = candles_after(position, [(99, 111)])

    manager.update_positions({"BTC/USD": 100}, candles=candles)

    journal = list(csv.DictReader(open(manager.trade_history_file)))
    assert journal[0]["Why It Closed"] == "Take profit hit"
    assert float(journal[0]["Closing Price"]) == pytest.approx(110)


def test_candle_touching_both_levels_counts_as_a_stop(manager):
    position = open_buy(manager)
    candles = candles_after(position, [(94, 111)])

    manager.update_positions({"BTC/USD": 100}, candles=candles)

    journal = list(csv.DictReader(open(manager.trade_history_file)))
    assert journal[0]["Why It Closed"] == "Stop loss hit"


def test_earlier_candle_decides_which_level_was_hit_first(manager):
    position = open_buy(manager)
    candles = candles_after(position, [(99, 111), (94, 100)])

    manager.update_positions({"BTC/USD": 100}, candles=candles)

    journal = list(csv.DictReader(open(manager.trade_history_file)))
    assert journal[0]["Why It Closed"] == "Take profit hit"


def test_candles_from_before_the_entry_are_ignored(manager):
    position = open_buy(manager)
    index = pd.date_range(
        entry_utc(position) - pd.Timedelta(minutes=10), periods=3, freq="1min"
    )
    candles = {
        "BTC/USD": pd.DataFrame(
            {"low": [90.0] * 3, "high": [120.0] * 3, "close": [100.0] * 3},
            index=index,
        )
    }

    manager.update_positions({"BTC/USD": 100}, candles=candles)

    assert position.status == "open"


def test_gap_flag_is_recorded_on_candle_based_exits(manager):
    position = open_buy(manager)
    candles = candles_after(position, [(94, 101)])

    manager.update_positions({"BTC/USD": 100}, gap=True, candles=candles)

    journal = list(csv.DictReader(open(manager.trade_history_file)))
    assert journal[0]["Why It Closed"] == "Stop loss hit (gap)"


def test_candles_without_high_and_low_fall_back_to_latest_price(manager):
    position = open_buy(manager)
    candles = {
        "BTC/USD": pd.DataFrame(
            {"close": [100.0]}, index=[entry_utc(position) + pd.Timedelta(minutes=1)]
        )
    }

    manager.update_positions({"BTC/USD": 100}, candles=candles)
    assert position.status == "open"

    manager.update_positions({"BTC/USD": 94}, candles=candles)
    assert position.status == "closed"


# ---------------------------------------------------------------- trade journal

def test_journal_has_gross_fees_and_net_columns(manager):
    position = open_buy(manager)
    manager.close_position(position, 110, "Take profit hit")

    with open(manager.trade_history_file, newline="") as f:
        rows = list(csv.DictReader(f))

    assert list(rows[0].keys()) == TRADE_FIELDS
    assert float(rows[0]["Profit / Loss"]) == pytest.approx(
        float(rows[0]["Gross P&L"]) - float(rows[0]["Fees"]), abs=0.011
    )


def test_old_format_journal_is_archived_not_mixed(tmp_path):
    history = tmp_path / "trade_history.csv"
    history.write_text(
        "Date Opened,Date Closed,Trading Pair,Profit / Loss\n"
        "2026-11-05T10:00:00,2026-11-05T10:05:00,BTC/USD,1.5\n"
    )

    RiskManager(
        initial_balance=10000,
        trade_history_file=str(history),
        risk_state_file=str(tmp_path / "risk_state.json"),
    )

    archived = list((tmp_path / "archive").glob("trade_history_*_old-format.csv"))
    assert len(archived) == 1
    assert "BTC/USD,1.5" in archived[0].read_text()
    assert not history.exists()


def test_current_format_journal_is_left_alone(manager):
    position = open_buy(manager)
    manager.close_position(position, 110, "Take profit hit")

    RiskManager(
        initial_balance=10000,
        trade_history_file=manager.trade_history_file,
        risk_state_file=manager.risk_state_file,
    )

    assert os.path.exists(manager.trade_history_file)
    assert not os.path.exists(os.path.join(os.path.dirname(manager.trade_history_file), "archive"))


# ---------------------------------------------------------------- signals

@pytest.fixture
def bot(tmp_path, monkeypatch):
    monkeypatch.setattr(ZenitramBot, "initialize_exchange", lambda self: None)
    real = main_trading_bot.RiskManager

    def isolated(**kwargs):
        kwargs["trade_history_file"] = str(tmp_path / "trade_history.csv")
        kwargs["risk_state_file"] = str(tmp_path / "risk_state.json")
        return real(**kwargs)

    monkeypatch.setattr(main_trading_bot, "RiskManager", isolated)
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
    # Pin costs so these tests do not depend on the repo's config.json.
    instance.fee_rate = 0.001
    instance.slippage_rate = 0.0003
    return instance


def make_signal(kind=SignalType.BUY, strategy=TradingStrategy.MA_CROSSOVER,
                confidence=0.7, entry=100.0, target_pct=0.05, symbol="BTC/USD"):
    sign = 1 if kind == SignalType.BUY else -1
    return TradingSignal(
        symbol=symbol,
        signal_type=kind,
        strategy=strategy,
        confidence=confidence,
        entry_price=entry,
        stop_loss=entry * (1 - sign * 0.02),
        take_profit=entry * (1 + sign * target_pct),
        timestamp=datetime.now(timezone.utc),
        reasoning=strategy.value,
    )


def test_strength_confidence_is_bounded_and_increasing(bot):
    values = [bot.strength_confidence(x) for x in (-1, 0, 0.5, 1, 5)]
    assert values[0] == values[1] == 0.55
    assert values[-1] == values[-2] == 0.9
    assert values == sorted(values)


def test_rsi_uses_the_configured_period(bot, monkeypatch):
    periods = []

    def fake_rsi(data, period=14):
        periods.append(period)
        return pd.Series([50.0] * len(data), index=data.index)

    monkeypatch.setattr(main_trading_bot.TechnicalIndicators, "rsi", staticmethod(fake_rsi))
    bot.config["strategies"]["rsi"]["period"] = 9
    df = pd.DataFrame({"close": [100.0] * 60, "volume": [1.0] * 60})

    bot.calculate_rsi_signal(df, "BTC/USD")

    assert periods == [9]


def test_deeper_rsi_gives_higher_confidence(bot, monkeypatch):
    def rsi_of(value):
        monkeypatch.setattr(
            main_trading_bot.TechnicalIndicators, "rsi",
            staticmethod(lambda data, period=14: pd.Series([value] * len(data), index=data.index)),
        )
        volume = [1.0] * 59 + [10.0]
        df = pd.DataFrame({"close": [100.0] * 60, "volume": volume})
        return bot.calculate_rsi_signal(df, "BTC/USD")

    mild, deep = rsi_of(28), rsi_of(12)

    assert mild is not None and deep is not None
    assert deep.confidence > mild.confidence
    assert 0.55 <= mild.confidence <= deep.confidence <= 0.9


def test_same_direction_signals_merge_into_one_with_a_bonus(bot):
    weak = make_signal(strategy=TradingStrategy.MEAN_REVERSION, confidence=0.7)
    strong = make_signal(strategy=TradingStrategy.RSI_OVERSOLD, confidence=0.8)

    result = bot.filter_signals([weak, strong])

    assert len(result) == 1
    assert result[0].strategy == TradingStrategy.RSI_OVERSOLD
    assert result[0].confidence == pytest.approx(0.85)
    assert "MEAN_REVERSION" in result[0].reasoning


def test_merge_bonus_is_capped(bot):
    result = bot.filter_signals([
        make_signal(confidence=0.93, strategy=TradingStrategy.MA_CROSSOVER),
        make_signal(confidence=0.92, strategy=TradingStrategy.RSI_OVERSOLD),
    ])
    assert result[0].confidence == pytest.approx(0.95)


def test_equally_confident_opposite_signals_cancel_out(bot):
    result = bot.filter_signals([
        make_signal(SignalType.BUY, confidence=0.7),
        make_signal(SignalType.SELL, confidence=0.7),
    ])
    assert result == []


def test_more_confident_signal_wins_a_conflict(bot):
    result = bot.filter_signals([
        make_signal(SignalType.BUY, confidence=0.7),
        make_signal(SignalType.SELL, confidence=0.8),
    ])
    assert [s.signal_type for s in result] == [SignalType.SELL]


def test_signals_below_min_confidence_are_dropped(bot):
    bot.config["min_confidence"] = 0.65
    assert bot.filter_signals([make_signal(confidence=0.6)]) == []
    assert len(bot.filter_signals([make_signal(confidence=0.7)])) == 1


def test_shorts_can_be_turned_off(bot):
    bot.config["paper_allow_shorts"] = False
    result = bot.filter_signals([
        make_signal(SignalType.SELL, symbol="ETH/USD"),
        make_signal(SignalType.BUY, symbol="SOL/USD"),
    ])
    assert [s.symbol for s in result] == ["SOL/USD"]


def test_cost_filter_skips_trades_that_barely_cover_costs(bot):
    bot.config["min_reward_to_cost_ratio"] = 3
    cheap = make_signal(target_pct=0.002)    # 0.2% target vs ~0.26% costs
    worthwhile = make_signal(target_pct=0.05, symbol="ETH/USD")

    result = bot.filter_signals([cheap, worthwhile])

    assert [s.symbol for s in result] == ["ETH/USD"]


def test_cost_filter_is_off_by_default(bot):
    assert len(bot.filter_signals([make_signal(target_pct=0.002)])) == 1


def test_bot_passes_configured_costs_to_the_risk_manager(bot):
    assert bot.risk_manager.fee_rate == pytest.approx(bot.config["paper_fee_rate"])
    assert bot.risk_manager.maker_fee_rate == pytest.approx(
        bot.config["paper_maker_fee_rate"]
    )
    assert bot.risk_manager.slippage_rate == pytest.approx(
        bot.config["paper_slippage_rate"]
    )


def test_shipped_config_uses_coinbase_intro_tier_fees():
    import json
    config = json.load(open(os.path.join(os.path.dirname(__file__), "..", "config.json")))
    assert config["paper_fee_rate"] == 0.009
    assert config["paper_maker_fee_rate"] == 0.005
