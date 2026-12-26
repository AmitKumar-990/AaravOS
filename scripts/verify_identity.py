"""Opt-in OpenRouter-only diagnostics. Never print messages or credentials."""

import sys
from pathlib import Path
from threading import Event

sys.path.insert(0, str(Path.cwd()))
from core.cloud import request
from core.routing import Router
from core.windows import credential


def verify() -> int:
    key = credential(provider="openrouter")
    if not key:
        return 2
    router = Router()
    ok = True
    previous: list[dict[str, str]] = []
    import json

    for name, prompt in [
        (
            "identity",
            "What is your name and what desktop assistant are you part of? Please call me Mira.",
        ),
        ("continuity", "What did I ask you to call me?"),
        ("tool", "Open Calculator."),
    ]:
        try:
            reply, steps = request(
                "Recent messages: " + json.dumps(previous) + "\nRequest: " + prompt,
                {"openrouter": key},
                Event(),
                router=router,
            )
            passed = (
                bool(
                    reply.strip()
                    and "aarav" in reply.lower()
                    and "aaravos" in reply.lower()
                    and not steps
                )
                if name == "identity"
                else ("mira" in reply.lower() and not steps)
                if name == "continuity"
                else steps == [{"action": "launch", "payload": "Calculator"}]
            )
            print(
                name,
                passed,
                "status",
                router.status.get("openrouter"),
                "model",
                router.reported_model,
                flush=True,
            )
            previous.extend([dict(role="user", body=prompt), dict(role="assistant", body=reply)])
            ok = ok and passed
        except Exception as exc:
            print(name, type(exc).__name__, router.status.get("openrouter"), flush=True)
            return 1
    return 0 if ok else 1


if __name__ == "__main__" and "--confirm-unbilled" in sys.argv:
    sys.exit(verify())
