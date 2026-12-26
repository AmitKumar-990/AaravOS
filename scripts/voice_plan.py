"""One authorised synthetic voice turn. Never execute generated code here."""

import sys
import time
from pathlib import Path
from unittest.mock import patch
from tempfile import mkdtemp

sys.path.insert(0, str(Path.cwd()))
from main import Bridge, Engine, Store, QGuiApplication


def main():
    app = QGuiApplication([])
    root = Path(mkdtemp(prefix="voice-plan-", dir=Path("cache").resolve()))
    e = Engine(Store(root))
    b = Bridge(e)
    prompt = "Create a modern responsive calculator website in a new folder called sumdesk using index.html, style.css and script.js. Open it in VS Code and test it with calculator-test. Keep all three files concise. Implement real arithmetic without eval."
    print("isolated folder", root.name, flush=True)
    try:
        assert e.configured() == ("openrouter",)
        with patch("main.voice.wake", side_effect=lambda stop: stop.wait(70) and False):
            b.act("start", "", "")
            b.heard(prompt)
            assert e.preview and e.preview[2:] == (
                "chat",
                "Recent messages: []\nRequest: " + prompt,
            )
            key = e.key
            b.act("approve", key, "")
            until = time.monotonic() + 62
            while e.future and time.monotonic() < until:
                app.processEvents()
                time.sleep(0.02)
            row = e.s.get(key)
            print(
                "state",
                row["state"],
                "health",
                e.router.status,
                "first_ms",
                e.router.health.get("openrouter", {}).get("first_ms"),
            )
            print(
                "actions",
                [
                    r[0]
                    for r in e.s.db.execute(
                        "SELECT t.action FROM tasks t JOIN plan_steps p ON p.child=t.id WHERE p.root=? ORDER BY p.position",
                        (key,),
                    )
                ],
            )
    finally:
        b.timer.stop()
        b.monitor.stop()
        b.audio_stop.set()
        e.stop.set()
        b.audio_pool.shutdown()
        e.pool.shutdown()
        e.router.close()
        e.s.db.close()


if __name__ == "__main__":
    main()
