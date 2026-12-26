"""Isolated UI fault injection. No network, microphone or real credentials."""

from pathlib import Path
import os
import sys
import time
import hashlib
import json
import tempfile
from unittest.mock import patch
import httpx

sys.path.insert(0, str(Path.cwd()))
os.environ["QT_QUICK_BACKEND"] = "software"
os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"
from main import QGuiApplication, QQmlApplicationEngine, QUrl, Bridge, Engine, Store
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

        revision = hashlib.sha256(
            b"".join(
                p.read_bytes()
                for p in [Path("main.py"), Path("app/Main.qml"), *sorted(Path("core").glob("*.py"))]
            )
        ).hexdigest()[:12]
        results = []
        for q in [
            "Hello Aarav, who are you?",
            "open vs code",
            'open notepad and type "hello Amit"',
            "Search the internet for Python tutorials",
            "open calculator",
            "close calculator",
            "Minimise VS Code",
            "Close it",
            "save my name as Amit",
            "What is my name?",
            "Open the first result",
            "Explain Python functions",
            "Create a calculator website",
            "Restart AaravOS",
        ]:
            start = time.perf_counter()
            ms = submit(q)
            row = e.s.db.execute(
                "SELECT t.id,t.action,t.state,t.result,u.request FROM tasks t JOIN turns u ON u.task=t.id ORDER BY t.rowid DESC LIMIT 1"
            ).fetchone()
            if e.preview:
                b.act("deny", "", "")
                app.processEvents()
            results.append(
                dict(
                    revision=revision,
                    source="QML",
                    text=q,
                    dispatch_ms=ms,
                    elapsed_ms=round((time.perf_counter() - start) * 1000, 1),
                    network=len(calls),
                    decision="denied before execution" if row["state"] == "approval" else "local",
                    **dict(row),
                )
            )
            print(q, row["action"], row["state"], flush=True)
        path = Path("docs") / ("routes-" + revision + ".json")
        path.write_text(json.dumps(results, indent=2), encoding="utf8")
        print(path)
        b.timer.stop()
        b.monitor.stop()
        w.close()
        e.pool.shutdown()
        e.s.db.close()


if __name__ == "__main__":
    run()
