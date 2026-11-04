import json
import os

import main_trading_bot


def test_bot_uses_project_root_for_risk_state_file(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({
            "symbols": ["BTC/USD"],
            "timeframe": "1m",
            "risk_per_trade": 0.01,
        }),
        encoding="utf-8",
    )

    captured = {}

    class FakeRiskManager:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(main_trading_bot, "RiskManager", FakeRiskManager)
    monkeypatch.setattr(
        main_trading_bot.QuotexTradingBot,
        "initialize_exchange",
        lambda self: None,
    )
    monkeypatch.chdir(tmp_path)

    main_trading_bot.QuotexTradingBot(config_path=str(config_path))

    project_root = os.path.dirname(os.path.abspath(main_trading_bot.__file__))
    assert captured["risk_state_file"] == os.path.join(
        project_root, "risk_state.json"
    )
    assert captured["trade_history_file"] == os.path.join(
        project_root, "trade_history.csv"
    )
