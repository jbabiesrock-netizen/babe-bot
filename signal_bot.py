"""Kraken public-market signal publisher. Does not submit exchange orders."""
import argparse
import asyncio
import json
import logging
import os
import time
from typing import Dict

import ccxt
import pandas as pd
from dotenv import load_dotenv

from candlestick_patterns import get_completed_candles, timeframe_to_timedelta
from notifier import format_signal_alert, send_alert
from signal_engine import Signal, generate_signal

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("signal-bot")


class SignalBot:
    def __init__(self, config_path="config.json", exchange=None):
        with open(config_path, encoding="utf-8") as f:
            self.config = json.load(f)
        self.timeframe = self.config.get("timeframe", "6h")
        timeframe_to_timedelta(self.timeframe)
        self.symbols = self.config["symbols"]
        self.exchange = exchange or self._make_exchange()
        self.last_alerted: Dict[str, pd.Timestamp] = {}
        self.counters = {"signals_considered": 0, "cost_filter_rejected": 0}
        mode = self.config.get("market_mode", "spot").lower()
        modes = self.config.get("market_modes", {})
        if mode not in ("spot", "margin") or not modes.get(mode, {}).get("enabled", False):
            raise ValueError(f"Market mode {mode!r} is not enabled in config.json")
        if self.config.get("short_entries_enabled", False):
            raise ValueError("Short entries are intentionally disabled in this signal bot")
        self.market_mode = mode
        log.info("Starting Kraken %s signal feed | %s candles | %d markets | no order API", mode, self.timeframe, len(self.symbols))

    def _make_exchange(self):
        exchange_id = self.config.get("exchange_id", "kraken")
        if exchange_id != "kraken":
            raise ValueError("This signal runner is configured for Kraken public market data only")
        return ccxt.kraken({"enableRateLimit": True})

    async def fetch(self, symbol):
        try:
            rows = await asyncio.to_thread(
                self.exchange.fetch_ohlcv, symbol, self.timeframe,
                None, int(self.config.get("history_candles", 400)),
            )
            if not rows:
                log.warning("%s: Kraken returned no candles", symbol)
                return None
            df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
            return df.set_index("timestamp")
        except Exception as exc:
            log.warning("%s: market data unavailable (%s)", symbol, type(exc).__name__)
            return None

    async def scan_symbol(self, symbol):
        raw = await self.fetch(symbol)
        if raw is None:
            return
        closed = get_completed_candles(raw, self.timeframe, now=pd.Timestamp.now(tz="UTC"))
        if closed.empty:
            log.info("%s: waiting for the first completed %s candle", symbol, self.timeframe)
            return
        signal = generate_signal(closed, symbol, self.timeframe, self.config)
        if signal is None:
            log.info("%s | no setup | last close %s", symbol, f"{closed.close.iloc[-1]:,.6g}")
            return
        self.counters["signals_considered"] += 1
        # Cost rejection is done inside engine; a candidate rejected there is
        # not returned. Backtesting reports the full rejection percentage.
        previous = self.last_alerted.get(symbol)
        if previous is not None and signal.timestamp <= previous:
            log.info("%s | same candle already reported", symbol)
            return
        self.last_alerted[symbol] = signal.timestamp
        message = format_signal_alert(signal, venue="Kraken", market_mode=self.market_mode)
        log.info("SIGNAL | %s | %s | %s | entry %s | %s",
                 signal.action, signal.symbol, signal.timeframe,
                 f"{signal.entry_price:,.6g}", signal.rationale)
        if not send_alert(message):
            log.info("Telegram not configured; signal is in the console log")

    async def run(self):
        interval = max(15, int(self.config.get("scan_interval_seconds", 60)))
        try:
            while True:
                started = time.monotonic()
                for symbol in self.symbols:
                    await self.scan_symbol(symbol)
                    await asyncio.sleep(0.25)
                elapsed = time.monotonic() - started
                await asyncio.sleep(max(1, interval - elapsed))
        finally:
            close = getattr(self.exchange, "close", None)
            if close:
                result = close()
                if asyncio.iscoroutine(result):
                    await result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()
    try:
        asyncio.run(SignalBot(args.config).run())
    except KeyboardInterrupt:
        log.info("Signal feed stopped by user")


if __name__ == "__main__":
    main()
