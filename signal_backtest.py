"""Historical Kraken signal test: win rate, average R, drawdown and cost rejects."""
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
    trades, candidates, rejected = [], 0, 0
    i = 219
    cost_fraction = round_trip_cost_fraction(config)
    slip = float(config["paper_slippage_rate"])
    taker = float(config["paper_fee_rate"])
    maker = float(config.get("paper_maker_fee_rate", taker))
    while i < len(df) - 1:
        diagnostics = []
        signal = generate_signal(df.iloc[:i + 1], symbol, timeframe, config, diagnostics)
        if diagnostics:
            candidates += len(diagnostics)
            rejected += len(diagnostics)
            i += 1
            continue
        if signal is None:
            i += 1
            continue
        if signal.action != "BUY":
            i += 1
            continue
        candidates += 1
        entry = float(df.open.iloc[i + 1])
        # Stops/targets retain signal ATR distances but anchor to the next-open fill.
        risk_distance = signal.entry_price - signal.stop_loss
        reward_distance = signal.take_profit - signal.entry_price
        stop, target = entry - risk_distance, entry + reward_distance
        entry_fill = entry * (1 + slip)
        if entry <= 0 or stop <= 0 or not stop < entry_fill < target:
            rejected += 1
            i += 1
            continue

        exit_i, exit_fill, reason = len(df) - 1, float(df.close.iloc[-1]), "End of data"
        for j in range(i + 1, len(df)):
            if df.low.iloc[j] <= stop:
                exit_i, exit_fill, reason = j, stop * (1 - slip), "Stop"
                break
            if df.high.iloc[j] >= target:
                exit_i, exit_fill, reason = j, target, "Target"
                break
        risk_per_unit = entry_fill - stop
        size = min(float(config.get("initial_balance", 10000)) * float(config.get("risk_per_trade", .02)) / risk_per_unit,
                   float(config.get("initial_balance", 10000)) * float(config.get("max_position_size", .1)) / entry_fill)
        gross = (exit_fill - entry_fill) * size
        fees = size * entry_fill * taker + size * exit_fill * (maker if reason == "Target" else taker)
        net = gross - fees
        trades.append({"symbol": symbol, "opened": df.index[i + 1], "closed": df.index[exit_i],
                       "net": net, "r_multiple": net / (risk_per_unit * size), "reason": reason})
        i = max(exit_i, i + 1)
    return trades, candidates, rejected


def summarize(trades):
    if not trades:
        return {"trades": 0, "win_rate": 0.0, "avg_r": 0.0, "max_drawdown_pct": 0.0, "net_pnl": 0.0}
    t = pd.DataFrame(trades).sort_values("closed")
    equity = 10000 + t.net.cumsum()
    drawdown = ((equity.cummax() - equity) / equity.cummax().replace(0, np.nan)).max() * 100
    return {"trades": len(t), "win_rate": float((t.net > 0).mean() * 100),
            "avg_r": float(t.r_multiple.mean()), "max_drawdown_pct": float(drawdown),
            "net_pnl": float(t.net.sum())}


def pair_report(trades, counts_by_pair):
    """Create readable one-row-per-pair metrics, including fee rejects."""
    rows = []
    grouped = {}
    for trade in trades:
        grouped.setdefault(trade["symbol"], []).append(trade)
    for symbol, counts in counts_by_pair.items():
        group = grouped.get(symbol, [])
        stats = summarize(group)
        total = counts["candidates"]
        rows.append({"pair": symbol, "trades": stats["trades"],
                     "win_rate_pct": stats["win_rate"], "avg_R": stats["avg_r"],
                     "max_drawdown_pct": stats["max_drawdown_pct"],
                     "net_pnl": stats["net_pnl"],
                     "cost_rejected_pct": 100 * counts["rejected"] / max(total, 1)})
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--days", type=int, default=720)
    args = parser.parse_args()
    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    ex = ccxt.kraken({"enableRateLimit": True})
    all_trades, counts_by_pair = [], {}
    try:
        for symbol in cfg["symbols"]:
            print(f"Loading Kraken {symbol} {cfg['timeframe']} candles...")
            df = fetch_history(ex, symbol, cfg["timeframe"], args.days)
            trades, candidates, rejected = simulate(df, symbol, cfg["timeframe"], cfg)
            all_trades.extend(trades)
            counts_by_pair[symbol] = {"candidates": candidates, "rejected": rejected}
    finally:
        ex.close()
    stats = summarize(all_trades)
    total_candidates = sum(x["candidates"] for x in counts_by_pair.values())
    total_rejected = sum(x["rejected"] for x in counts_by_pair.values())
    print("\nHistorical simulation (not a forecast)")
    print(f"Trades: {stats['trades']} | win rate: {stats['win_rate']:.1f}% | average R: {stats['avg_r']:.2f}")
    print(f"Net P&L: {stats['net_pnl']:+.2f} | max drawdown: {stats['max_drawdown_pct']:.2f}%")
    print(f"Cost / entry rejects: {total_rejected}/{total_candidates} ({100 * total_rejected / max(total_candidates, 1):.1f}%)")
    if stats["trades"] < 30:
        print("Caution: fewer than 30 trades; results are especially uncertain.")
    report = pair_report(all_trades, counts_by_pair)
    if not report.empty:
        print("\nBy pair:")
        print(report.to_string(index=False, formatters={
            "win_rate_pct": "{:.1f}%".format, "avg_R": "{:.2f}".format,
            "max_drawdown_pct": "{:.2f}%".format, "net_pnl": "{:+.2f}".format,
            "cost_rejected_pct": "{:.1f}%".format,
        }))
    print(f"\nAssumed round-trip cost floor: {round_trip_cost_fraction(cfg) * 100:.2f}% (verify your Kraken tier).")


if __name__ == "__main__":
    main()
