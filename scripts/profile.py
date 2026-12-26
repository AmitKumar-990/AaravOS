"""Copy an offline AaravOS profile to an empty private directory for the same Windows user."""

import argparse
import filecmp
from pathlib import Path
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import ExitStack
from PySide6.QtCore import QLockFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.windows import private_root  # noqa: E402


def regular(path: Path) -> None:
    meta = path.lstat()
    if (
        path.resolve() != path
        or meta.st_file_attributes & 1024
        or (path.is_file() and meta.st_nlink != 1)
    ):
        raise PermissionError("Linked or redirected entry")


def copy_profile(source: Path, destination: Path, restore: bool = False) -> Path:
    if not source.is_absolute() or not destination.is_absolute():
        raise ValueError("Use absolute storage roots")
    src = private_root(source)
    if destination.resolve().is_relative_to(src) or src.is_relative_to(destination.resolve()):
        raise ValueError("Choose unrelated locations")
    dst = private_root(destination)
    if dst == src:
        raise ValueError("Same location")
    with ExitStack() as guards:
        for folder in (src, dst):
            lock = QLockFile(str(folder / "instance.lock"))
            if not lock.tryLock(0):
                raise PermissionError("Close AaravOS before copying")
            guards.callback(lock.unlock)
        if any(item.name != "instance.lock" for item in dst.iterdir()):
            raise FileExistsError("Destination must be empty")
        original = src / "memory.sqlite"
        regular(original)
        for suffix in ("-shm", "-wal", "-journal"):
            aux = Path(str(original) + suffix)
            if os.path.lexists(aux):
                regular(aux)
        with tempfile.TemporaryDirectory(dir=dst) as tmp:
            staging = Path(tmp)
            db = staging / "memory.sqlite"
            with ExitStack() as connections:
                reader = sqlite3.connect(original.as_uri() + "?mode=ro", uri=True)
                connections.callback(reader.close)
                writer = sqlite3.connect(db)
                connections.callback(writer.close)
                reader.backup(writer)
                if writer.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Database failed integrity check")
                if restore:
                    with writer:
                        writer.execute(
                            "UPDATE tasks SET state='interrupted',expires=0 WHERE state IN ('queued','approval','planning','executing','verifying')"
                        )
            workspace = src / "workspace"
            if os.path.lexists(workspace):
                regular(workspace)
                pending = [workspace]
                while pending:
                    directory = pending.pop()
                    regular(directory)
                    target = staging / directory.relative_to(src)
                    target.mkdir()
                    for item in directory.iterdir():
                        regular(item)
                        if item.is_dir():
                            pending.append(item)
                        elif item.is_file():
                            output = target / item.name
                            with item.open("rb") as inp, output.open("xb") as out:
                                shutil.copyfileobj(inp, out)
                            if not filecmp.cmp(item, output, shallow=False):
                                raise OSError("Readback mismatch")
                        else:
                            raise ValueError("Unsupported entry")
            if (staging / "workspace").exists():
                (staging / "workspace").rename(dst / "workspace")
            db.rename(dst / "memory.sqlite")
    return dst


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "restore"])
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(copy_profile(args.source, args.destination, args.operation == "restore"))
