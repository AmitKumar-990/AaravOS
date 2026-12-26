import httpx
import time
from unittest.mock import patch
from threading import Event

from core.bot import Owner, Bot
from core.voice import wake
from core.engine import Engine
from core.store import Store


def test_bot_media(tmp_path):
    def reply(req):
        if req.url.path.endswith("getFile"):
            return httpx.Response(
                200, json={"result": {"file_path": "voice/file.oga", "file_size": 9}}
            )
        if req.url.path.endswith(".oga"):
            return httpx.Response(200, content=b"OggShello")
        if req.url.host == "api.groq.com":
            assert b"voice.ogg" in req.content
            return httpx.Response(200, json={"text": "hello"})
        assert b"report.txt" in req.content
        return httpx.Response(200, json={"ok": True})

    store = Store(tmp_path)
    e = Engine(store)
    bot = Bot(e, Owner(7, 7), "12345:" + "a" * 30, "home", httpx.MockTransport(reply))
    import pytest

    with pytest.raises(PermissionError):
        bot.handle(
            {
                "update_id": 7,
                "message": {
                    "from": {"id": 7, "is_bot": False},
                    "date": int(time.time()),
                    "chat": {"id": 7, "type": "private"},
                    "voice": {
                        "file_id": "xyz",
                        "duration": 2,
                        "file_size": 9,
                        "mime_type": "audio/ogg",
                    },
                },
            }
        )
    assert "accepted" in bot.upload("report.txt", b"example")
    bot.close()
    store.db.close()
    e.pool.shutdown()


def test_wake_cancel():
    stop = Event()
    stop.set()
    with patch("subprocess.Popen") as start:
        assert not wake(stop)
        start.assert_not_called()
