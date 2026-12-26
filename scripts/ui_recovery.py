"""Isolated UI fault injection. No network, microphone or real credentials."""

from pathlib import Path
import os
import sys
import time
from threading import Event
import tempfile
from unittest.mock import patch
import httpx

sys.path.insert(0, str(Path.cwd()))
os.environ["QT_QUICK_BACKEND"] = "software"
os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"
from main import QGuiApplication, QQmlApplicationEngine, QUrl, Bridge, Engine, Store, voice
from PySide6.QtCore import QObject, Qt
from PySide6.QtQuick import QQuickWindow, QQuickItem
from PySide6.QtTest import QTest
from core.routing import Router


def run():
    app = QGuiApplication([])

    def fake(provider):
        return "synthetic" if provider == "openrouter" else ""

    with (
        tempfile.TemporaryDirectory(dir=Path("cache").resolve()) as folder,
        patch("core.engine.credential", fake),
        patch("main.credential", fake),
    ):
        os.environ["QML_DISK_CACHE_PATH"] = folder
        calls = []

        def transport(req):
            calls.append(req.url.host)
            return httpx.Response(
                429, headers={"retry-after": "45", "x-ratelimit-remaining-requests": "0"}
            )

        e = Engine(Store(Path(folder)))
        e.router = Router(httpx.MockTransport(transport))
        b = Bridge(e)
        ui = QQmlApplicationEngine()
        ui.rootContext().setContextProperty("backend", b)
        ui.rootContext().setContextProperty("smokeMode", True)
        ui.load(QUrl.fromLocalFile(str(Path("app/Main.qml").resolve())))
        w = ui.rootObjects()[0]
        assert isinstance(w, QQuickWindow)
        w.setOpacity(1.0)
        w.setProperty("page", "Chat")
        b.tick()
        ready = time.perf_counter()
        QTest.qWait(350)
        app.processEvents()
        print(
            "Startup settle including 350 ms wait",
            round((time.perf_counter() - ready) * 1000, 1),
            flush=True,
        )
        field = w.findChild(QObject, "composer")
        assert isinstance(field, QQuickItem)

        def submit(q):
            field.setProperty("text", q)
            field.forceActiveFocus()
            start = time.perf_counter()
            QTest.keyClick(w, Qt.Key.Key_Return)
            elapsed = (time.perf_counter() - start) * 1000
            app.processEvents()
            b.tick()
            return round(elapsed, 1)

        try:
            print("Greeting dispatch ms", submit("Hello Aarav"))
            assert e.preview and b.last["rememberScope"]
            assert "No history" in b.last["reviewSummary"]
            assert w.grabWindow().save("docs/screens/upgrade/CloudReview.png")
            details = w.findChild(QObject, "exactReview")
            assert details is not None and details.property("visible")
            details.setProperty("checked", True)
            app.processEvents()
            b.act("approve", e.key, "always")
            deadline = time.monotonic() + 5
            while e.future and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            assert not e.future
            b.tick()
            until = e.router.cooldown["openrouter"]
            print("Blocked dispatch ms", submit("Good morning"))
            assert e.router.cooldown["openrouter"] == until and len(calls) == 1
            assert b.last["diagnostics"][0]["cooldown"] > 0 and b.last["state"] == "Idle"
            assert (
                e.s.db.execute("SELECT count(*) FROM tasks WHERE state='provider_wait'").fetchone()[
                    0
                ]
                == 2
            )
            app.processEvents()
            assert w.grabWindow().save("docs/screens/upgrade/Cooldown.png")
            print("Volume review dispatch ms", submit("Set system volume to 50%"))
            assert e.preview and e.preview[2:] == ("volume", "50%")
            b.act("deny", "", "")
            assert len(calls) == 1
            print("Quota and local review passed", flush=True)
            print(e.timings.summary(), flush=True)
            b.act("mute", "", "")
            audio = voice.spoken_attachment("Open calculator", Event())
            with patch("core.voice.record", return_value=audio):
                b.act("record", "windows", "")
                deadline = time.monotonic() + 24
                while b.audio and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.02)
            assert not b.audio and field.property("text").casefold().strip(".") == "open calculator"
            assert not e.preview and not e.future and len(calls) == 1
            print("Windows synthetic transcript reviewed without auto-execution")
        finally:
            b.timer.stop()
            b.monitor.stop()
            b.audio_stop.set()
            w.close()
            b.audio_pool.shutdown()
            e.pool.shutdown()
            e.s.db.close()


if __name__ == "__main__":
    run()
