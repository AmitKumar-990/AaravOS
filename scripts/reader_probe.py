"""Synthetic recognised commands, real public retrieval and isolated Edge."""

import sys
import time
import tempfile
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from main import QGuiApplication, Bridge, Engine, Store
from core.bot import Bot, Owner


def run():
    app = QGuiApplication([])
    with (
        tempfile.TemporaryDirectory(dir=Path("cache").resolve()) as root,
        patch("main.credential", return_value=""),
        patch("core.engine.credential", return_value=""),
        patch("main.voice.record", side_effect=lambda stop, *args: stop.wait(120) and b""),
        patch("main.voice.speak", return_value=None),
        patch("main.voice.wake", side_effect=lambda stop: stop.wait(120) and False),
    ):
        e = Engine(Store(Path(root)))
        b = Bridge(e)
        b.timer.stop()
        b.monitor.stop()
        try:
            b.act("start", "", "")
            for phrase in (
                "Search the internet for the best free Python tutorials",
                "Open the first result",
                "Read that website",
                "Scroll down",
                "Scroll up",
                "Open the second result",
                "Previous tab",
                "Next tab",
                "Close tab",
            ):
                until = time.monotonic() + 4
                while (b.pending_voice or b.sound_state == "speaking") and time.monotonic() < until:
                    b.tick()
                    time.sleep(0.02)
                started = time.monotonic()
                if b.audio:
                    b.audio_stop.set()
                    b.audio.result(3)
                    b.audio = None
                b.sound_state = "transcribing"
                b.heard(phrase)
                key = e.key
                assert e.preview and e.preview[2] in ("web-search", "browse", "reading-tab"), phrase
                b.act("approve", key, "")
                while e.future and time.monotonic() - started < 35:
                    app.processEvents()
                    b.tick()
                    time.sleep(0.025)
                row = e.s.get(key)
                print(
                    phrase,
                    row["state"],
                    row["result"][:75].encode("ascii", "replace"),
                    round(time.monotonic() - started, 2),
                    flush=True,
                )
                assert row["state"] == "completed"
                if phrase.startswith("Scroll"):
                    assert "scrolled" in row["result"]
            bot = Bot(e, Owner(7, 7), "12345:" + "x" * 30, "Home")
            b.bot = bot
            bot.emergency = lambda: b.act("stop", "", "")
            bot.handle(
                {
                    "update_id": 1,
                    "message": {
                        "date": int(time.time()),
                        "from": {"id": 7, "is_bot": False},
                        "chat": {"id": 7, "type": "private"},
                        "text": "/stopall",
                    },
                }
            )
            e.reader.worker.submit(lambda: None).result(10)
            assert not b.enabled and b.locked and not e.reader.tabs and e.reader.driver is None
            print("Owner stop closed the real browser")
        finally:
            b.act("stop", "", "")
            e.reader.worker.shutdown()
            b.audio_pool.shutdown()
            e.pool.shutdown()
            e.s.db.close()


if __name__ == "__main__":
    run()
