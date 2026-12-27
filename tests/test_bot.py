import time
from unittest.mock import patch
import pytest
from core.engine import Engine
from core.bot import Bot, Owner
from core.store import Store


def test_private_chat(tmp_path):
    s = Store(tmp_path)
    e = Engine(s)
    bot = Bot(e, Owner(7, 7), "12345:" + "a" * 30, "Home")

    def msg(i, text, user=7):
        return {
            "update_id": i,
            "message": {
                "from": {"id": user, "is_bot": False},
                "chat": {"id": 7, "type": "private"},
                "text": text,
                "date": int(time.time()),
            },
        }

    with pytest.raises(PermissionError):
        bot.handle(msg(1, "hi", 8))
    bot.handle(msg(2, "hello"))
    assert s.history("Home")[0]["body"] == "hello"
    with (
        patch("core.engine.credential", return_value="test"),
        patch("core.engine.cloud.request", return_value=("answer", [])),
    ):
        e.tick()
        bot.notify()
        assert bot.challenge
        with s.db:
            s.db.execute("UPDATE telegram SET at=0")
        bot.handle(msg(3, "/approve wrong"))
        assert e.preview
        with s.db:
            s.db.execute("UPDATE telegram SET at=0")
        bot.handle(msg(4, "/approve " + bot.challenge[1]))
        e.future.result(3)
        e.tick()
        bot.notify()
        assert bot.out[-1] == "answer"
    bot.close()
    e.pool.shutdown()
    s.db.close()


def test_remote_progress_is_metadata_only(tmp_path):
    from core import plans

    s = Store(tmp_path)
    e = Engine(s)
    bot = Bot(e, Owner(7, 7), "12345:" + "b" * 30, "Home")
    try:
        key = s.enqueue("Home", "chat", "private")
        bot.pending[key] = ""
        s.transition(key, "verifying")
        plans.save(s, key, "private reply", [dict(action="read", payload="private.py")])
        plans.start(s, key)
        e.tick()
        bot.notify()
        assert "0/1 completed 1 approval" in bot.out[-1]
        assert "private" not in str(bot.out)
        assert not bot.challenge
        e.approve(e.key)
        with pytest.raises(FileNotFoundError):
            e.future.result(5)
        e.tick()
        bot.notify()
        assert "failed" in bot.out[-1] and "private" not in str(bot.out)
        assert key not in bot.pending
    finally:
        bot.close()
        e.pool.shutdown()
        s.db.close()


def test_spoken_reply(tmp_path):
    import httpx
    from threading import Event
    from core.voice import spoken_attachment

    stop = Event()
    stop.set()
    with pytest.raises(InterruptedError):
        spoken_attachment("Stop", stop)
    sent = []

    def fake(request):
        assert request.url.path.endswith("/sendDocument")
        assert b"spoken-reply.wav" in request.content and b"RIFF" in request.content
        sent.append(len(request.content))
        return httpx.Response(200, json={"ok": True})

    e = Engine(Store(tmp_path))
    bot = Bot(e, Owner(7, 7), "12345:" + "b" * 30, "Home", httpx.MockTransport(fake))
    try:
        result = bot.pool.submit(
            bot.upload, "spoken-reply.wav", b"Your project is ready for review."
        ).result(20)
        assert "accepted" in result and sent[0] > 3200
    finally:
        bot.close()
        e.pool.shutdown()
        e.s.db.close()


def test_telegram_status_diagnostics():
    import sqlite3
    from concurrent.futures import Future
    from unittest.mock import Mock
    import httpx

    engine = Mock()
    engine.s.db = sqlite3.connect(":memory:")
    bot = Bot(engine, Owner(7, 7), "12345:" + "a" * 30, "Home")
    bot.pool.submit = Mock()
    try:
        for uid, sender, expected in (
            (1, 8, "Sender rejected"),
            (2, 7, "Owner message received"),
            (3, 7, "Filtered"),
        ):
            bot.sending = False
            bot.future = Future()
            bot.future.set_result([{
                "update_id": uid,
                "message": {
                    "from": {"id": sender, "is_bot": False},
                    "chat": {"id": sender, "type": "private"},
                    "date": int(time.time()),
                    "text": "/status",
                },
            }])
            bot.tick()
            assert expected in bot.status
            if uid == 2:
                assert "Remote tasks" in bot.pool.submit.call_args.args[1]
        bot.future = Future()
        bot.future.set_exception(httpx.ReadTimeout("timeout"))
        bot.tick()
        assert "Retrying" in bot.status and not bot.stopped
        bot.retry_at = 0
        bot.future = Future()
        response = httpx.Response(409, request=httpx.Request("POST", "https://example.org"))
        bot.future.set_exception(httpx.HTTPStatusError("hidden", request=response.request, response=response))
        bot.tick()
        assert "409" in bot.status and bot.stopped
    finally:
        bot.close()
        engine.s.db.close()


def test_telegram_clock_skew():
    import sqlite3
    from email.utils import formatdate
    from unittest import TestCase
    from unittest.mock import Mock

    import httpx

    server = 1800000000
    engine = Mock()
    engine.s.db = sqlite3.connect(":memory:")

    def poll(request):
        return httpx.Response(
            200, headers={"Date": formatdate(server, usegmt=True)}, json={"ok": True, "result": []}
        )

    bot = Bot(engine, Owner(7, 7), "12345:" + "a" * 30, "Home", httpx.MockTransport(poll))
    try:
        bot.connected_at -= 20
        bot.activation = time.time() - 20
        bot.http("")
        msg = {
            "from": {"id": 7, "is_bot": False},
            "chat": {"id": 7, "type": "private"},
            "date": server - 2,
            "text": "/status",
        }
        with patch("time.time", return_value=server - 60):
            bot.handle({"update_id": 1, "message": msg})
        assert bot.out.popleft().startswith("Remote tasks")
        engine.s.db.execute("UPDATE telegram SET at=0")
        engine.s.db.commit()
        with TestCase().assertRaises(PermissionError):
            bot.handle({"update_id": 1, "message": msg})
        for age in (30, 125, -20):
            with TestCase().assertRaises(PermissionError):
                bot.handle({"update_id": 2, "message": dict(msg, date=server - age)})
        with patch("time.time", return_value=server + 600):
            bot.handle({"update_id": 3, "message": msg})
        assert bot.out.popleft().startswith("Remote tasks")
    finally:
        bot.close()
        engine.s.db.close()
