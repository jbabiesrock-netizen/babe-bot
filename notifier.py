"""Telegram notification helpers; credentials are read from .env."""
import json
import logging
import os
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)
API = "https://api.telegram.org/bot{token}/{method}"


def _credentials():
    if os.getenv("PYTEST_CURRENT_TEST") and not os.getenv("NOTIFIER_ALLOW_IN_TESTS"):
        return None
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id or token.startswith("your_") or chat_id.startswith("your_"):
        return None
    return token, chat_id


def _price(value):
    value = float(value)
    if value >= 100:
        return f"{value:,.2f}"
    if value >= 1:
        return f"{value:.4f}"
    return f"{value:.6f}"


def format_signal_alert(signal, venue="Kraken", market_mode="spot"):
    """Readable signal notice; no confidence/probability claim."""
    action = "BUY · consider opening a spot long" if signal.action == "BUY" else "SELL · exit or avoid a long"
    lines = [
        f"{action}",
        f"Market: {signal.symbol} · {venue} · {market_mode.upper()} · {signal.timeframe}",
        f"Entry reference: {_price(signal.entry_price)}",
    ]
    if signal.stop_loss is not None:
        lines.extend([f"Stop reference: {_price(signal.stop_loss)}", f"Target reference: {_price(signal.take_profit)}"])
    lines.extend([f"Rule: {signal.strategy}", f"Why: {signal.rationale}",
                  f"Completed candle: {signal.timestamp.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
                  "Signal only — no order was placed. Verify price, fees and market availability on your trading platform."])
    return "\n".join(lines)


def format_position_alert(side, symbol, entry, stop, target, strategy, confidence, reason):
    """Legacy paper-trade message retained for the original simulator."""
    direction = "BUY" if str(side).lower() == "buy" else "SELL"
    try:
        score = f"{float(confidence) * 100:.0f}%"
    except (TypeError, ValueError):
        score = "n/a"
    return (f"PAPER POSITION: {direction} {symbol}\nEntry: {_price(entry)}\n"
            f"Stop: {_price(stop)}\nTarget: {_price(target)}\n"
            f"Rule: {strategy} ({score})\nWhy: {reason}\n"
            f"Time: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")


def _call(token, method, params=None, timeout=10):
    url = API.format(token=token, method=method)
    data = urllib.parse.urlencode(params).encode("utf-8") if params else None
    request = urllib.request.Request(url, data=data)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _send(token, chat_id, text):
    try:
        _call(token, "sendMessage", {"chat_id": chat_id, "text": text})
    except urllib.error.HTTPError as e:
        logger.warning("Telegram alert failed: HTTP %s", e.code)
    except Exception as e:
        logger.warning("Telegram alert failed: %s", type(e).__name__)


def send_alert(text):
    creds = _credentials()
    if creds is None:
        return False
    threading.Thread(target=_send, args=(*creds, text), daemon=True).start()
    return True


def _describe_http_error(e):
    try:
        return json.loads(e.read().decode("utf-8")).get("description", "")
    except Exception:
        return ""


def _main(argv):
    command = argv[1] if len(argv) > 1 else ""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token or token.startswith("your_"):
        print("Put your bot token in .env as TELEGRAM_BOT_TOKEN=... first.")
        return 1
    if command == "chatid":
        try:
            result = _call(token, "getUpdates")
        except urllib.error.HTTPError as e:
            print("Telegram said no (HTTP %s): %s" % (e.code, _describe_http_error(e)))
            return 1
        seen = {}
        for update in result.get("result", []):
            message = update.get("message") or update.get("channel_post") or {}
            chat = message.get("chat") or {}
            if "id" in chat:
                seen[chat["id"]] = chat.get("first_name") or chat.get("title") or ""
        if not seen:
            print("No messages found. Message your Telegram bot, then try again.")
            return 1
        for chat_id, name in seen.items():
            print(f"Chat id: {chat_id} ({name})")
        return 0
    if command == "test":
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if not chat_id or chat_id.startswith("your_"):
            print("Put your chat id in .env as TELEGRAM_CHAT_ID=... first.")
            return 1
        try:
            _call(token, "sendMessage", {"chat_id": chat_id, "text": "Test alert from your signal bot. No order was placed."})
        except urllib.error.HTTPError as e:
            print("Telegram said no (HTTP %s): %s" % (e.code, _describe_http_error(e)))
            return 1
        except Exception as e:
            print("Could not reach Telegram:", type(e).__name__)
            return 1
        print("Sent. Check your phone.")
        return 0
    print("Usage: python notifier.py chatid | test")
    return 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
