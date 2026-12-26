"""Real Qt controls and offline local intents with simulated recognizer output."""

import os
import sys
import time
import tempfile
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import Future

sys.path.insert(0, str(Path.cwd()))
os.environ["QT_QUICK_BACKEND"] = "software"
os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"
from main import Bridge, Engine, Store, QQmlApplicationEngine, QUrl
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QObject, Qt
from PySide6.QtTest import QTest
from PySide6.QtQuick import QQuickWindow
from core.emergency import Hotkey


def run():
    start = time.perf_counter()
    app = QApplication([])
    app.setApplicationName("AaravOS verification")
    target = Path("docs/screens/voice")
    target.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory(dir=Path("cache").resolve()) as folder,
        patch("core.engine.credential", return_value=""),
        patch("main.credential", return_value=""),
        patch("main.voice.wake", side_effect=lambda stop: stop.wait(60) and False),
        patch("main.voice.speak", return_value=None),
        patch("main.voice.record", side_effect=lambda stop, meter, device, duration: stop.wait(60)),
    ):
        os.environ["QML_DISK_CACHE_PATH"] = folder
        e = Engine(Store(Path(folder)))
        b = Bridge(e)
        ui = QQmlApplicationEngine()
        warnings = []
        ui.warnings.connect(lambda rows: warnings.extend(x.toString() for x in rows))
        ui.rootContext().setContextProperty("backend", b)
        ui.rootContext().setContextProperty("smokeMode", True)
        ui.load(QUrl.fromLocalFile(str(Path("app/Main.qml").resolve())))
        w = ui.rootObjects()[0]
        assert isinstance(w, QQuickWindow)
        w.setOpacity(1)
        b.tick()

        def click(name):
            w.findChild(QObject, name).clicked.emit()

        def snap(name):
            QTest.qWait(140)
            assert w.grabWindow().save(str(target / (name + ".png")))

        try:
            assert not b.audio and not b.enabled and not w.findChild(QObject, "composer")
            snap("Standby")
            print("standby usable seconds", round(time.perf_counter() - start, 3), flush=True)
            click("startButton")
            assert b.enabled and b.sound_state == "wake"
            snap("Active")
            click("sidebarToggle")
            assert w.property("compact")
            snap("Collapsed")
            click("sidebarToggle")
            snap("Expanded")
            b.audio_stop.set()
            b.audio.result(3)
            for sentence in ["Remember that my preferred name is Amit.", "What is my name?"]:
                if b.audio:
                    b.audio_stop.set()
                    b.audio.result(3)
                b.audio = Future()
                b.audio.set_result(sentence)
                b.sound_state = "transcribing"
                b.discard = False
                t = time.perf_counter()
                b.tick()
                print("injected ASR ms", round((time.perf_counter() - t) * 1000, 1), flush=True)
                assert w.property("page") == "Dashboard"
            assert "Amit" in e.s.history("Home")[-1]["body"]
            for page in [
                "Chat",
                "Settings",
                "Research",
                "Activity",
                "App Launcher",
                "File Manager",
                "Coding Agent",
                "Telegram",
                "Memory",
            ]:
                w.setProperty("page", page)
                snap("History" if page == "Chat" else page.replace(" ", ""))
            w.setProperty("page", "Dashboard")
            w.resize(920, 600)
            snap("Compact")
            w.showMaximized()
            QTest.qWait(120)
            assert w.windowState() == Qt.WindowState.WindowMaximized
            w.showMinimized()
            QTest.qWait(120)
            assert w.windowState() == Qt.WindowState.WindowMinimized
            w.showNormal()
            queued = e.s.enqueue("Home", "launch", "Calculator")
            t = time.perf_counter()
            click("stopAll")
            print("stop ms", round((time.perf_counter() - t) * 1000, 1), flush=True)
            assert b.locked and not b.enabled and e.s.get(queued)["state"] == "cancelled"
            snap("Stopped")
            click("startButton")
            assert e.s.get(queued)["state"] == "cancelled"
            b.heard("Aarav, emergency stop")
            assert b.locked
            hot = Hotkey(b.halt)
            hot.start()
            hot.ready.wait(1)
            print("global registration", hot.registered, flush=True)
            if hot.registered:
                import ctypes

                click("startButton")
                assert not b.locked
                assert ctypes.windll.user32.PostThreadMessageW(hot.native_id, 0x0312, 1, 0)
                assert e.stop.wait(1)
                for _ in range(50):
                    QTest.qWait(20)
                    if b.locked:
                        break
                assert b.locked
                print("Injected WM_HOTKEY cancelled before Qt resumed and restored standby")
            hot.done.set()
            hot.join(1)
            if "--speech" in sys.argv:
                from core.voice import spoken_attachment
                from threading import Event

                audio = spoken_attachment("Open calculator", Event())
                e.consent.mode = "Strict"
                click("startButton")
                b.audio_stop.set()
                b.audio.result(3)
                b.audio = Future()
                b.audio.set_result(audio)
                b.sound_state = "listening"
                b.discard = False
                b.tick()
                deadline = time.monotonic() + 24
                while not e.preview and time.monotonic() < deadline:
                    QTest.qWait(50)
                assert e.preview and e.preview[2:] == ("launch", "Calculator")
                assert w.property("page") == "Dashboard"
                print("Windows synthetic speech reached exact local Calculator review", flush=True)
                click("stopAll")
            assert not warnings, warnings[:4]
        finally:
            b.act("stop", "", "")
            b.timer.stop()
            b.monitor.stop()
            w.close()
            b.audio_pool.shutdown()
            b.vision_pool.shutdown()
            e.pool.shutdown()
            e.s.db.close()


if __name__ == "__main__":
    run()
