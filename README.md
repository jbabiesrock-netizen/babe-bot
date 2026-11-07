# ZENITRAM 2.0

A paper-trading crypto bot with a live web dashboard. It watches real market
prices, generates signals from six simple strategies, and simulates trades with
risk limits. **No real money is ever used.** Live trading is deliberately
blocked in the code.

- **Pairs:** BTC/USD, ETH/USD, SOL/USD, XRP/USD
- **Data:** public Coinbase candles via `ccxt` (no account needed). Signals come from
  6-hour candles (swing mode); open positions are watched on 1-minute candles
- **Costs:** simulated fees and slippage on every trade (see below)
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
| SCALPING | Move of more than 0.5% over 3 candles on a volume spike. Off by default: it only makes sense on very short candles |

Stop loss is 2x ATR and take profit is 3x ATR. Position size risks up to 2% of
the balance but is capped at 10% of the balance per position.

**Confidence** (0.55 to 0.90) reflects how strong each signal is: how far RSI or
the z-score went past its threshold, how big the volume spike was, whether an EMA
cross agrees with the bigger trend. If several strategies agree on the same pair
and direction, they merge into one signal with a +0.05 bonus. Equally confident
opposite signals cancel out. Signals below `min_confidence` (default 0.6) are
skipped.

## How trades are simulated

| Setting in `config.json` | Default | Meaning |
|---|---|---|
| `paper_fee_rate` | 0.009 | Taker fee per side, as a fraction of trade value. Applies to entries and stop losses |
| `paper_maker_fee_rate` | 0.005 | Maker fee, applies to take-profit orders. If left out, it equals the taker fee |
| `paper_slippage_rate` | 0.0003 | Market orders (entries, stop losses) fill this much worse |
| `paper_allow_shorts` | true | Real spot accounts cannot sell what they do not own. Set false to take BUY signals only |
| `min_confidence` | 0.6 | Skip weaker signals |
| `min_reward_to_cost_ratio` | 0 (off) | Skip trades whose target is less than this many times the round-trip cost |

- Take-profit orders fill at their price. Stop losses and entries slip.
- Stops and targets are checked against each candle's high and low, not only the
  latest price, so a wick between two scans still triggers them. If one candle
  touched both levels, the stop is assumed to have come first.
- `trade_history.csv` records Gross P&L, Fees and the net Profit / Loss.
- The shipped fee settings are Coinbase Advanced's "Intro" tier (0.50% maker,
  0.90% taker). Check your own tier on Coinbase and update both fee settings if
  it changes. Tiers fall as your 30-day trading volume grows.

Not simulated: partial fills, order-book depth, exchange outages, funding fees
on futures, and taxes.

## Swing mode (why candles are 6 hours)

Coinbase's fees (0.5% maker, 0.9% taker at the Intro tier) cost roughly 1.4% to
1.9% per round trip. Trades aiming for 0.3% on 1-minute candles lose before they
start, so the bot now looks for bigger moves:

| Setting | Shipped | Meaning |
|---|---|---|
| `timeframe` | 6h | Candle size for signals. Coinbase offers 1m, 5m, 15m, 30m, 1h, 2h, 6h and 1d (no 4h) |
| `monitor_timeframe` | 1m | Candle size used to watch open positions, so stops react within minutes |
| `stop_atr_multiplier` / `target_atr_multiplier` | 2 / 3 | Stop and target distance, in ATRs |
| `min_reward_to_cost_ratio` | 2 | Skip trades whose target is under 2x the worst-case trading cost |
| `paper_max_signal_age_seconds` | 300 | Only act within 5 minutes of a candle closing |
| `paper_max_entry_deviation_fraction` | 0.003 | Skip if the price already moved more than 0.3% |

A signal is acted on once. If it is stopped out, the bot waits for the next
candle's signal rather than re-entering. The bot must be running when a candle
closes (6-hour candles close at 00:00, 06:00, 12:00 and 18:00 UTC, which is
4 am, 10 am, 4 pm and 10 pm Pacific in winter); if it is asleep then, that trade is skipped.

## Backtesting

`backtest.py` replays real Coinbase history through the bot's own strategies,
fees and slippage. It enters at the next candle's open and assumes the stop hit
first when one candle touched both levels. No account or keys are needed.

```bash
python backtest.py                             # the settings in config.json
python backtest.py --timeframes 1h 6h 1d       # compare candle sizes
python backtest.py --timeframes 6h --sweep     # try other stop and target sizes
```

Read the NET figure and the strategy and pair tables. Results from fewer than
about 30 trades are noise, and a result is only interesting if it holds across
pairs and candle sizes. History is cached in `backtest_data/`; add `--refresh`
to download it again. A good backtest is a reason to paper trade a setup, never
a promise.

## Starting a clean run

Costs change what every trade earns, so old results are not comparable. With the
bot stopped, run `python archive_run.py` once. It moves `trade_history.csv` and
`risk_state.json` into `archive/` (nothing is deleted) and the next start begins
a fresh $10,000 run. A trade journal in an older format is archived
automatically.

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

Educational project. Paper trading is kinder than real trading: it cannot model
every real-world cost or failure. Nothing here is financial advice.
