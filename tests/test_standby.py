import time
from threading import Event
import pytest
from core.bot import Bot, Owner
from core.engine import Engine
from core.store import Store
from core.intent import resolve
from core.tools import run
from core.results import verify


def test_offline_workspace(tmp_path):
    s = Store(tmp_path)
    for command, expected in [
        ("Make a folder named Notes", "mkdir"),
        ("Create file Notes/a.txt containing hello", "create"),
        ("Read file Notes/a.txt", "read"),
        ("Edit Notes/a.txt with text changed", "edit"),
        ("Rename Notes/a.txt to Notes/b.txt", "move"),
        ("Copy Notes/b.txt to copy.txt", "copy"),
        ("Move copy.txt to Notes/c.txt", "move"),
        ("Find file c.txt", "find"),
    ]:
        action, data = resolve(s, "Home", command)
        assert action == expected
        result = run(tmp_path, action, data, Event())
        verify(tmp_path, action, data, result)
    assert (tmp_path / "workspace/Notes/c.txt").read_text() == "changed"
    assert (
        resolve(s, "Home", "Search the internet for the best free Python tutorials")[0]
        == "web-search"
    )
    assert resolve(s, "Home", "Could you turn up the volume please?") == ("volume", "+5")
    e = Engine(s)
    for _ in range(2):
        e.converse("Home", "Set a timer for 5 seconds", "same-event")
    assert s.db.execute("SELECT count(*) FROM tasks WHERE action='remind'").fetchone()[0] == 1
    e.pool.shutdown()
    s.db.close()


def test_stop_owner_only(tmp_path):
    s = Store(tmp_path)
    e = Engine(s)
    bot = Bot(e, Owner(7, 7), "12345:" + "b" * 30, "Home")

    def update(i, text, sender=7):
        return {
            "update_id": i,
            "message": {
                "from": {"id": sender, "is_bot": False},
                "chat": {"id": 7, "type": "private"},
                "text": text,
                "date": int(time.time()),
            },
        }

    bot.handle(update(1, "Open Calculator"))
    key = next(iter(bot.pending))
    assert key not in e.consent.local
    with pytest.raises(PermissionError):
        bot.handle(update(2, "/stopall", 8))
    assert not bot.stopped
    bot.handle(update(3, "/stopall"))
    assert bot.stopped and s.get(key)["state"] == "cancelled"
    with pytest.raises(PermissionError):
        bot.handle(update(4, "/start"))
    e.pool.shutdown()
    s.db.close()


def test_site_and_settings_scope(tmp_path):
    from unittest.mock import patch
    from core.tools import validate

    s = Store(tmp_path)
    for text, url in [
        ("Turn off wifi", "ms-settings:network-wifi"),
        ("Open YouTube", "https://www.youtube.com/"),
    ]:
        action, payload = resolve(s, "Home", text)
        assert payload == url
        with patch("os.startfile") as opened:
            dispatched = run(tmp_path, action, payload, Event())
            opened.assert_called_once_with(url)
            assert verify(tmp_path, action, payload, dispatched).evidence.level == "dispatched"
        with pytest.raises(ValueError):
            validate(action, "file:///C:/untrusted.exe")
    s.db.close()
