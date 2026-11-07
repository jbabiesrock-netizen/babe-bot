    import json
    import os
    config = json.load(open(os.path.join(os.path.dirname(__file__), "..", "config.json")))
    # The signal runner uses Kraken's base-volume-tier assumptions. These are
    # separate from the historical Coinbase assumptions in this legacy test.
    assert config["exchange_id"] == "kraken"
    assert config["paper_fee_rate"] == 0.008
    assert config["paper_maker_fee_rate"] == 0.004
