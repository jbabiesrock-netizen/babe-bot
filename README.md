# ZENITRAM — Kraken signal bot

A **signal-only** crypto project that reads public Kraken candles, evaluates a single long-only trend/pullback setup, and can send readable Telegram alerts. It does not submit orders or use exchange credentials. The new runner is separate from the legacy paper-position simulator and dashboard.

- Markets: BTC/USD, ETH/USD, SOL/USD, XRP/USD
- Venue/data: Kraken public OHLCV through `ccxt`
- Signal timeframe: 6 hours (one decision per completed candle; faster is not automatically better)
- Direction: `BUY` means consider opening a long; `SELL` means exit/avoid a long. **No short-entry signals.**
- Separate `spot` and `margin` configuration modes; spot is enabled, margin is deliberately disabled by default. Enabling margin mode does not enable margin orders, leverage, or shorting.
- Telegram delivery is independent from any paper-position simulator.

## Run the signal feed

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt     # TA-Lib may require its C library
cp .env.example .env
# Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to .env if you want alerts
python notifier.py test
python signal_bot.py
```

Only public candles are requested. Never put exchange API keys in `.env` for this runner. `python dashboard.py` and `python main_trading_bot.py` are the older paper-execution application; do not run them alongside `signal_bot.py` unless you intentionally want both applications.

## Signal rule

The first setup is one explicit trend-following pullback rule on completed 6-hour candles:

1. Bullish trend: close above EMA 200 and EMA 50 above EMA 200.
2. A candle in the recent pullback window tests the EMA 20 area; the latest completed candle closes back above EMA 20 after the prior close was at/below it.
3. RSI(14) is above 50 and below 70 for a BUY setup.
4. Initial stop is 1.5 ATR below the reference entry and target is 3 ATR above it (2R before costs).
5. Skip BUY when configured reward-to-cost is below 2. The cost estimate uses the configured Kraken fee and slippage assumptions.
6. A separate `EXIT_LONG` event is reported as `SELL · exit or avoid a long` when the close is below EMA 20 and RSI is below 45. It is never a short entry.

These are experimental rules, not a claim of predictive accuracy. A skipped setup may reflect insufficient history, a condition not met, or the cost filter. “Confidence” has been removed from the new signal format: the rule does not estimate a calibrated probability.

## Spot, margin, and costs

`config.json` selects one `market_mode`. Spot is enabled. Margin is kept as a separate, disabled mode while you review Kraken’s margin instrument availability, collateral, liquidation mechanics, and costs. This version has no order-placement adapter and no short signals in either mode. A SELL alert is an exit/avoid-long notice.

The config uses editable baseline fee/slippage assumptions; Kraken fees depend on your tier, pair, order type, and market conditions. Confirm your own current Kraken schedule and set `paper_fee_rate`, `paper_maker_fee_rate`, and `paper_slippage_rate` accordingly before interpreting cost filters or backtests. The code only estimates costs—it does not guarantee fills or model spread, depth, liquidation, funding, taxes, or outages.

## Historical test and tracking

```bash
python signal_backtest.py --days 720
```

The report includes closed-trade count, win rate, average R multiple, maximum drawdown, net P&L, and percentage rejected by the cost filter. It replays public Kraken history and is a simulation, not a forecast. A small sample is unreliable; compare multiple pairs and use a later untouched date range for out-of-sample checking. Validate assumptions, test forward in paper mode, and do not treat a good backtest as a promise.

The signal runner does not open positions. The previous paper simulator remains separate and can be improved as a distinct feature; signal alerts do not depend on paper trades being accepted. No live order path is implemented here.

## Configuration and logs

- `timeframe`: signal interval; default `6h`.
- `market_mode`: `spot` or `margin`; margin disabled by default.
- `short_entries_enabled`: must remain `false` for this signal runner.
- `stop_atr_multiplier`, `target_atr_multiplier`, pullback/RSI values: explicit rule parameters.
- Fees and slippage: editable to match your own Kraken account and destination execution venue.
- Telegram secrets: `.env` only; `.env` is ignored by git.

Logs are plain-language: each market reports either “no setup,” a signal with its reason and reference levels, or a data issue. Signals are deduplicated by symbol and completed candle while the process runs.

## Tests

```bash
pytest
```

Educational software. Signals are not financial advice or a guarantee of results. Verify every alert independently before taking any action.
