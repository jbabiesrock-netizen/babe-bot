"""Kraken historical long-only signal test with per-market reporting."""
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
    rows = {}
    while since < end:
        batch = exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=720)
        if not batch:
            break
        for row in batch:
            rows[row[0]] = row
        latest = max(row[0] for row in batch)
        if latest < since:
            break
        since = latest + step
        time.sleep(exchange.rateLimit / 1000)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(sorted(rows.values()), columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df.timestamp, unit="ms", utc=True)
    return get_completed_candles(df.set_index("timestamp"), timeframe)


def simulate(df, symbol, timeframe, config):
    trades, candidates, rejected = [], 0, 0
    i = 219
    slip, taker = float(config["paper_slippage_rate"]), float(config["paper_fee_rate"])
    maker = float(config.get("paper_maker_fee_rate", taker))
    while i < len(df) - 1:
        diagnostics = []
        signal = generate_signal(df.iloc[:i + 1], symbol, timeframe, config, diagnostics)
        if diagnostics:
            candidates += len(diagnostics)
            rejected += len(diagnostics)
            i += 1
            continue
        if signal is None or signal.action != "BUY":
            i += 1
            continue
        candidates += 1
        entry = float(df.open.iloc[i + 1])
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
    dd = ((equity.cummax() - equity) / equity.cummax().replace(0, np.nan)).max() * 100
    return {"trades": len(t), "win_rate": float((t.net > 0).mean() * 100),
            "avg_r": float(t.r_multiple.mean()), "max_drawdown_pct": float(dd), "net_pnl": float(t.net.sum())}


def pair_report(trades, counts_by_pair):
    grouped = {}
    for trade in trades:
        grouped.setdefault(trade["symbol"], []).append(trade)
    rows = []
    for symbol, counts in counts_by_pair.items():
        stats = summarize(grouped.get(symbol, []))
        attempted = counts["candidates"]
        rows.append({"pair": symbol, "trades": stats["trades"], "win_rate_pct": stats["win_rate"],
                     "avg_R": stats["avg_r"], "max_drawdown_pct": stats["max_drawdown_pct"],
                     "net_pnl": stats["net_pnl"],
                     "cost_rejected_pct": 100 * counts["rejected"] / max(attempted, 1)})
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--days", type=int, default=720)
    args = parser.parse_args()
    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    ex = ccxt.kraken({"enableRateLimit": True})
    trades, counts = [], {}
    try:
        ex.load_markets()
        supported = getattr(ex, "timeframes", {}) or {}
        if cfg["timeframe"] not in supported:
            raise ValueError(f"Kraken does not support {cfg['timeframe']!r} candles. Supported: {', '.join(supported)}")
        for symbol in cfg["symbols"]:
            if symbol not in ex.markets:
                print(f"Skipping {symbol}: not found in Kraken's ccxt market symbols")
                counts[symbol] = {"candidates": 0, "rejected": 0}
                continue
            print(f"Loading Kraken {symbol} {cfg['timeframe']} candles...")
            frame = fetch_history(ex, symbol, cfg["timeframe"], args.days)
            market_trades, attempted, rejected = simulate(frame, symbol, cfg["timeframe"], cfg)
            trades.extend(market_trades)
            counts[symbol] = {"candidates": attempted, "rejected": rejected}
    finally:
        close = getattr(ex, "close", None)
        if close:
            close()
    stats = summarize(trades)
    attempted = sum(row["candidates"] for row in counts.values())
    rejected = sum(row["rejected"] for row in counts.values())
    print("\nHistorical simulation — not a forecast")
    print(f"Trades: {stats['trades']} | win rate: {stats['win_rate']:.1f}% | avg R: {stats['avg_r']:.2f}")
    print(f"Net P&L: {stats['net_pnl']:+.2f} | max drawdown: {stats['max_drawdown_pct']:.2f}%")
    print(f"Cost / entry rejects: {rejected}/{attempted} ({100 * rejected / max(attempted, 1):.1f}%)")
    print("\nBy pair:")
    report = pair_report(trades, counts)
    if not report.empty:
        print(report.to_string(index=False, formatters={
            "win_rate_pct": "{:.1f}%".format, "avg_R": "{:.2f}".format,
            "max_drawdown_pct": "{:.2f}%".format, "net_pnl": "{:+.2f}".format,
            "cost_rejected_pct": "{:.1f}%".format}))
    if stats["trades"] < 30:
        print("Caution: fewer than 30 trades; results are especially uncertain.")
    print(f"Assumed worst-case round trip: {round_trip_cost_fraction(cfg) * 100:.2f}%. Check your own Kraken fees.")


if __name__ == "__main__":
    main()
