import pandas as pd
import pytest

import main_trading_bot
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

    # The bot now anchors production state paths to the repository root.
    # Override RiskManager's paths before construction so tests never load
    # or mutate the user's real paper-trading account state.
    real_risk_manager = main_trading_bot.RiskManager

    def isolated_risk_manager(**kwargs):
        kwargs["trade_history_file"] = str(tmp_path / "trade_history.csv")
        kwargs["risk_state_file"] = str(tmp_path / "risk_state.json")
        return real_risk_manager(**kwargs)

    monkeypatch.setattr(
        main_trading_bot, "RiskManager", isolated_risk_manager
    )

    instance = QuotexTradingBot()
    instance.config["paper_trading"] = True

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
