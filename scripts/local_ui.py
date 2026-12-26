"""Synthetic profile and no AI credentials. --research contacts public documentation."""

from pathlib import Path
import os
import sys
import time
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
    from PySide6.QtCore import QEventLoop, QTimer

    epoch = time.perf_counter()

    def mark(label):
        print(label, round(time.perf_counter() - epoch, 3), flush=True)

    app = QGuiApplication([])
    mark("app")

    def fake(provider):
        return ""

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

        if "--note" in sys.argv:
            import win32gui
            from core import notepad

            original = notepad.visible_windows
            seen = set()

            def trace_note(*args, **kwargs):
                handles = original(*args, **kwargs)
                for h in handles:
                    controls = []

                    def collect(ch, _):
                        if win32gui.IsWindowVisible(ch):
                            controls.append(win32gui.GetClassName(ch))
                        return True

                    win32gui.EnumChildWindows(h, collect, None)
                    snapshot = (
                        h,
                        win32gui.GetForegroundWindow() == h,
                        win32gui.GetWindowText(h).startswith("Note-"),
                        tuple(sorted(set(controls)))[:12],
                    )
                    if snapshot not in seen:
                        print("note diagnostics", snapshot, flush=True)
                        seen.add(snapshot)
                return handles

            notepad.visible_windows = trace_note
        root = Path(folder)
        if "--restart-child" in sys.argv:
            import shutil

            shutil.copyfile(sys.stdin.buffer.read().decode("utf8"), root / "memory.sqlite")
        e = Engine(Store(root))
        e.router = Router(httpx.MockTransport(transport))
        if "--restart-child" not in sys.argv:
            e.s.message("Home", "preference", "Prefered name: Sam")
        b = Bridge(e)
        ui = QQmlApplicationEngine()
        ui.rootContext().setContextProperty("backend", b)
        ui.rootContext().setContextProperty("smokeMode", True)
        ui.load(QUrl.fromLocalFile(str(Path("app/Main.qml").resolve())))
        w = ui.rootObjects()[0]
        assert isinstance(w, QQuickWindow)
        mark("loaded")
        frames = []

        def swapped():
            if not frames:
                frames.append(True)
                mark("frame")

        w.frameSwapped.connect(swapped)
        if "--hidden" not in sys.argv:
            w.setOpacity(1.0)
        w.setProperty("page", "Chat")
        b.tick()
        mark("tick")
        ready = time.perf_counter()
        if "--early" in sys.argv:
            field = w.findChild(QObject, "composer")
            mark("found")
            field.setProperty("text", "Who are you?")
            mark("text")
            field.forceActiveFocus()
            mark("focus")
            QTest.keyClick(w, Qt.Key.Key_Return)
            mark("early Return")
        loop = QEventLoop()
        QTimer.singleShot(350, loop.quit)
        loop.exec()
        mark("timer fired")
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

        from core.desktop import visible_windows, executable
        from core.lifecycle import parse

        cases = [
            "Hello Aarav, who are you?",
            "What is my name?",
            "Remember that my preferred name is Amit.",
            "What is my name?",
            "Tum kaun ho?",
        ]
        if "--restart-child" in sys.argv:
            cases = ["What is my name?"]
        if "--calculator" in sys.argv:
            existing = visible_windows("Calculator", executable("Calculator"), minimized=True)
            if existing:
                assert "--close-test-window" in sys.argv and len(existing) == 1
                from core.lifecycle import identify

                e.windows["Home"] = identify("Calculator", next(iter(existing)))
                cases.append("Close Calculator")
            cases += [
                "Open Calculator",
                "Minimise it",
                "Restore it",
                "Maximise it",
                "Restore it",
                "Activate it",
                "Close it",
            ]
        if "--desktop" in sys.argv:
            cases += [
                "Open VS Code",
                "Minimise VS Code",
                "Restore VS Code",
                'Open Notepad and type "hello Amit"',
            ]
        if "--note" in sys.argv:
            cases += ['Open Notepad and type "hello Amit"']
        if "--research" in sys.argv:
            cases += [
                "Search the internet for Python tutorials",
                "Open the first result",
                "Summarise that page",
                "Open the second result",
                "Compare these sources",
                "Find more results",
            ]
        if "--research" in sys.argv:
            e.router.cooldown["openrouter"] = time.monotonic() + 60
        output = []
        for q in cases:
            if q == "Minimise VS Code":
                QTest.qWait(8500)
            if q.startswith("Open Notepad"):
                w.requestActivate()
                QTest.qWait(250)
            start = time.perf_counter()
            ms = submit(q)
            r = e.s.db.execute(
                "SELECT t.id,t.action,t.state,t.result,u.request FROM tasks t JOIN turns u ON u.task=t.id ORDER BY t.rowid DESC LIMIT 1"
            ).fetchone()
            approved = False
            if e.preview:
                _, _, action, data = e.preview
                if action == "app-window":
                    op, target = parse(data)
                    assert (
                        (
                            target == e.windows["Home"]
                            or (
                                target.app == "VS Code"
                                and target.hwnd == e.windows["Home"].hwnd
                                and target.pid == e.windows["Home"].pid
                            )
                        )
                        and target.app in {"Calculator", "VS Code"}
                        and (op != "close" or target.app == "Calculator")
                        and op in {"minimize", "restore", "close", "maximize", "focus"}
                    )
                elif action == "launch":
                    assert q == "Open " + data and data in {"Calculator", "VS Code"}
                elif action == "notepad-text":
                    assert data == "hello Amit"
                elif "--research" in sys.argv:
                    assert (
                        action == "web-search"
                        and data.lower() in ("python tutorials", "more python tutorials")
                    ) or (action == "browse" and data.startswith("https://docs.python.org/3/"))
                else:
                    raise AssertionError("unexpected review")
                b.act("approve", e.key, "")
                approved = True
            while e.future and time.perf_counter() - start < 40:
                app.processEvents()
                time.sleep(0.01)
            b.tick()
            item = e.s.get(r["id"])
            proof = e.s.db.execute(
                "SELECT level,method FROM evidence WHERE task=?", (r["id"],)
            ).fetchone()
            entry = dict(
                q=q,
                id=r["request"],
                action=item["action"],
                state=item["state"],
                decision="once" if approved else "local",
                summary=(
                    e.s.db.execute(
                        "SELECT summary FROM responses ORDER BY mid DESC LIMIT 1"
                    ).fetchone()
                    or [""]
                )[0]
                if proof
                else "",
                result=item["result"][:150],
                proof=list(proof) if proof else None,
                dispatch_ms=ms,
                elapsed_ms=round((time.perf_counter() - start) * 1000, 1),
                ai_calls=len(calls),
            )
            print(
                q,
                entry["state"],
                entry["elapsed_ms"],
                entry["result"][:64].encode("ascii", "backslashreplace"),
                flush=True,
            )
            if approved:
                import win32gui as gui

                t = e.windows.get("Home")
                if t and gui.IsWindow(t.hwnd):
                    print(
                        "tracked",
                        t.hwnd,
                        gui.GetWindowPlacement(t.hwnd)[1],
                        gui.IsWindowVisible(t.hwnd),
                        gui.GetWindowText(t.hwnd) == t.title,
                        flush=True,
                    )
                for appname in ("Calculator", "VS Code", "Notepad"):
                    for h in visible_windows(appname, executable(appname), minimized=True):
                        print(
                            appname,
                            h,
                            gui.GetClassName(h),
                            gui.GetWindowPlacement(h)[1],
                            gui.GetForegroundWindow() == h,
                            len(gui.GetWindowText(h)),
                            flush=True,
                        )
            output.append(entry)
            assert not calls
        label = (
            "ResearchFlow"
            if "--research" in sys.argv
            else "NoteFlow"
            if "--note" in sys.argv
            else "OfflineFlow"
        )
        if "--restart-child" in sys.argv or "--restart" in sys.argv:
            label = "RestartChild" if "--restart-child" in sys.argv else "RestartParent"
            assert (
                output[-1]["result"] == "Your preferred name is Amit."
                if "--restart-child" in sys.argv
                else "Amit" in output[3]["result"]
            )
        QTest.qWait(150)
        assert w.grabWindow().save("docs/screens/upgrade/" + label + ".png")
        Path("docs/" + label + ".json").write_text(json.dumps(output, indent=2), encoding="utf8")
        b.timer.stop()
        b.monitor.stop()
        w.close()
        e.pool.shutdown()
        e.s.db.close()
        reopened = Store(Path(folder))
        from core.intent import resolve

        assert "Amit" in resolve(reopened, "Home", "What is my name?")[1]
        reopened.db.close()
        print("Reopened with preferred name intact")
        if "--restart" in sys.argv:
            import subprocess

            subprocess.run(
                [sys.executable, __file__, "--restart-child"],
                input=str(root / "memory.sqlite").encode("utf8"),
                check=True,
                timeout=100,
            )


if __name__ == "__main__":
    run()
