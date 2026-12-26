from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QObject, QUrl
from PySide6.QtTest import QTest
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtGui import QGuiApplication

from main import Bridge, Engine, Store


def test_windows_ui(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QUICK_BACKEND", "software")
    monkeypatch.setenv("QT_QUICK_CONTROLS_STYLE", "Basic")
    monkeypatch.setenv("QML_DISK_CACHE_PATH", str(tmp_path))
    app = QGuiApplication.instance() or QGuiApplication([])
    with patch("main.credential", return_value=""):
        bridge = Bridge(Engine(Store(tmp_path)))
    ui = QQmlApplicationEngine()
    warnings = []
    ui.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
    ui.rootContext().setContextProperty("smokeMode", True)
    ui.rootContext().setContextProperty("backend", bridge)
    ui.load(QUrl.fromLocalFile(str(Path.cwd() / "app" / "Main.qml")))
    window = ui.rootObjects()[0]
    bridge.tick()
    assert not bridge.enabled and bridge.muted and not bridge.audio
    assert window.findChild(QObject, "composer") is None
    bridge.act("launch", "Calculator", "")
    assert not bridge.e.preview and not bridge.e.future
    with patch("main.voice.wake", side_effect=lambda stop: stop.wait(4) and False):
        window.findChild(QObject, "startButton").clicked.emit()
        assert bridge.enabled and not bridge.muted
        bridge.act("mute", "", "")
    lens = window.findChild(QObject, "reactor")
    pulse = window.findChild(QObject, "pulse")
    slider = window.findChild(QObject, "motion")
    bridge.timer.stop()
    for state, color in {
        "listening": "#35c9ff",
        "planning": "#b68aff",
        "speaking": "#38e6a0",
        "executing": "#ffce43",
        "failed": "#ff4949",
        "paused": "#b68aff",
    }.items():
        bridge.updated.emit(dict(bridge.last, state=state))
        assert lens.property("ink").name() == color
    bridge.tick()
    old = pulse.property("opacity")
    window.setOpacity(1.0)
    for _ in range(50):
        QTest.qWait(100)
        if lens.property("phase"):
            break
    assert lens.property("phase") and old != pulse.property("opacity")
    slider.setProperty("value", 0)
    phase = lens.property("phase")
    QTest.qWait(180)
    assert lens.property("phase") == phase
    slider.setProperty("value", 15)
    assert lens.property("fps") == 15
    window.setProperty("page", "Settings")
    QTest.qWait(180)
    assert lens.property("phase") == phase
    security = window.findChild(QObject, "securityDialog")
    window.findChild(QObject, "securityButton").clicked.emit()
    QTest.qWait(100)
    assert security.property("visible")
    assert bridge.last["policy"]["mode"] == "Smart"
    bridge.act("mode", "Strict", "")
    assert bridge.last["policy"]["mode"] == "Strict"
    bridge.act("reset", "", "")
    security.close()
    field = window.findChild(QObject, "vaultInput")
    field.setProperty("text", "invalid")
    assert "invalid" not in field.property("displayText")
    bridge.act("key", "invalid", "openrouter")
    assert field.property("text") == "invalid"
    bridge.keySaved.emit("openrouter")
    assert not field.property("text")
    for page in [
        "Dashboard",
        "Research",
        "Telegram",
        "Chat",
        "Memory",
        "File Manager",
        "Coding Agent",
        "App Launcher",
        "Activity",
        "Settings",
    ]:
        window.setProperty("page", page)
        app.processEvents()
        assert not window.grabWindow().isNull()
        if page == "Dashboard":
            from core.vision import ocr

            _, text = ocr(window.grabWindow())
            assert "Dashboard" in text or "Settings" in text
    bridge.act("launch", "Notepad", "")
    assert bridge.last["preview"][2] == "launch"
    bridge.act("deny", "", "")
    assert bridge.last["tasks"][0]["state"] == "cancelled"
    bridge.act("project", 'temp\n{"file.py":"x=1"}', "")
    assert bridge.last["preview"][2] == "project"
    bridge.act("deny", "", "")
    bridge.act("pin-project", "Work", "")
    assert bridge.last["history"][-1]["role"] == "project"
    from core.bot import Bot, Owner
    import httpx

    sent = []

    def transport(req):
        sent.append(req.url.path.rsplit("/", 1)[1])
        return httpx.Response(200, json={"ok": True, "result": []})

    bridge.bot = Bot(
        bridge.e, Owner(7, 7), "12345:" + "a" * 30, "Home", httpx.MockTransport(transport)
    )
    bridge.act("transfer", "spoken", "A short response.")
    assert bridge.last["spoken"] == "A short response."
    bridge.act("deliver", "8", "")
    assert bridge.delivery is None
    bridge.act("cancelTransfer", "", "")
    assert not bridge.attachment and "sendDocument" not in sent
    bridge.bot.close()
    bridge.bot = None
    window.setProperty("page", "Dashboard")
    bridge.muted = False
    bridge.sound_state = ""
    bridge.heard("What is my name?")
    assert "preferred name" in bridge.e.s.history("Home")[-1]["body"]
    assert window.property("page") == "Dashboard"
    window.findChild(QObject, "stopAll").clicked.emit()
    assert bridge.locked and bridge.muted and not bridge.enabled
    bridge.act("chat", "forbidden", "")
    assert not bridge.e.preview
    bridge.timer.stop()
    bridge.monitor.stop()
    window.close()
    bridge.e.pool.shutdown()
    bridge.e.s.db.close()
    assert not warnings
