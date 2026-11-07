# ZENITRAM — Kraken signal bot

A **signal-only** crypto project that reads public Kraken candles, evaluates a single long-only trend/pullback setup, and can send compact Telegram alerts. It does not submit orders or use exchange credentials.

- Markets: BTC/USD, ETH/USD, SOL/USD, XRP/USD
- Data: Kraken public OHLCV through `ccxt`
- Signal timeframe: 6 hours; decisions use completed candles only
- `BUY`: consider opening a spot long. `SELL`: exit or avoid a long. Short-entry alerts are disabled.
- Spot and margin are separate configuration modes. Spot is enabled; margin remains disabled pending separate review.

## Run the signal feed

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt     # TA-Lib may require its C library
cp .env.example .env
# Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to .env if you want alerts
python notifier.py test
python signal_bot.py
```

This runner reads public prices only. It never submits orders. Keep your Kraken API keys out of `.env` for this runner. The older `dashboard.py` and `main_trading_bot.py` remain separate applications with a paper-position simulator; use `signal_bot.py` for the new signal-only path.

## 6-hour Kraken setup

The initial rule is intentionally narrow and explainable—not a claim that the parameters are profitable:

1. Trend: completed candle closes above EMA200 and EMA50 is above EMA200.
2. Pullback: within the recent three candles, a wick tests a 1% zone around EMA20; the latest completed candle closes back above EMA20 after the preceding close was at/below its EMA20.
3. Confirmation: RSI(14) is above 50 and below 70.
4. Reference stop: 1.5 ATR below the signal close. Reference target: 3 ATR above it (2R before costs).
5. Cost filter: skip BUY when estimated reward is less than 2x estimated worst-case round-trip costs.
6. Exit/avoid: alert `SELL` when the close is below EMA20 and RSI(14) is below 45. It never means opening a short.

Kraken-specific starting assumptions in `config.json` use the published spot base-tier example (0.40% maker / 0.80% taker) and a configurable 0.05% slippage estimate. The round-trip rejection filter uses taker fees on both sides plus estimated slippage on both fills: about 1.7% at those assumptions. Your actual tier, order type, pair, spread, and execution can differ. Confirm current fees on Kraken’s official [fee schedule](https://www.kraken.com/pro/fees) and set your own assumptions before interpreting a backtest. The configuration is a cautious starting hypothesis, not a result of parameter optimization.

A historical backtest can help compare the rule with your data, but do not optimize repeatedly on the same history and mistake that for validation. Prefer an untouched later period and forward paper observation. Results can vary by pair and market regime.

## Backtest and pair-by-pair report

```bash
python signal_backtest.py --days 720
```

The report prints overall and per-pair trades, win rate, average R multiple, max drawdown, net P&L, and percentage rejected by the cost/entry checks. Kraken history is used; only public data is needed. The cost-reject percentage is calculated for otherwise-qualified BUY setups, while entry rejects include invalid next-open fills. Fewer than roughly 30 completed trades is a very small sample. Historical simulation is not a forecast.

## Telegram format

A BUY alert is intentionally short: action/pair/timeframe, entry/stop/target references, short rationale, venue/time, and “signal only.” SELL explicitly says “Exit / avoid a long — not a short entry.” No confidence score is shown because this rule does not estimate a calibrated probability. Alerts are generated once per symbol per completed candle while the process runs.

## Spot and margin

`market_mode` selects a distinct mode. Spot is enabled and long-only. Margin mode is disabled by default; enabling a config flag would not add margin orders, leverage, shorting, or liquidation modeling. Any future margin support should get its own instrument mapping, cost model, risk limits, and explicit tests. Neither mode submits orders in this project.

## Tests

```bash
pytest
```

Educational software. Signals are not financial advice or a guarantee of results. Check each alert, its timestamp, and your own execution costs independently.
