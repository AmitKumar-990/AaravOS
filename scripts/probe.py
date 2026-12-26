"""Opt-in single-service smoke test. Never includes memory, history, tools or files."""

import argparse
import sys
from pathlib import Path
from threading import Event

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.routing import Router, PROVIDERS  # noqa: E402
from core.windows import credential  # noqa: E402


def probe(name: str, confirmed: bool, router: Router) -> int:
    if not confirmed:
        print("Confirm a dedicated unbilled free account before sending a test.")
        return 2
    key = credential(provider=name)
    if not key:
        print("Missing Windows credential for", name)
        return 2
    try:
        reply, steps = router.send(
            {name: key},
            'Return JSON only with "reply" as a string and "steps" as an empty array.',
            "Set reply to exactly AARAV_OK.",
            Event(),
        )
    except Exception as exc:
        print(name, "failed", router.status.get(name, type(exc).__name__))
        return 1
    passed = reply == "AARAV_OK" and not steps
    print(name, PROVIDERS[name].model, "verified" if passed else "unexpected response")
    return 0 if passed else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=list(PROVIDERS))
    parser.add_argument("--confirm-unbilled", action="store_true")
    args = parser.parse_args()
    sys.exit(probe(args.provider, args.confirm_unbilled, Router()))
