"""Short local synthetic idle sample using an isolated empty profile."""

import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import psutil

sys.path.insert(0, str(Path.cwd()))
if "--gpu" not in sys.argv:
    os.environ["QT_QUICK_BACKEND"] = "software"
os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"

from main import QGuiApplication, QQmlApplicationEngine, QUrl, Store, Engine, Bridge, QTimer  # noqa: E402

with tempfile.TemporaryDirectory(dir=Path("cache").resolve()) as folder:
    os.environ["QML_DISK_CACHE_PATH"] = folder
    app = QGuiApplication([])
    bridge = Bridge(Engine(Store(Path(folder))))
    ui = QQmlApplicationEngine()
    ui.rootContext().setContextProperty("backend", bridge)
    ui.rootContext().setContextProperty("smokeMode", True)
    ui.load(QUrl.fromLocalFile(str(Path.cwd() / "app" / "Main.qml")))
    window: Any = ui.rootObjects()[0]
    started = 0.0
    window.setOpacity(1.0)
    bridge.tick()
    process = psutil.Process()
    frames = []
    from PySide6.QtCore import QObject

    reactor: Any = window.findChild(QObject, "reactor")
    motion: Any = window.findChild(QObject, "motion")
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        motion.setProperty("value", int(sys.argv[1]))
    changes: list[float] = []
    visibility = []
    window.visibilityChanged.connect(lambda value: visibility.append((str(value), len(changes))))
    reactor.phaseChanged.connect(lambda: changes.append(time.monotonic()))
    window.frameSwapped.connect(lambda: frames.append(time.monotonic()))

    def begin():
        global started
        started = time.monotonic()
        changes.clear()
        frames.clear()
        process.cpu_percent()
        QTimer.singleShot(30000 if "--sustain" in sys.argv else 8000, end)

    def end():
        print("renderer", window.rendererInterface().graphicsApi())
        elapsed = time.monotonic() - started
        gaps = sorted((b - a) * 1000 for a, b in zip(changes, changes[1:]))
        if gaps:
            print("largest phase gap ms", round(max(gaps), 1), "visibility changes", visibility)
            print(
                "sample seconds",
                round(elapsed, 2),
                "phase interval p95 ms",
                round(gaps[int(0.95 * len(gaps))], 1),
            )
        print(
            "target",
            reactor.property("fps"),
            "actual phase Hz",
            round(len(changes) / elapsed, 2),
            "swap Hz",
            round(len(frames) / elapsed, 2),
        )
        print(
            "RSS MiB",
            round(process.memory_info().rss / 1048576, 1),
            "CPU percent of one logical processor",
            process.cpu_percent(),
            "frames",
            len(frames),
            "interval seconds",
            round(frames[-1] - frames[0], 2) if frames else 0,
        )
        app.quit()

    QTimer.singleShot(2000, begin)
    app.exec()
    bridge.e.s.db.close()
    bridge.e.pool.shutdown()
