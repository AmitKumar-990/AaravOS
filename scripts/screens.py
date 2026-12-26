"""Capture only the application's own rendered windows with an empty private test profile."""

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
os.environ["QT_QUICK_BACKEND"] = "software"
os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"

from main import QGuiApplication, QQmlApplicationEngine, QUrl, Store, Engine, Bridge  # noqa: E402


def capture() -> None:
    target = Path("docs/screens/upgrade")
    target.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=Path("cache").resolve()) as folder:
        os.environ["QML_DISK_CACHE_PATH"] = folder
        app = QGuiApplication([])
        with patch("core.engine.credential", return_value=""):
            bridge = Bridge(Engine(Store(Path(folder))))
        ui = QQmlApplicationEngine()
        ui.rootContext().setContextProperty("backend", bridge)
        ui.rootContext().setContextProperty("smokeMode", True)
        ui.load(QUrl.fromLocalFile(str(Path.cwd() / "app" / "Main.qml")))
        from PySide6.QtQuick import QQuickWindow

        window = ui.rootObjects()[0]
        assert isinstance(window, QQuickWindow)
        window.setOpacity(1.0)
        bridge.e.s.message(
            "Home", "preference", "Keep replies concise and use English or Hinglish."
        )
        bridge.e.s.message("Home", "project", "Review the calculator on mobile and desktop.")
        bridge.e.s.message("Home", "user", "What should we check before sharing the calculator?")
        bridge.e.s.message(
            "Home",
            "assistant",
            "Test the four basic operations, decimal input and division by zero. Then check the layout at phone width.",
        )
        bridge.tick()
        bridge.sample()
        bridge.tick()
        for name in [
            "Dashboard",
            "Chat",
            "Memory",
            "Voice Assistant",
            "Settings",
            "Coding Agent",
            "Vision",
            "Telegram",
            "Activity",
        ]:
            window.setProperty("page", name)
            for _ in range(4):
                app.processEvents()
            path = target / (name.replace(" ", "-") + ".png")
            if not window.grabWindow().save(str(path)):
                raise RuntimeError(str(path))
        from PySide6.QtCore import QObject

        window.setProperty("page", "Settings")
        security = window.findChild(QObject, "securityDialog")
        assert security is not None
        from PySide6.QtCore import QMetaObject

        if not QMetaObject.invokeMethod(security, "open"):
            raise RuntimeError("Missing security dialog")
        for _ in range(4):
            app.processEvents()
        if not window.grabWindow().save(str(target / "Security.png")):
            raise RuntimeError("Security capture failed")
        QMetaObject.invokeMethod(security, "close")
        window.setProperty("page", "Dashboard")
        bridge.act("launch", "Calculator", "")
        for _ in range(4):
            app.processEvents()
        if not window.grabWindow().save(str(target / "Review.png")):
            raise RuntimeError("Review capture failed")
        bridge.act("deny", "", "")
        bridge.timer.stop()
        bridge.monitor.stop()
        bridge.e.s.db.close()
        bridge.e.pool.shutdown()
        window.close()


if __name__ == "__main__":
    capture()
