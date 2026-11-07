"""Short mobile Telegram alerts."""
import pandas as pd
from datetime import timezone


def _price(value):
    value = float(value)
    return f"{value:,.2f}" if value >= 100 else f"{value:.4f}" if value >= 1 else f"{value:.6f}"


def format_signal_alert(signal, venue="Kraken", market_mode="spot"):
    stamp = pd.Timestamp(signal.timestamp)
    stamp = stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")
    when = stamp.strftime("%d %b %H:%M UTC")
    if signal.action == "BUY":
        return (f"🟢 BUY {signal.symbol} · {signal.timeframe}\n"
                f"Entry {_price(signal.entry_price)} | SL {_price(signal.stop_loss)} | TP {_price(signal.take_profit)}\n"
                f"Trend + EMA20 reclaim · RSI confirmation\n"
                f"Kraken spot · {when} · signal only")
    return (f"🔴 SELL {signal.symbol} · {signal.timeframe}\n"
            f"Exit / avoid long — NOT a short entry\n"
            f"{signal.rationale}\nKraken spot · {when} · signal only")
