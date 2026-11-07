"""Historical Kraken signal test: win rate, average R, drawdown, fee rejection.

Example: python signal_backtest.py --days 720
Use out-of-sample dates and verify current Kraken fee tier before relying on results.
"""
import argparse
import json
import time

import ccxt
import numpy as np
import pandas as pd

from candlestick_patterns import get_completed_candles, timeframe_to_timedelta
from signal_engine import generate_signal, round_trip_cost_fraction


def fetch_history(exchange, symbol, timeframe, days):
    step = int(timeframe_to_timedelta(timeframe).total_seconds() * 1000)
    end = exchange.milliseconds()
    since = end - days * 86_400_000
    data = {}
    while since < end:
        batch = exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=720)
        if not batch:
            break
        for row in batch:
            data[row[0]] = row
        latest = max(row[0] for row in batch)
        if latest < since:
            break
        since = latest + step
        time.sleep(exchange.rateLimit / 1000)
    if not data:
        return pd.DataFrame()
    df = pd.DataFrame(sorted(data.values()), columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df.timestamp, unit="ms", utc=True)
    return get_completed_candles(df.set_index("timestamp"), timeframe)


def simulate(df, symbol, timeframe, config):
    trades, considered, rejected = [], 0, 0
    start = max(220, int(config.get("history_candles", 400)) - 1)
    cost_fraction = round_trip_cost_fraction(config)
    i = start
    while i < len(df) - 1:
        signal = generate_signal(df.iloc[:i + 1], symbol, timeframe, config)
        if signal is None:
            i += 1
            continue
        considered += 1
        entry = float(df.open.iloc[i + 1])
        # Keep the signal's absolute stop/target distances around the next-open fill.
        risk_distance = signal.entry_price - signal.stop_loss
        reward_distance = signal.take_profit - signal.entry_price
        stop, target = entry - risk_distance, entry + reward_distance
        if entry <= 0 or stop <= 0:
            i += 1
            continue
        reward_cost = (reward_distance / entry) / cost_fraction if cost_fraction else float("inf")
        if reward_cost < float(config.get("min_reward_to_cost_ratio", 2.0)):
            rejected += 1
            i += 1
            continue
        entry_fill = entry * (1 + float(config["paper_slippage_rate"]))
        exit_i, exit_fill, reason = len(df) - 1, float(df.close.iloc[-1]), "End of data"
        for j in range(i + 1, len(df)):
            if df.low.iloc[j] <= stop:
                exit_i, exit_fill, reason = j, stop * (1 - float(config["paper_slippage_rate"])), "Stop"
                break
            if df.high.iloc[j] >= target:
                exit_i, exit_fill, reason = j, target, "Target"
                break
        size = min(float(config.get("initial_balance", 10000)) * float(config.get("risk_per_trade", .02)) / (entry_fill - stop),
                   float(config.get("initial_balance", 10000)) * float(config.get("max_position_size", .1)) / entry_fill)
        gross = (exit_fill - entry_fill) * size
        fees = size * entry_fill * float(config["paper_fee_rate"]) + size * exit_fill * (float(config.get("paper_maker_fee_rate", config["paper_fee_rate"])) if reason == "Target" else float(config["paper_fee_rate"]))
        net = gross - fees
        trades.append({"symbol": symbol, "opened": df.index[i + 1], "closed": df.index[exit_i], "net": net,
                       "r_multiple": net / ((entry_fill - stop) * size), "reason": reason})
        i = max(exit_i, i + 1)
    return trades, considered, rejected


def summarize(trades):
    if not trades:
        return {"trades": 0, "win_rate": 0.0, "avg_r": 0.0, "max_drawdown_pct": 0.0}
    t = pd.DataFrame(trades).sort_values("closed")
    equity = 10000 + t.net.cumsum()
    peaks = equity.cummax()
    dd = ((peaks - equity) / peaks.replace(0, np.nan)).max() * 100
    return {"trades": len(t), "win_rate": float((t.net > 0).mean() * 100),
            "avg_r": float(t.r_multiple.mean()), "max_drawdown_pct": float(dd),
            "net_pnl": float(t.net.sum())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--days", type=int, default=720)
    args = parser.parse_args()
    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    ex = ccxt.kraken({"enableRateLimit": True})
    all_trades, total_considered, total_rejected = [], 0, 0
    try:
        for symbol in cfg["symbols"]:
            print(f"Loading Kraken {symbol} {cfg['timeframe']} candles...")
            df = fetch_history(ex, symbol, cfg["timeframe"], args.days)
            trades, considered, rejected = simulate(df, symbol, cfg["timeframe"], cfg)
            all_trades.extend(trades)
            total_considered += considered
            total_rejected += rejected
            print(f"{symbol}: {len(trades)} completed simulated trades")
    finally:
        ex.close()
    stats = summarize(all_trades)
    rejected_pct = 100 * total_rejected / max(total_considered + total_rejected, 1)
    print("\nHistorical simulation (not a forecast)")
    print(f"Trades: {stats['trades']} | win rate: {stats['win_rate']:.1f}% | average R: {stats['avg_r']:.2f}")
    print(f"Net P&L: {stats.get('net_pnl', 0):+.2f} | max drawdown: {stats['max_drawdown_pct']:.2f}%")
    print(f"Cost-filter rejects: {total_rejected}/{total_considered + total_rejected} ({rejected_pct:.1f}%)")
    if stats["trades"] < 30:
        print("Caution: fewer than 30 trades; results are especially uncertain.")


if __name__ == "__main__":
    main()
