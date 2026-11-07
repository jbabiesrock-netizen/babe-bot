"""Backtest ZENITRAM's strategies on real Coinbase history.

Uses the bot's own strategy code, signal filtering and fee/slippage settings,
so the result answers: "would these rules have survived Coinbase's fees?"

    python backtest.py                         # config.json settings, 720 days
    python backtest.py --timeframes 6h 1d      # compare candle sizes
    python backtest.py --sweep                 # also try other stop/target sizes

Only public price data is downloaded (no account or keys). Downloads are cached
in backtest_data/ so repeat runs are quick; add --refresh to download again.

How it avoids flattering itself:
  * A signal is read from completed candles only, and the trade enters at the
    NEXT candle's open, plus slippage.
  * Entries and stop losses pay the taker fee and slip; take-profits pay the
    maker fee. These come from config.json, same as paper trading.
  * If one candle touched both the stop and the target, the stop counts first.
  * Results are in-sample. Treat anything with under ~30 trades as noise.
"""

import argparse
import copy
import json
import os
import sys
import time
from typing import Callable, Dict, List, Optional

import numpy as np
import pandas as pd

from candlestick_patterns import get_completed_candles, timeframe_to_timedelta

WINDOW = 201  # candles the live bot hands to its strategies (limit 202 minus the forming one)
CACHE_DIR = "backtest_data"
SWEEP_COMBOS = [(2.0, 3.0), (1.5, 3.0), (2.0, 4.0), (1.5, 4.5), (3.0, 6.0)]


# ------------------------------------------------------------------ data

def fetch_history(exchange, symbol: str, timeframe: str, days: int,
                  pause: float = 0.25) -> pd.DataFrame:
    """Download completed candles, paging 300 at a time."""
    step_ms = int(timeframe_to_timedelta(timeframe).total_seconds() * 1000)
    end = exchange.milliseconds()
    since = end - int(days * 86_400_000)
    rows: Dict[int, list] = {}

    while since < end:
        batch = None
        for attempt in range(3):
            try:
                batch = exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=300)
                break
            except Exception as exc:  # network hiccup: wait and retry
                if attempt == 2:
                    raise
                print(f"  retrying {symbol} {timeframe} after error: {exc}")
                time.sleep(2 * (attempt + 1))
        if not batch:
            break
        fresh = 0
        for row in batch:
            if row[0] not in rows:
                rows[row[0]] = row
                fresh += 1
        if fresh == 0:
            break
        since = max(row[0] for row in batch) + step_ms
        time.sleep(pause)

    df = pd.DataFrame(
        sorted(rows.values()),
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df = df.set_index("timestamp")
    return get_completed_candles(df, timeframe)  # drop the still-forming candle


def load_history(exchange, symbol: str, timeframe: str, days: int,
                 refresh: bool = False) -> pd.DataFrame:
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(
        CACHE_DIR, f"{symbol.replace('/', '-')}_{timeframe}_{days}d.csv"
    )
    if os.path.exists(path) and not refresh:
        return pd.read_csv(path, index_col=0, parse_dates=True)
    print(f"Downloading {symbol} {timeframe} ({days} days)...")
    df = fetch_history(exchange, symbol, timeframe, days)
    df.to_csv(path)
    return df


# ------------------------------------------------------------------ simulation

def simulate(df: pd.DataFrame, symbol: str, signal_fn: Callable,
             fee_rate: float, maker_fee_rate: float, slippage_rate: float,
             balance: float = 10_000.0, risk_fraction: float = 0.02,
             max_position_fraction: float = 0.1, window: int = WINDOW) -> List[dict]:
    """Replay history one candle at a time; one position per symbol."""
    trades: List[dict] = []
    n = len(df)
    lows, highs, closes, opens = (df[c].to_numpy(float) for c in ("low", "high", "close", "open"))
    i = window - 1

    while i < n - 1:
        signals = signal_fn(df.iloc[max(0, i - window + 1): i + 1], symbol)
        if not signals:
            i += 1
            continue
        signal = signals[0]  # the bot ranks by confidence; take the best
        is_buy = signal.signal_type.value.lower() == "buy"
        stop, target = signal.stop_loss, signal.take_profit

        fill = opens[i + 1] * (1 + slippage_rate if is_buy else 1 - slippage_rate)
        in_range = stop < fill < target if is_buy else target < fill < stop
        if not in_range:  # price already jumped past a level: no trade
            i += 1
            continue

        size = min(
            balance * risk_fraction / abs(fill - stop),
            balance * max_position_fraction / fill,
        )

        exit_at, reason, reference = n - 1, "End of data", closes[n - 1]
        for j in range(i + 1, n):
            if is_buy:
                stop_hit, target_hit = lows[j] <= stop, highs[j] >= target
            else:
                stop_hit, target_hit = highs[j] >= stop, lows[j] <= target
            if stop_hit:  # a candle touching both counts as the stop
                exit_at, reason, reference = j, "Stop loss hit", stop
                break
            if target_hit:
                exit_at, reason, reference = j, "Take profit hit", target
                break

        limit_exit = reason == "Take profit hit"
        if limit_exit:
            exit_fill = reference
        else:
            exit_fill = reference * (1 - slippage_rate if is_buy else 1 + slippage_rate)

        gross = (exit_fill - fill) * size if is_buy else (fill - exit_fill) * size
        fees = size * fill * fee_rate + size * exit_fill * (
            maker_fee_rate if limit_exit else fee_rate
        )
        trades.append({
            "symbol": symbol,
            "strategy": signal.strategy.value,
            "side": "buy" if is_buy else "sell",
            "opened": df.index[i + 1],
            "closed": df.index[exit_at],
            "entry": fill,
            "exit": exit_fill,
            "reason": reason,
            "notional": size * fill,
            "gross": gross,
            "fees": fees,
            "net": gross - fees,
        })
        i = max(exit_at, i + 1)

    return trades


# ------------------------------------------------------------------ reporting

def summarize(trades: List[dict]) -> dict:
    if not trades:
        return {"trades": 0, "win_rate": 0.0, "net": 0.0, "gross": 0.0, "fees": 0.0,
                "profit_factor": 0.0, "max_drawdown": 0.0, "avg_net": 0.0}
    t = pd.DataFrame(trades).sort_values("closed")
    wins, losses = t.loc[t.net > 0, "net"], t.loc[t.net < 0, "net"]
    curve = t["net"].cumsum()
    return {
        "trades": len(t),
        "win_rate": float((t.net > 0).mean() * 100),
        "net": float(t.net.sum()),
        "gross": float(t.gross.sum()),
        "fees": float(t.fees.sum()),
        "avg_net": float(t.net.mean()),
        "profit_factor": float(wins.sum() / -losses.sum()) if len(losses) and losses.sum() else float("inf") if len(wins) else 0.0,
        "max_drawdown": float((curve.cummax() - curve).max()),
    }


def table(trades: List[dict], by: str) -> pd.DataFrame:
    if not trades:
        return pd.DataFrame()
    t = pd.DataFrame(trades)
    rows = {key: summarize(group.to_dict("records")) for key, group in t.groupby(by)}
    out = pd.DataFrame(rows).T[["trades", "win_rate", "net", "gross", "fees", "profit_factor"]]
    out["trades"] = out["trades"].astype(int)
    return out.round(2).sort_values("net", ascending=False)


# ------------------------------------------------------------------ wiring to the bot

class _AllowAll:
    def can_open_position(self, symbol, side):
        return True, ""


def make_bot(config: dict, timeframe: str):
    """A bot object with just enough state to generate and filter signals."""
    from main_trading_bot import ZenitramBot

    bot = ZenitramBot.__new__(ZenitramBot)
    bot.config = config
    bot.symbols = config["symbols"]
    bot.timeframe = timeframe
    bot.risk_per_trade = config["risk_per_trade"]
    bot.stop_atr_multiplier = float(config.get("stop_atr_multiplier", 2.0))
    bot.target_atr_multiplier = float(config.get("target_atr_multiplier", 3.0))
    bot.fee_rate = float(config.get("paper_fee_rate", 0.001))
    bot.maker_fee_rate = float(config.get("paper_maker_fee_rate", bot.fee_rate))
    bot.slippage_rate = float(config.get("paper_slippage_rate", 0.0003))
    bot.price_data = {}
    bot.risk_manager = _AllowAll()
    return bot


def bot_signal_fn(bot) -> Callable:
    strategies = [
        bot.calculate_ma_crossover_signal,
        bot.calculate_rsi_signal,
        bot.calculate_bollinger_breakout_signal,
        bot.calculate_mean_reversion_signal,
        bot.calculate_scalping_signal,
    ]

    def generate(window: pd.DataFrame, symbol: str):
        bot.price_data[symbol] = window  # create_signal reads ATR from here
        found = []
        for strategy in strategies:
            try:
                signal = strategy(window, symbol)
            except Exception:
                signal = None
            if signal:
                found.append(signal)
        kept = bot.filter_signals(found)
        kept.sort(key=lambda s: s.confidence, reverse=True)
        return kept

    return generate


def run(config: dict, data: Dict[str, pd.DataFrame], timeframe: str) -> List[dict]:
    bot = make_bot(config, timeframe)
    signal_fn = bot_signal_fn(bot)
    trades: List[dict] = []
    for symbol, df in data.items():
        if len(df) <= WINDOW + 5:
            print(f"  {symbol}: only {len(df)} candles, need more than {WINDOW + 5}; skipped")
            continue
        trades += simulate(
            df, symbol, signal_fn,
            fee_rate=bot.fee_rate, maker_fee_rate=bot.maker_fee_rate,
            slippage_rate=bot.slippage_rate,
            balance=float(config.get("initial_balance", 10_000)),
            risk_fraction=float(config["risk_per_trade"]),
            max_position_fraction=float(config.get("max_position_size", 0.1)),
        )
    return trades


def report(label: str, trades: List[dict], detail: bool) -> None:
    s = summarize(trades)
    print(f"\n=== {label} ===")
    print(f"trades {s['trades']} | win rate {s['win_rate']:.1f}% | "
          f"gross {s['gross']:+.2f} | fees {s['fees']:.2f} | NET {s['net']:+.2f} | "
          f"profit factor {s['profit_factor']:.2f} | worst drawdown {s['max_drawdown']:.2f}")
    if s["trades"] and s["trades"] < 30:
        print("  (fewer than 30 trades: too few to trust)")
    if detail and trades:
        print("\nBy strategy:\n" + table(trades, "strategy").to_string())
        print("\nBy pair:\n" + table(trades, "symbol").to_string())


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--days", type=int, default=720, help="history to test (default 720)")
    parser.add_argument("--timeframes", nargs="+", help="candle sizes, e.g. 1h 6h 1d (default: config)")
    parser.add_argument("--symbols", nargs="+", help="pairs to test (default: config)")
    parser.add_argument("--stop-mult", type=float, help="stop distance in ATRs")
    parser.add_argument("--target-mult", type=float, help="target distance in ATRs")
    parser.add_argument("--min-ratio", type=float, help="min reward-to-cost ratio filter")
    parser.add_argument("--sweep", action="store_true", help="try several stop/target sizes")
    parser.add_argument("--refresh", action="store_true", help="re-download history")
    args = parser.parse_args(argv)

    import ccxt

    with open(args.config) as f:
        base = json.load(f)
    if args.symbols:
        base["symbols"] = args.symbols
    if args.stop_mult:
        base["stop_atr_multiplier"] = args.stop_mult
    if args.target_mult:
        base["target_atr_multiplier"] = args.target_mult
    if args.min_ratio is not None:
        base["min_reward_to_cost_ratio"] = args.min_ratio

    exchange = ccxt.coinbase({"enableRateLimit": True})
    timeframes = args.timeframes or [base["timeframe"]]
    print(f"Fees: taker {base['paper_fee_rate'] * 100:.2f}%, maker "
          f"{base.get('paper_maker_fee_rate', base['paper_fee_rate']) * 100:.2f}%, "
          f"slippage {base['paper_slippage_rate'] * 100:.2f}% per fill")

    for tf in timeframes:
        data = {s: load_history(exchange, s, tf, args.days, args.refresh) for s in base["symbols"]}
        for symbol, df in data.items():
            if len(df) > 1:
                move = (df["close"].iloc[-1] / df["close"].iloc[0] - 1) * 100
                print(f"  {symbol} {tf}: {len(df)} candles, buy-and-hold {move:+.1f}%")
        combos = SWEEP_COMBOS if args.sweep else [
            (float(base.get("stop_atr_multiplier", 2.0)), float(base.get("target_atr_multiplier", 3.0)))
        ]
        for stop_m, target_m in combos:
            cfg = copy.deepcopy(base)
            cfg["stop_atr_multiplier"], cfg["target_atr_multiplier"] = stop_m, target_m
            trades = run(cfg, data, tf)
            report(f"{tf} candles | stop {stop_m}x ATR, target {target_m}x ATR",
                   trades, detail=not args.sweep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
