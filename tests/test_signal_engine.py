"""Kraken signal bot setup and initial parameters.

No tuning can be honestly called Kraken-optimal without running and validating
out-of-sample backtests. Keep these interpretable 6h values as hypotheses.
"""
import json


def test_spot_uses_kraken_lowest_volume_tier_assumptions():
    with open("config.json", encoding="utf-8") as f:
        config = json.load(f)
    assert config["exchange_id"] == "kraken"
    assert config["timeframe"] == "6h"
    assert config["market_mode"] == "spot"
    assert config["paper_fee_rate"] == 0.008  # taker assumption, base tier
    assert config["paper_maker_fee_rate"] == 0.004  # maker assumption, base tier
    assert config["market_modes"]["margin"]["enabled"] is False
    assert config["short_entries_enabled"] is False
