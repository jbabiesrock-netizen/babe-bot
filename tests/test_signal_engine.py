import json
from pathlib import Path


def test_spot_uses_kraken_lowest_volume_tier_assumptions():
    config_path = Path(__file__).resolve().parents[1] / "config.json"
    with config_path.open(encoding="utf-8") as f:
        config = json.load(f)
    assert config["exchange_id"] == "kraken"
    assert config["timeframe"] == "4h"  # Kraken-supported alternative; no native 6h OHLCV
    assert config["symbols"] == ["BTC/USD", "ETH/USD", "XRP/USD", "SOL/USD"]
    assert config["market_mode"] == "spot"
    assert config["paper_fee_rate"] == 0.008
    assert config["paper_maker_fee_rate"] == 0.004
    assert config["market_modes"]["margin"]["enabled"] is False
    assert config["short_entries_enabled"] is False
