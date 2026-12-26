import ast
import json
import os
import re
from pathlib import Path
from typing import TypedDict, NotRequired
from .registry import registry
from . import coding
from . import projects
from . import files
from threading import Event
from typing import Callable


class Step(TypedDict):
    action: str
    payload: str
    independent: NotRequired[bool]


PARALLEL_READS = frozenset({"read", "inspect", "search", "preview"})


def independent_pair(previous: Step | None, current: Step) -> bool:
    if type(current.get("independent", False)) is not bool:
        raise ValueError("Expected boolean independence flag")
    if not current.get("independent"):
        return False
    if (
        not previous
        or previous.get("independent")
        or any(
            s["action"] not in PARALLEL_READS
            or registry.require(s["action"]).scope != "workspace.read"
            for s in (previous, current)
        )
    ):
        raise ValueError("Invalid independent read pair")
    return True


def validate(action: str, payload: str) -> Step:
    registry.require(action)
    if type(payload) is not str or not 0 < len(payload) <= 16000:
        raise ValueError("Invalid input length")
    if action in ("open-code", "open-antigravity"):
        name, sep, line = payload.partition(":")
        coding.validate_path(name)
        if sep and (action != "open-code" or not re.fullmatch("[1-9][0-9]{0,6}", line)):
            raise ValueError("Use path.py:line for VS Code or path.py for Antigravity")
    elif action == "calculator-test":
        coding.validate_path(payload)
        if not re.fullmatch(r"[A-Za-z0-9_-]+/index\.html", payload):
            raise ValueError("Expected project/index.html")
    elif action == "summary":
        validate("preview", payload)
    elif action == "convert":
        src, _, dst = payload.partition("\n")
        validate("preview", src)
        validate("document", dst + "\nx")
        if not dst.endswith((".md", ".txt", ".docx")) or "\n" in dst:
            raise ValueError("Choose MD, TXT or DOCX")
    elif action in files.ACTIONS:
        files.check(action, payload)
    elif action == "project":
        projects.parse_project(payload)
    elif action == "outline":
        coding.validate_path(payload + "/file.py")
    elif action == "restore":
        projects.backup_name(payload)
    elif action in ("draft", "event", "send-mail", "inbox"):
        from .productivity import validate_item

        if action in ("send-mail", "inbox"):
            account, _, text = payload.partition("\n")
            if not account:
                raise ValueError("Configure mailbox first")
            validate_item(action, text)
        else:
            validate_item(action, payload)
    elif action == "document":
        filename, _, content = payload.partition("\n")
        if not content.strip() or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,70}\.(pdf|docx|xlsx|pptx|csv|md|txt)", filename
        ):
            raise ValueError("Unsupported report")
        coding.validate_path(filename.split(".")[0] + ".txt")
    elif action == "reading-tab":
        from .browser import NAVIGATION

        if payload not in NAVIGATION:
            raise ValueError("Unsupported reading control")
    elif action == "browse":
        from .browser import urls

        urls(payload)
    elif action == "app-window":
        from .lifecycle import parse as parse_window

        parse_window(payload)
    elif action == "window":
        from .control import parse

        parse(payload)
    elif action == "clipboard":
        if "\0" in payload:
            raise ValueError("Invalid clipboard text")
    elif action == "install-pins":
        coding.pins(payload)
    elif action in coding.TASKS:
        coding.validate_path(payload)
    elif action in ("edit", "create"):
        filename, _, content = payload.partition("\n")
        coding.validate_path(filename)
        if not content:
            raise ValueError("Contents required")
    elif action in ("research", "web-search"):
        if len(payload) > 256 or not payload.isprintable():
            raise ValueError("Use up to 256 printable characters")
    elif action == "notepad-text":
        if not payload.isprintable() or len(payload) > 256:
            raise ValueError("Use a short, single line note")
    elif action == "mkdir":
        if "/" in payload:
            raise ValueError("Use one folder name")
        coding.validate_path(payload + "/check.txt")
    elif action == "settings-page":
        if payload not in (
            "ms-settings:",
            "ms-settings:network-wifi",
            "ms-settings:bluetooth",
            "ms-settings:network-mobilehotspot",
            "ms-settings:display",
            "ms-settings:sound",
        ):
            raise ValueError("Unsupported settings page")
    elif action == "public-site":
        if payload not in ("https://www.youtube.com/", "https://music.youtube.com/"):
            raise ValueError("Unsupported service")
    elif action == "audio-mute":
        if payload not in ("mute", "unmute"):
            raise ValueError("Invalid playback action")
    elif action == "volume":
        if payload not in ("+5", "-5", "0") and not re.fullmatch(r"(?:100|[1-9]?[0-9])%", payload):
            raise ValueError("Use +5, -5 or 0 for playback volume")
    elif action == "launch":
        from .desktop import executable

        executable(payload)
    elif action == "preview":
        if not re.fullmatch(
            r"[A-Za-z0-9_-]{1,80}\.(?:txt|md|csv|json|pptx|docx|xlsx|pdf)", payload
        ) or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)\..+", payload):
            raise ValueError("Unsupported document name")
    elif action == "inspect":
        name, sep, body = payload.partition("\n")
        if (
            not re.fullmatch(
                r"[A-Za-z0-9_-]{1,80}\.(?:txt|md|csv|py|js|ts|html|css|json|sql)", name
            )
            or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)\..+", name)
            or (action == "create" and not body)
            or (action == "inspect" and (sep or not name.endswith(".py")))
        ):
            raise ValueError("Use a simple workspace filename and supported extension")
    elif action != "search":
        raise ValueError("Tool denied")
    return {"action": action, "payload": payload}


def plan(raw: str) -> tuple[str, list[Step]]:
    obj = json.loads(raw)
    if (
        not isinstance(obj, dict)
        or set(obj) != {"reply", "steps"}
        or type(obj["reply"]) is not str
        or len(obj["reply"]) > 8000
        or type(obj["steps"]) is not list
        or len(obj["steps"]) > 12
    ):
        raise ValueError("Invalid plan")
    steps: list[Step] = []
    for item in obj["steps"]:
        if not isinstance(item, dict) or set(item) - {"independent"} != {"action", "payload"}:
            raise ValueError("Invalid step")
        if type(item["action"]) is not str or item["action"] not in {
            "create",
            "edit",
            "read",
            "check",
            "test",
            "install-pins",
            "test-installed",
            "search",
            "inspect",
            "preview",
            "document",
            "launch",
            "volume",
            "notepad-text",
            "research",
            "browse",
            "git-init",
            "git-status",
            "outline",
            "project",
            "calculator-test",
        }:
            raise ValueError("Not a planning tool")
        entry = validate(item["action"], item["payload"])
        if "independent" in item:
            entry["independent"] = item["independent"]
            independent_pair(steps[-1] if steps else None, entry)
        steps.append(entry)
    return obj["reply"], steps


def run(
    root: Path,
    action: str,
    payload: str,
    stop: Event | None = None,
    log: Callable[[str], None] = lambda _: None,
    *,
    expected: str | None = None,
) -> str:
    validate(action, payload)
    if stop and stop.is_set():
        raise InterruptedError
    if action in ("settings-page", "public-site"):
        os.startfile(payload)
        return "Requested " + payload
    if action == "audio-mute":
        from .volume import set_mute

        return set_mute(payload == "mute")
    if action == "volume":
        from .volume import endpoint

        return (
            endpoint(0, absolute=int(payload[:-1]))
            if payload.endswith("%")
            else endpoint(int(payload))
        )
    if action == "app-window":
        from .lifecycle import execute

        return execute(payload, stop or Event())
    if action == "window":
        from .control import window

        return window(payload, stop or Event())
    if action == "clipboard":
        from .control import clipboard

        return clipboard(payload)
    if action == "web-search":
        from .research import tutorials

        return tutorials(payload)
    if action == "research":
        from .research import research

        return research(payload)
    folder = root / "workspace"
    folder.mkdir(exist_ok=True)
    if folder.resolve() != root.resolve() / "workspace" or os.path.islink(folder):
        raise ValueError("Workspace redirected")
    if stop and stop.is_set():
        raise InterruptedError
    if action == "mkdir":
        target = coding.location(folder, payload + "/check.txt").parent
        target.mkdir()
        return "Created folder " + payload
    if action == "calculator-test":
        from .site_test import exercise

        return exercise(folder, payload, stop or Event())
    if action == "notepad-text":
        from .notepad import write_note

        return write_note(folder, payload, stop or Event())
    if action in ("summary", "convert"):
        from .reports import summarize, generate

        src, _, dst = payload.partition("\n")
        content = run(root, "preview", src, stop)
        if action == "summary":
            return summarize(src, content)
        if not content.strip():
            raise ValueError("Empty document")
        return generate(folder / dst, content)
    if action in files.ACTIONS:
        return files.operate(folder, action, payload, stop or Event())
    if action in ("open-code", "open-antigravity"):
        from .desktop import launch

        name, _, line = payload.partition(":")
        return launch(
            "VS Code" if action == "open-code" else "Antigravity",
            folder,
            coding.location(folder, name),
            int(line or 1),
        )
    if action == "project":
        return projects.publish(folder, payload, stop or Event())
    if action == "outline":
        return projects.outline(folder, payload, stop or Event())
    if action == "restore":
        return projects.restore(folder, payload)
    if action in ("draft", "event", "send-mail", "inbox"):
        from .productivity import execute_item

        if action in ("send-mail", "inbox"):
            account, _, text = payload.partition("\n")
            return execute_item(action, text, folder, account)
        return execute_item(action, payload, folder)
    if action == "browse":
        from .browser import browse

        return browse(payload, stop or Event(), folder=folder)
    if action == "document":
        from .reports import generate

        filename, _, content = payload.partition("\n")
        return generate(folder / filename, content)
    if action == "install-pins":
        return coding.install(folder, payload, stop or Event(), log)
    if action in coding.TASKS:
        return coding.execute(folder, action, payload, stop or Event(), log)
    if action == "launch":
        from .desktop import launch

        return launch(payload, folder)
    if action == "search":
        matches: list[str] = []
        with os.scandir(folder) as entries:
            for i, entry in enumerate(entries):
                if i >= 2000:
                    return "First 2000 entries only\n" + "\n".join(matches)
                if payload.casefold() in entry.name.casefold() and entry.is_file(
                    follow_symlinks=False
                ):
                    matches.append(entry.name)
        return "\n".join(matches) or "No matches"
    name, _, body = payload.partition("\n")
    if action == "edit":
        return coding.replace(coding.location(folder, name), body, expected)
    if action == "create":
        coding.location(folder, name, True)
    path = folder / name
    if path.resolve() != path or path.is_symlink():
        raise ValueError("Path denied")
    if action == "create":
        data = body.encode()
        with path.open("xb+") as f:
            f.write(data)
            f.seek(0)
            if f.read() != data:
                raise OSError("Verification failed")
        return f"Created and verified {name} ({len(data)} bytes)"
    stat = path.stat()
    if stat.st_nlink != 1 or not path.is_file() or getattr(stat, "st_file_attributes", 0) & 1024:
        raise ValueError("Unsafe input")
    if action == "preview":
        from .documents import inspect_document

        return inspect_document(path)
    if stat.st_size > 64000:
        raise ValueError("Source too large")
    with path.open("rb") as source:
        ast.parse(source.read(64001))
    return f"{name} parsed successfully. Code was not run."
