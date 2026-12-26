"""Explicitly invoked checks using only an isolated test profile and reviewed synthetic prompts."""

from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path.cwd()))
from core.engine import Engine
from core.store import Store
from core.volume import endpoint


def exercise():
    if "--volume" in sys.argv:
        print(endpoint(0, trial=True), flush=True)
    with tempfile.TemporaryDirectory(dir=Path("cache").resolve()) as d:
        e = Engine(Store(Path(d)))
        try:
            for p in ("gemini", "groq"):
                e.permission("provider:" + p, False)
            e.s.message(
                "Home",
                "preference",
                "Preferred name - Amit. Communication style - Natural, friendly and intelligent.",
            )
            for i, prompt in enumerate(
                [
                    "Hello Aarav",
                    "Who are you?",
                    "What is my name?",
                    "What is my name?",
                    "Aarav, tum kya kya kar sakte ho?",
                ]
            ):
                if i == 3:
                    e.pool.shutdown()
                    e.s.db.close()
                    e = Engine(Store(Path(d)))
                key = e.submit("Home", "chat", prompt, local=True)
                e.tick()
                if e.preview:
                    assert e.routes == ("openrouter",)
                    e.approve(key, "always" if i == 0 else "once")
                if not e.future:
                    print(i, "waiting", flush=True)
                    break
                try:
                    answer, steps = e.future.result(80)
                except Exception as exc:
                    print(i, type(exc).__name__, e.router.status.get("openrouter"), flush=True)
                    e.tick()
                    break
                e.tick()
                assert not steps
                print(i, answer.encode("ascii", "backslashreplace")[:360], flush=True)
            print(
                "User turns",
                e.s.db.execute("SELECT count(*) FROM messages WHERE role='user'").fetchone()[0],
            )
        finally:
            e.pool.shutdown()
            e.s.db.close()


if __name__ == "__main__" and "--approved-test" in sys.argv:
    exercise()
