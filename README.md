# ZENITRAM 2.0

A paper-trading crypto bot with a live web dashboard. It watches real market
prices, generates signals from six simple strategies, and simulates trades with
risk limits. **No real money is ever used.** Live trading is deliberately
blocked in the code.

- **Pairs:** BTC/USD, ETH/USD, SOL/USD, XRP/USD
- **Data:** public 1-minute candles from Coinbase via `ccxt` (no account needed)
- **Dashboard:** http://127.0.0.1:8050

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt     # TA-Lib needs the C library: brew install ta-lib
cp .env.example .env                # keep PAPER_TRADING=true
caffeinate -i python dashboard.py   # keeps the Mac awake while it runs
```

Run **only** `python dashboard.py`. It starts the bot and the dashboard together;
also running `main_trading_bot.py` would start a duplicate bot.

Keep the Mac plugged in with the lid open. If the bot stops scanning for more
than `paper_max_scan_gap_seconds` (default 300), the gap guard skips new entries
for that cycle and fills any stop or target that was passed at the planned level.

## Strategies

Each trade records which strategy opened it in `trade_history.csv`.

| Strategy | Idea |
|---|---|
| MA_CROSSOVER | EMA 9/21 and EMA 50/200 crossovers |
| RSI_OVERSOLD / RSI_OVERBOUGHT | RSI beyond 30/70 with volume confirmation |
| BOLLINGER_BREAKOUT | Close outside the Bollinger Bands on high volume |
| MEAN_REVERSION | Price more than 2 standard deviations from its 20-candle mean |
| SCALPING | Move of more than 0.5% over 3 candles on a volume spike |

Stop loss is 2x ATR and take profit is 3x ATR. Position size risks up to 2% of
the balance but is capped at 10% of the balance per position.

## Risk limits (`config.json`)

- Max 3 open positions, one per pair
- Max 10 new trades per rolling hour
- 5% daily loss limit
- Emergency stop at 20% drawdown

## Secrets

Put anything sensitive in `.env` (ignored by git). `.env` overrides `config.json`.
Anything unclear defaults to paper mode.

## Tests

```bash
pytest
```

## Disclaimer

Educational project. Paper results do not include fees, slippage or spreads, so
they overstate what real trading would earn. Nothing here is financial advice.
