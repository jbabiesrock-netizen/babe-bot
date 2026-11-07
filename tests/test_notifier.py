import types

import notifier


def test_alert_text_has_the_key_facts():
    text = notifier.format_position_alert(
        "sell", "ETH/USD", 2421.47, 2424.61, 2416.76,
        "MEAN_REVERSION", 0.7, "Mean Reversion: Price 2.63 std above mean",
    )
    for part in ("SELL", "ETH/USD", "2,421.47", "2,424.61", "2,416.76",
                 "MEAN_REVERSION", "70%"):
        assert part in text


def test_no_credentials_means_no_alert(monkeypatch):
    monkeypatch.setenv("NOTIFIER_ALLOW_IN_TESTS", "1")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert notifier.send_alert("hello") is False


def test_placeholder_credentials_are_ignored(monkeypatch):
    monkeypatch.setenv("NOTIFIER_ALLOW_IN_TESTS", "1")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "your_telegram_bot_token_here")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "your_telegram_chat_id_here")
    assert notifier.send_alert("hello") is False


def test_alerts_are_off_during_tests_by_default(monkeypatch):
    monkeypatch.delenv("NOTIFIER_ALLOW_IN_TESTS", raising=False)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    assert notifier.send_alert("hello") is False


class _ImmediateThread:
    def __init__(self, target, args=(), daemon=None):
        self._target, self._args = target, args

    def start(self):
        self._target(*self._args)


def test_alert_is_sent_with_credentials(monkeypatch):
    sent = []
    monkeypatch.setenv("NOTIFIER_ALLOW_IN_TESTS", "1")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(notifier, "threading", types.SimpleNamespace(Thread=_ImmediateThread))
    monkeypatch.setattr(
        notifier, "_call",
        lambda token, method, params=None, timeout=10: sent.append((method, params)) or {"ok": True},
    )
    assert notifier.send_alert("hello") is True
    assert sent[0][0] == "sendMessage"
    assert sent[0][1]["chat_id"] == "42"
    assert sent[0][1]["text"] == "hello"


def test_failed_send_never_raises(monkeypatch):
    monkeypatch.setenv("NOTIFIER_ALLOW_IN_TESTS", "1")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(notifier, "threading", types.SimpleNamespace(Thread=_ImmediateThread))

    def boom(*args, **kwargs):
        raise OSError("network down")

    monkeypatch.setattr(notifier, "_call", boom)
    assert notifier.send_alert("hello") is True
