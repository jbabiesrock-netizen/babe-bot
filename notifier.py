"""Telegram alerts for the paper trading bot.

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from .env. If either is missing
(or still a placeholder) alerts are simply off. Sending happens in a background
thread, so a slow or failed send can never stall the trading loop. Alerts are
never sent while pytest is running.

Helper commands (run from the babe-bot folder):
    python notifier.py chatid   # shows your chat id after you message the bot
    python notifier.py test     # sends a test message
"""
import json
import logging
import os
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

API = "https://api.telegram.org/bot{token}/{method}"


def _credentials():
    """Return (token, chat_id), or None when alerts are off."""
    if os.getenv("PYTEST_CURRENT_TEST") and not os.getenv("NOTIFIER_ALLOW_IN_TESTS"):
        return None
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return None
    if token.startswith("your_") or chat_id.startswith("your_"):
        return None
    return token, chat_id


def _price(value):
    value = float(value)
    if value >= 100:
        return f"{value:,.2f}"
    if value >= 1:
        return f"{value:.4f}"
    return f"{value:.6f}"


def format_position_alert(side, symbol, entry, stop, target, strategy,
                          confidence, reason):
    direction = "BUY" if str(side).lower() == "buy" else "SELL"
    try:
        conf = f"{float(confidence) * 100:.0f}%"
    except (TypeError, ValueError):
        conf = "n/a"
    return (
        f"PAPER SIGNAL: {direction} {symbol}\n"
        f"Entry:  {_price(entry)}\n"
        f"Stop:   {_price(stop)}\n"
        f"Target: {_price(target)}\n"
        f"Rule: {strategy} ({conf})\n"
        f"Why: {reason}\n"
        f"Time: {datetime.now().strftime('%b %d, %I:%M:%S %p')}"
    )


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
    except Exception as e:  # never let an alert break the bot
        logger.warning("Telegram alert failed: %s", type(e).__name__)


def send_alert(text):
    """Send in the background. Returns False when alerts are off."""
    creds = _credentials()
    if creds is None:
        return False
    token, chat_id = creds
    threading.Thread(target=_send, args=(token, chat_id, text), daemon=True).start()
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
                name = chat.get("first_name") or chat.get("title") or ""
                seen[chat["id"]] = name
        if not seen:
            print("No messages found. Open your bot in Telegram, send it any "
                  "message (like hi), then run this again.")
            return 1
        for chat_id, name in seen.items():
            print(f"Chat id: {chat_id}   ({name})")
        return 0

    if command == "test":
        creds = _credentials()
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if not chat_id or chat_id.startswith("your_"):
            print("Put your chat id in .env as TELEGRAM_CHAT_ID=... first.")
            return 1
        try:
            _call(token, "sendMessage",
                  {"chat_id": chat_id, "text": "Test alert from your trading bot. It works."})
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
