"""Isolated QML probe. Only optional synthetic greeting can reach OpenRouter."""

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
os.environ["QT_QUICK_BACKEND"] = "software"
os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"
from main import Bridge, Engine, Store, QGuiApplication, QQmlApplicationEngine, QUrl
from PySide6.QtCore import QObject, Qt
from PySide6.QtTest import QTest
from PySide6.QtQuick import QQuickWindow, QQuickItem


def run():
    with tempfile.TemporaryDirectory(dir=Path("cache").resolve()) as folder:
        os.environ["QML_DISK_CACHE_PATH"] = folder
        app = QGuiApplication([])
        e = Engine(Store(Path(folder)))
        for p in ("groq", "gemini"):
            e.permission("provider:" + p, False)
        b = Bridge(e)
        ui = QQmlApplicationEngine()
        ui.rootContext().setContextProperty("backend", b)
        ui.rootContext().setContextProperty("smokeMode", True)
        ui.load(QUrl.fromLocalFile(str(Path("app/Main.qml").resolve())))
        w = ui.rootObjects()[0]
        assert isinstance(w, QQuickWindow)
        w.setOpacity(1.0)
        w.setProperty("page", "Chat")
        if "--coding" not in sys.argv:
            e.s.message("Home", "preference", "Preferred name - Amit")
            e.s.message("Home", "project", "Private fixture project")
        b.tick()
        QTest.qWait(350)
        composer = w.findChild(QObject, "composer")
        assert isinstance(composer, QQuickItem)
        questions = [
            "Who are you?",
            "What is my name?",
            "Aarav, tum kya kya kar sakte ho?",
            "Tumhara naam kya hai?",
            "मेरा नाम क्या है?",
        ]
        if "--cloud" in sys.argv and e.configured() == ("openrouter",):
            questions.append("Hello Aarav")
        if "--calculator" in sys.argv:
            questions.append("Open Calculator")
        approved = {"Open Calculator": ("launch", "Calculator")}
        if "--editor" in sys.argv and "--desktop" not in sys.argv:
            approved["Open VS Code"] = ("launch", "VS Code")
            questions.append("Open VS Code")
        if "--desktop" in sys.argv:
            approved.update(
                {
                    "Open VS Code": ("launch", "VS Code"),
                    "Open Notepad and type Hello Amit": ("notepad-text", "Hello Amit"),
                    "Set system volume to 50%": ("volume", "50%"),
                }
            )
            questions.extend(list(approved)[1:])
        coding = "Create a modern responsive calculator website using HTML, CSS and JavaScript. Open it in VS Code, run it in the browser, test it and fix any errors."
        if "--coding" in sys.argv:
            assert e.configured() == ("openrouter",)
            questions = [coding]
        for i, q in enumerate(questions):
            if q in approved:
                e.router.cooldown["openrouter"] = time.monotonic() + 30
            composer.setProperty("text", q)
            composer.forceActiveFocus()
            start = time.monotonic()
            QTest.keyClick(w, Qt.Key.Key_Return)
            ack = round((time.monotonic() - start) * 1000, 1)
            app.processEvents()
            row = e.s.db.execute("SELECT * FROM tasks ORDER BY rowid DESC LIMIT 1").fetchone()
            assert row and row["payload"].endswith(approved[q][1] if q in approved else q)
            if e.preview:
                assert (
                    q in ("Hello Aarav", coding)
                    and e.preview[3] == "Recent messages: []\nRequest: " + q
                    and e.routes == ("openrouter",)
                ) or (q in approved and e.preview[2:] == approved[q])
                b.act("approve", e.key, "")
            while e.future and time.monotonic() - start < 65:
                app.processEvents()
                time.sleep(0.01)
            result = e.s.get(row["id"])
            print(
                i,
                ack,
                result["state"],
                round((time.monotonic() - start) * 1000, 1),
                result["result"][:95].encode("ascii", "backslashreplace"),
                flush=True,
            )
            if q == coding and result["state"] == "waiting":
                from core.projects import parse_project

                children = e.s.db.execute(
                    "SELECT t.action,t.payload FROM tasks t JOIN plan_steps p ON t.id=p.child WHERE p.root=? ORDER BY p.position",
                    (row["id"],),
                ).fetchall()
                print("Proposed", [c["action"] for c in children], flush=True)
                assert children[0]["action"] == "project"
                name, files = parse_project(children[0]["payload"])
                assert all(f.endswith((".css", ".js", ".html")) and "/" not in f for f in files)
                assert all(
                    tuple(c) in [("launch", "VS Code"), ("calculator-test", name + "/index.html")]
                    for c in children[1:]
                )
                b.act("start-plan", row["id"], "")
                for c in children:
                    b.tick()
                    assert e.preview and e.preview[2:] == tuple(c)
                    key = e.key
                    b.act("approve", key, "")
                    until = time.monotonic() + 50
                    while e.future and time.monotonic() < until:
                        app.processEvents()
                        time.sleep(0.02)
                    step = e.s.get(key)
                    print(step["action"], step["state"], step["result"][:90], flush=True)
                    if step["state"] != "completed":
                        break
            if i == 4:
                QTest.qWait(100)
                assert w.grabWindow().save("docs/screens/upgrade/LocalChat.png")
        print(
            "health",
            [
                (k, v.get("headers_ms"), v.get("first_ms"), v.get("latency_ms"))
                for k, v in e.router.health.items()
            ],
        )
        print(e.timings.summary())
        b.timer.stop()
        b.monitor.stop()
        w.close()
        e.pool.shutdown()
        e.router.close()
        e.s.db.close()
        app.processEvents()


if __name__ == "__main__":
    if "--desktop" in sys.argv:
        from core.volume import restore_after_test

        with restore_after_test():
            run()
        print("Playback scalar restored and verified")
    else:
        run()
