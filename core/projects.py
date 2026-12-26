"""Bounded source inspection, create-only projects, and exact backup selection."""

import ast
import json
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
import psutil

from .coding import location, validate_path, replace


def workers() -> int:
    return (
        2
        if psutil.virtual_memory().available >= 1500 * 1024**2 and psutil.cpu_percent() < 80
        else 1
    )


def parse_project(payload: str) -> tuple[str, dict[str, str]]:
    name, _, raw = payload.partition("\n")
    validate_path(name + "/file.py")
    if "/" in name:
        raise ValueError("One project directory only")

    def unique(pairs):
        if len(set(k.casefold() for k, _ in pairs)) != len(pairs):
            raise ValueError("Duplicate path")
        return dict(pairs)

    files = json.loads(raw, object_pairs_hook=unique)
    if type(files) is not dict or not 1 <= len(files) <= 32:
        raise ValueError("Expected 1–32 files")
    for filename, content in files.items():
        validate_path(name + "/" + filename)
        if type(content) is not str:
            raise ValueError("Expected source text")
    return name, files


def publish(folder: Path, payload: str, stop: Event) -> str:
    name, files = parse_project(payload)
    target = folder / name
    if target.exists() or target.is_symlink() or target.is_junction():
        raise FileExistsError
    with tempfile.TemporaryDirectory(dir=folder) as staging:
        tmp = Path(staging) / name
        tmp.mkdir()
        for filename, content in files.items():
            if stop.is_set():
                raise InterruptedError
            path = location(tmp, filename, True)
            with path.open("xb") as out:
                out.write(content.encode())
            if path.read_bytes() != content.encode():
                raise OSError("Readback mismatch")
        if stop.is_set():
            raise InterruptedError
        tmp.rename(target)  # Windows fails if destination exists.
    return f"Verified {len(files)} files in {name}\n" + "\n".join(files)


def backup_name(value: str) -> str:
    name, ident, suffix = value.rsplit(".", 2)
    validate_path(name)
    if suffix != "bak" or not re.fullmatch("[a-f0-9]{32}", ident):
        raise ValueError("Select a generated backup")
    return name


def restore(folder: Path, value: str) -> str:
    path = location(folder, backup_name(value))
    backup = folder / value
    meta = backup.lstat()
    if (
        backup.resolve() != backup
        or meta.st_nlink != 1
        or meta.st_file_attributes & 1024
        or meta.st_size > 128000
    ):
        raise PermissionError
    return replace(path, backup.read_bytes().decode("utf8"))


def analyze(path: Path) -> str:
    info = f"{path.name} ({path.stat().st_size} bytes)"
    if (
        path.suffix
        in {
            ".js",
            ".mjs",
            ".jsx",
            ".ts",
            ".tsx",
            ".java",
            ".go",
            ".rs",
            ".cs",
            ".php",
            ".kt",
            ".swift",
            ".rb",
            ".ps1",
            ".sql",
        }
        and path.stat().st_size <= 64000
    ):
        names = re.findall(
            r"(?im)^\s*(?:(?:public|private|static|export|default|async|pub|abstract)\s+)*(?:class|interface|function|def|fn|struct|func|fun|enum|type|const|create[ \t]+table)\s+([\w$-]{1,80})",
            path.read_text(encoding="utf8", errors="replace"),
        )
        if names:
            info += " • symbols: " + ", ".join(names[:12])
    if path.suffix == ".py" and path.stat().st_size <= 64000:
        try:
            tree = ast.parse(path.read_bytes())
            names = [
                n.name
                for n in tree.body
                if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            info += " • " + ", ".join(names[:12])
        except (SyntaxError, ValueError, RecursionError):
            info += " • parse failure"
    return info


def outline(folder: Path, name: str, stop: Event) -> str:
    root = location(folder, name + "/file.py").parent
    if not root.is_dir():
        raise ValueError("Unknown project")
    pending = [root]
    files = []
    visited = 0
    while pending and visited < 500:
        directory = pending.pop()
        for path in directory.iterdir():
            if stop.is_set():
                raise InterruptedError
            visited += 1
            if visited > 500:
                break
            if path.is_symlink() or path.is_junction() or path.lstat().st_file_attributes & 1024:
                continue
            if path.is_dir():
                if re.fullmatch(r"[\w-]+", path.name) and path.name not in (
                    "node_modules",
                    "__pycache__",
                ):
                    pending.append(path)
                continue
            try:
                files.append(location(folder, path.relative_to(folder).as_posix()))
            except (ValueError, PermissionError):
                continue
    with ThreadPoolExecutor(workers()) as pool:
        output = [
            str(p.parent.relative_to(folder)) + "/" + detail
            for p, detail in zip(files, pool.map(analyze, files))
        ]
    return ("First 500 entries\n" if visited >= 500 else "") + "\n".join(sorted(output))[:12000]
