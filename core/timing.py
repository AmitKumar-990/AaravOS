"""Bounded, content-free in-process request diagnostics."""

from collections import OrderedDict
from math import ceil
from time import perf_counter
from threading import Lock


class Timings:
    def __init__(self):
        self.rows: OrderedDict[str, dict[str, float]] = OrderedDict()
        self.lock = Lock()

    def mark(self, key: str, stage: str, at: float | None = None):
        if not key:
            return
        with self.lock:
            self.rows.setdefault(key, {}).setdefault(
                stage, at if at is not None else perf_counter()
            )
            if len(self.rows) > 128:
                self.rows.popitem(last=False)

    def summary(self) -> str:
        with self.lock:
            samples = [r.copy() for r in self.rows.values()]
        lines = []
        for label, start, end in [
            ("Route", "submit", "intent"),
            ("Store", "intent", "stored"),
            ("UI dispatch", "submit", "ack"),
            ("Consent wait", "review", "approved"),
            ("Worker start", "approved", "worker"),
            ("First token", "worker", "first"),
            ("Worker total", "worker", "returned"),
            ("Result dispatch", "returned", "finish"),
            ("Total incl. review", "submit", "done"),
        ]:
            values = sorted(
                (r[end] - r[start]) * 1000
                for r in samples
                if start in r and end in r and r[end] >= r[start]
            )
            if values:
                n = len(values)
                stats = (
                    f"p50 {values[(n - 1) // 2]:.1f} · p95 {values[ceil(0.95 * n) - 1]:.1f} · "
                    if n >= 20
                    else ""
                )
                lines.append(f"{label} ({n})  {stats}max {values[-1]:.1f} ms")
        return "\n".join(lines)
