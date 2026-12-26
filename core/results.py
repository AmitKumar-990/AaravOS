"""Worker-side postconditions. Persist evidence metadata, never a second copy of tool data."""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal
import json
import re
from .registry import registry


@dataclass(frozen=True)
class Evidence:
    action: str
    scope: str
    level: Literal["verified", "reported", "dispatched"]
    check: str
    size: int


class Output(str):
    evidence: Evidence
    target: object = None


def verify(root: Path, action: str, payload: str, text: str) -> Output:
    tool = registry.require(action)
    if not isinstance(text, str):
        raise ValueError("Expected textual result")
    workspace = root / "workspace"
    level: Literal["verified", "reported", "dispatched"] = "verified"
    check = tool.verification
    if action == "notepad-text":
        if not re.fullmatch(r"Verified Notepad text in Note-[0-9a-f]{32}\.txt \(unsaved\)", text):
            raise ValueError("No Notepad evidence")
        check = "focused-control-text-readback"
    elif action == "web-search":
        from .browser import report_links

        sources = report_links(text)
        if not sources or not all(
            re.fullmatch(r"https://docs\.python\.org/3/tutorial/[a-z0-9_-]+\.html", url)
            for url in sources
        ):
            raise ValueError("Invalid tutorial sources")
        check = "tutorial-index-links"
    elif action == "calculator-test":
        if text != "Verified 7+5=12 at 375px and 9-6=3 at 1280px":
            raise ValueError("Missing browser checks")
        check = "browser-arithmetic-and-width"
    elif action == "clipboard":
        if text != "Verified clipboard text replacement":
            raise ValueError("Missing clipboard readback")
        check = "clipboard-unicode-readback"
    elif action == "mkdir":
        from .coding import location

        if (
            workspace.resolve() != workspace
            or not location(workspace, payload + "/check.txt").parent.is_dir()
        ):
            raise ValueError("Folder missing")
        check = "workspace-directory"
    elif action == "open-document":
        level = "dispatched"
        check = "document-open-request"
    elif action in ("trash", "recover-file"):
        from .files import document_path, read
        from hashlib import sha256

        document = document_path(workspace, payload)
        saved = root / "recovery" / (sha256(payload.casefold().encode()).hexdigest() + ".bin")
        src, dst = (document, saved) if action == "trash" else (saved, document)
        if src.exists():
            raise ValueError("Original still exists")
        read(dst)
        check = "recoverable-move-readback"
    elif action in ("settings-page", "public-site"):
        if text != "Requested " + payload:
            raise ValueError("Invalid dispatch record")
        level = "dispatched"
        check = "shell-open-request"
    elif action == "audio-mute":
        if text != "Playback " + payload + "d":
            raise ValueError("Mute state mismatch")
        check = "endpoint-mute-readback"
    elif action == "volume":
        match = re.fullmatch(r"Verified volume (\d+)% to (\d+)%", text)
        if not match or (payload.endswith("%") and abs(int(match[2]) - int(payload[:-1])) > 1):
            raise ValueError("Volume verification failed")
        check = "playback-endpoint-readback"
    elif action == "app-window":
        from .lifecycle import parse, matches as window_matches

        op, target = parse(payload)
        if not window_matches(op, target):
            raise ValueError("Window changed after execution")
        check = "window-" + op + "-readback"
    elif action == "launch":
        if text != "Verified visible " + payload + " window":
            raise ValueError("Window not verified")
        check = "visible-window"
    elif action in ("create", "edit", "read", "project"):
        from .coding import location
        from .projects import parse_project

        if action == "project":
            name, files = parse_project(payload)
            expected = {name + "/" + path: body for path, body in files.items()}
        else:
            path, _, content = payload.partition("\n")
            expected = {path: text if action == "read" else content}
        if workspace.resolve() != workspace:
            raise PermissionError("Workspace changed")
        for path, body in expected.items():
            file = location(workspace, path)
            data = body.encode()
            if file.stat().st_size != len(data) or file.read_bytes() != data:
                raise ValueError("File verification failed")
        check = "independent-byte-readback"
    elif action == "search":
        import os

        if workspace.resolve() != workspace:
            raise PermissionError("Workspace changed")
        matches = []
        truncated = False
        with os.scandir(workspace) as entries:
            for i, item in enumerate(entries):
                if i == 2000:
                    truncated = True
                    break
                if payload.casefold() in item.name.casefold() and item.is_file(
                    follow_symlinks=False
                ):
                    matches.append(item.name)
        listing = "\n".join(matches)
        if text != (
            "First 2000 entries only\n" + listing if truncated else listing or "No matches"
        ):
            raise ValueError("Workspace listing changed")
        check = "independent-bounded-directory-scan"
    elif action == "inspect":
        from .coding import location
        import ast

        file = location(workspace, payload)
        stat = file.lstat()
        if (
            workspace.resolve() != workspace
            or file.resolve() != file
            or stat.st_nlink != 1
            or stat.st_size > 64000
            or text != f"{payload} parsed successfully. Code was not run."
        ):
            raise ValueError("Source inspection mismatch")
        with file.open("rb") as source:
            data = source.read(64001)
        if len(data) != stat.st_size:
            raise ValueError("Source changed")
        ast.parse(data)
        check = "independent-python-parse"
    elif action == "browse":
        from .browser import urls

        label, _, report = text.partition("\n")
        match = re.fullmatch(r"Saved (research-[a-f0-9]{32})\.txt and \1\.json", label)
        if not match:
            raise ValueError("Unrecognized report")

        def read_report(ext: str) -> str:
            path = workspace / (match[1] + ext)
            stat = path.lstat()
            if path.resolve() != path or stat.st_nlink != 1 or stat.st_size > 512000:
                raise ValueError("Unsafe report")
            return path.read_text(encoding="utf8")

        data = json.loads(read_report(".json"))
        links = urls(payload)
        if read_report(".txt") != report or not isinstance(data, list) or len(data) != len(links):
            raise ValueError("Report mismatch")
        for record, link in zip(data, links):
            if (
                not isinstance(record, dict)
                or set(record) != {"source", "title", "headings", "excerpt"}
                or not isinstance(record["source"], str)
                or record["source"].rstrip("/") != link.rstrip("/")
                or not isinstance(record["title"], str)
                or not isinstance(record["excerpt"], str)
                or not isinstance(record["headings"], list)
                or not all(isinstance(h, str) for h in record["headings"])
                or record["source"] not in report
                or record["excerpt"] not in report
            ):
                raise ValueError("Source mismatch")
        check = "report-and-approved-urls"
    elif check == "exit-zero-or-json":
        if not (
            text == "JSON parsed"
            if action == "check" and payload.endswith(".json")
            else text.startswith("Exit 0\n")
        ):
            raise ValueError("Missing exit evidence")
    elif action in ("open-code", "open-antigravity") or (
        action == "window" and payload.startswith("invoke-button\n")
    ):
        level = "dispatched"
        check = "application-outcome-pending"
    else:
        level = "reported"
    output = Output(text)
    output.target = getattr(text, "target", None)
    output.evidence = Evidence(action, tool.scope, level, check, len(text.encode()))
    return output


def checked(worker: Callable, root: Path, action: str, payload: str, stop, log) -> Output:
    raw = worker(root, action, payload, stop, log)
    if stop.is_set():
        raise InterruptedError
    return verify(root, action, payload, raw)
