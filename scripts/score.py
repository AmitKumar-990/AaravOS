"""Compute two strict, equally weighted counts with a fixed denominator."""

from collections import Counter
import csv
from pathlib import Path

TABLE = Path(__file__).resolve().parents[1] / "docs/acceptance.tsv"
IMPLEMENTED = {"Implemented but untested", "Mock-tested", "Live verified"}
VALID = IMPLEMENTED | {"Not implemented", "Partially implemented", "Blocked"}


def score() -> bool:
    with TABLE.open(encoding="utf8") as source:
        rows = list(csv.DictReader(source, delimiter="\t"))
    if len(rows) != 454:
        raise ValueError("Acceptance scope changed. Review the baseline before updating the gate.")
    if len({row["Criterion"] for row in rows}) != len(rows):
        raise ValueError("Duplicate criterion")
    for i, r in enumerate(rows, 1):
        if r["ID"] != f"A{i:03}" or any(not x for x in r.values()):
            raise ValueError(r)
    for key in ("Baseline", "Current"):
        counts = Counter(r[key] for r in rows)
        if counts.keys() - VALID:
            raise ValueError(counts)
        print(key, dict(counts))
        for label, n in (
            ("Implemented", sum(counts[k] for k in IMPLEMENTED)),
            ("Verified", counts["Live verified"]),
        ):
            print(f"{label} {n}/{len(rows)} = {n / len(rows):.2%}")
    return all(r["Current"] == "Live verified" for r in rows)


if __name__ == "__main__":
    import sys

    ready = score()
    if "--release" in sys.argv and not ready:
        raise SystemExit("Release blocked by open acceptance criteria")
