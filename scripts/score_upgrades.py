"""Conservative supplementary counts. Unassessed rows receive zero credit."""

from collections import Counter
from pathlib import Path
import csv

with (Path(__file__).resolve().parents[1] / "docs/acceptance-upgrades.tsv").open(
    encoding="utf-8-sig", newline=""
) as stream:
    rows = list(csv.DictReader(stream, delimiter="\t"))
assert len(rows) == len({r["ID"] for r in rows}) == 609
assert all(None not in r and None not in r.values() for r in rows)
counts = Counter(r["Implementation status"] for r in rows)
print(counts)
live = counts["Live verified"]
implemented = live + counts["Mock-tested"] + counts["Implemented but untested"]
for label, count in (("Implementation", implemented), ("Live", live)):
    print(label, count, len(rows), f"{count / len(rows):.2%}")
