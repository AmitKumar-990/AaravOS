"""Only relative workspace files. No shell, links, absolute paths or overwrite."""

import hashlib
from pathlib import Path
import tempfile
from threading import Event
from zipfile import ZipFile, ZIP_DEFLATED
from .coding import location, validate_path

ACTIONS = {
    "open-document",
    "trash",
    "recover-file",
    "copy",
    "move",
    "archive",
    "extract",
    "duplicates",
    "find",
}


def check(action: str, payload: str) -> list[str]:
    parts = payload.splitlines()
    if action in ("open-document", "trash", "recover-file"):
        document_path(Path("."), payload, validate_only=True)
    elif action in {"duplicates", "find"}:
        if len(parts) != 1 or len(payload) > 80:
            raise ValueError("Use one filename substring")
    elif action in {"move", "copy"}:
        if len(parts) != 2:
            raise ValueError("One source and one destination")
        for name in parts:
            validate_path(name)
    else:
        if not 2 <= len(parts) <= 33 or not parts[0].endswith(".zip") or "/" in parts[0]:
            raise ValueError("Use a simple ZIP name")
        validate_path(parts[0][:-4] + ".txt")
        if action == "extract":
            if len(parts) != 2 or "/" in parts[1]:
                raise ValueError("Use one new folder")
            validate_path(parts[1] + "/x.py")
        else:
            if len(set(p.casefold() for p in parts[1:])) != len(parts) - 1:
                raise ValueError("Duplicate archive entry")
            for p in parts[1:]:
                validate_path(p)
    return parts


def read(path: Path) -> bytes:
    if (
        not path.is_file()
        or path.is_symlink()
        or path.stat().st_nlink != 1
        or path.resolve() != path
        or path.stat().st_file_attributes & 1024
    ):
        raise PermissionError
    with path.open("rb") as src:
        data = src.read(2000001)
    if len(data) > 2000000:
        raise ValueError("2 MB per file limit")
    return data


def write(path: Path, data: bytes) -> None:
    with path.open("xb") as f:
        f.write(data)
    if read(path) != data:
        raise OSError("Readback mismatch")


def document_path(root: Path, name: str, *, validate_only: bool = False) -> Path:
    import re

    if re.fullmatch(r"(?i)[a-z0-9_-]{1,80}\.(?:pdf|docx|xlsx|pptx)", name):
        validate_path(name.split(".")[0] + ".txt")
        target = root / name
        if not validate_only and (
            target.resolve() != target or target.is_symlink() or target.is_junction()
        ):
            raise PermissionError
        return target
    validate_path(name)
    return root / name if validate_only else location(root, name)


def recycle(root: Path, name: str, restore: bool, stop: Event) -> str:
    vault = root.parent / "recovery"
    vault.mkdir(exist_ok=True)
    if vault.resolve() != vault or vault.is_junction() or root.resolve() != root:
        raise PermissionError
    file = document_path(root, name)
    saved = vault / (hashlib.sha256(name.casefold().encode()).hexdigest() + ".bin")
    src, dst = (saved, file) if restore else (file, saved)
    data = read(src)
    if dst.exists() or dst.is_symlink() or dst.resolve() != dst:
        raise FileExistsError("Destination already exists")
    if stop.is_set():
        raise InterruptedError
    src.rename(dst)
    if src.exists() or read(dst) != data:
        raise OSError("Move verification failed")
    return ("Restored " if restore else "Moved to AaravOS recovery: ") + name


def operate(root: Path, action: str, payload: str, stop: Event) -> str:
    first, *args = check(action, payload)
    if action in ("trash", "recover-file"):
        return recycle(root, first, action == "recover-file", stop)
    if action == "open-document":
        import os

        file = document_path(root, first)
        if file.suffix.lower() not in (".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".csv"):
            raise ValueError("Only documents can be opened")
        read(file)
        if stop.is_set():
            raise InterruptedError
        os.startfile(str(file))
        return "I asked Windows to open " + first
    if action in ("copy", "move"):
        src = location(root, first)
        data = read(src)
        dst = location(root, args[0], True)
        if dst.exists():
            raise FileExistsError
        if stop.is_set():
            raise InterruptedError
        if action == "copy":
            write(dst, data)
        else:
            src.rename(dst)
            if read(dst) != data or src.exists():
                raise OSError("Move verification failed")
        return "Verified " + action + " to " + args[0]
    if action in ("find", "duplicates"):
        pending = [root]
        seen: dict[bytes, str] = {}
        matches: list[str] = []
        count = total = 0
        while pending:
            for p in pending.pop().iterdir():
                if stop.is_set():
                    raise InterruptedError
                count += 1
                if count > 2000 or total > 20000000:
                    return "Scan budget reached\n" + "\n".join(matches)
                if p.lstat().st_file_attributes & 1024 or p.resolve() != p:
                    continue
                if p.is_dir():
                    if not p.name.startswith("."):
                        pending.append(p)
                elif first == "*" or first.casefold() in p.name.casefold():
                    rel = p.relative_to(root).as_posix()
                    if action == "find":
                        matches.append(rel)
                    else:
                        try:
                            data = read(location(root, rel))
                        except (ValueError, OSError):
                            continue
                        total += len(data)
                        key = hashlib.sha256(data).digest()
                        if key in seen:
                            matches.append(seen[key] + " = " + rel)
                        else:
                            seen[key] = rel
        return "\n".join(matches) or "No matches"
    archive = root / first
    with tempfile.TemporaryDirectory(dir=root) as temp:
        staging = Path(temp)
        if action == "archive":
            if archive.exists():
                raise FileExistsError
            tmp = staging / first
            with ZipFile(tmp, "x", ZIP_DEFLATED) as z:
                total = 0
                for name in args:
                    if stop.is_set():
                        raise InterruptedError
                    data = read(location(root, name))
                    total += len(data)
                    if total > 8000000:
                        raise ValueError("Archive too large")
                    z.writestr(name, data)
            with ZipFile(tmp) as z:
                if z.testzip():
                    raise OSError("ZIP integrity failed")
            if tmp.stat().st_size > 2000000:
                raise ValueError("Compressed size exceeds import limit")
            tmp.rename(archive)
            return "Verified " + first
        import io

        with ZipFile(io.BytesIO(read(archive))) as z:
            entries = z.infolist()
            if not 1 <= len(entries) <= 32 or sum(i.file_size for i in entries) > 8000000:
                raise ValueError("Archive budget exceeded")
            for item in entries:
                validate_path(item.filename)
                if (
                    item.flag_bits & 1
                    or item.file_size > 2000000
                    or item.external_attr >> 28 not in (0, 8)
                    or item.orig_filename != item.filename
                    or item.compress_type not in (0, 8)
                ):
                    raise ValueError("Unsupported member")
                if stop.is_set():
                    raise InterruptedError
                write(location(staging, item.filename, True), z.read(item))
        target = root / args[0]
        if target.exists() or target.is_junction() or target.is_symlink():
            raise FileExistsError
        staging.rename(target)
        return f"Verified {len(entries)} extracted files"
