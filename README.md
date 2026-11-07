# ZENITRAM — Kraken signal bot

A signal-only crypto project using Kraken's public candles and one transparent 6-hour long-only trend/pullback rule. It sends Telegram alerts but does not place exchange orders.

- `BUY`: consider opening a spot long. `SELL`: exit or avoid a long—not a short entry.
- Spot is enabled. Margin is separately configured but disabled; no leverage, margin orders, or shorts are implemented.
- “Confidence” is not shown because the rule does not estimate a calibrated probability.

## Run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt     # TA-Lib may require its C library
cp .env.example .env
# Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to .env
python notifier.py test
python signal_bot.py
```

The runner only uses public market data. It does not need or use Kraken API keys. The legacy `dashboard.py` / `main_trading_bot.py` simulator is separate; use `signal_bot.py` for signal-only operation.

## 6-hour rule

1. Completed candle closes above EMA200 and EMA50 is above EMA200.
2. Recent low tests a 1% zone around EMA20; the prior candle closed at/below EMA20, and the latest completed candle reclaims above EMA20.
3. RSI(14) is between 50 and 70.
4. Reference stop is 1.5 ATR below the close; target is 3 ATR above it (2R before costs).
5. Skip BUY when the estimated target reward is less than 2x estimated worst-case round-trip costs.
6. Alert `SELL` (exit/avoid long) when close is below EMA20 and RSI is below 45.

These are initial test parameters, not Kraken-optimized or proven profitable. The backtest and out-of-sample validation should inform future adjustments; avoid tuning repeatedly against the same history.

## Kraken costs

The default assumptions use Kraken Pro's lowest-volume spot tier as a baseline: 0.80% taker and 0.40% maker per trade, plus a configurable 0.05% slippage estimate per fill. The signal cost filter conservatively uses taker fees both ways plus estimated slippage on both fills, approximately 1.7% round trip. Fee schedules and tiers can change; confirm your account's fee schedule on Kraken's official [fee page](https://www.kraken.com/pro/fees), then edit `paper_fee_rate`, `paper_maker_fee_rate`, and `paper_slippage_rate`. Market spread and execution price can add further costs.

## Backtest

```bash
python signal_backtest.py --days 720
```

Reports overall and pair-by-pair trade count, win rate, average R multiple, max drawdown, net P&L and rejected-candidate percentage. It uses public Kraken history and is a simulation—not a forecast. Treat a small sample as inconclusive and assess an untouched time period plus forward paper observation. A cost filter does not guarantee fills or profitability.

## Telegram

BUY messages show pair/timeframe, entry, stop, target, rationale and time. SELL explicitly means “Exit / avoid a long — not a short entry.” Each signal is labeled “signal only”; verify the market and costs before deciding what to do.

## Safety

No real orders, exchange credentials, short-entry alerts, or enabled margin mode are implemented in this signal runner. Educational project; not financial advice.

```bash
pytest
```
