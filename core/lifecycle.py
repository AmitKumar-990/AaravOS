"""Local-only, approval-bound operations on a specific Windows window."""

from dataclasses import dataclass, asdict
import json
import re
from threading import Event
import time
import win32gui
import win32process
import win32con
import psutil
from .desktop import INSTALLED, APPS, GUI, executable, visible_windows


@dataclass(frozen=True)
class Target:
    app: str
    hwnd: int
    pid: int
    started: float
    title: str


_frames: set[Target] = set()


class Receipt(str):
    target: Target


def identify(app: str, hwnd: int) -> Target:
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    return Target(app, hwnd, pid, psutil.Process(pid).create_time(), win32gui.GetWindowText(hwnd))


def receipt(text: str, app: str, hwnd: int) -> Receipt:
    result = Receipt(text)
    result.target = identify(app, hwnd)
    if app == "Calculator":
        _frames.add(result.target)
    return result


ALIASES = {a.casefold(): a for a in (*APPS, *INSTALLED)}
for alias, name in {
    "explorer": "File Explorer",
    "google chrome": "Chrome",
    "microsoft edge": "Edge",
    "microsoft word": "Word",
    "mozilla firefox": "Firefox",
}.items():
    if name in INSTALLED:
        ALIASES[alias] = name
ALIASES.update(
    {
        "calc": "Calculator",
        "vs code": "VS Code",
        "vscode": "VS Code",
        "visual studio code": "VS Code",
        "note pad": "Notepad",
    }
)
VERBS = {
    "launch": "open",
    "start": "open",
    "switch to": "focus",
    "activate": "focus",
    "minimise": "minimize",
    "maximise": "maximize",
    "bring back": "restore",
    "exit": "close",
    "quit": "close",
}
OPS = {"minimize", "maximize", "restore", "focus", "close", "status"}


def command(text: str, last: Target | None) -> tuple[str, str] | None:
    for pat, verb in [
        (r"(.+) \u0916\u094b\u0932\u094b", "open"),
        (r"(.+) \u092c\u0902\u0926 \u0915\u0930\u094b", "close"),
        (r"(.+) kholo", "open"),
        (r"(.+) band karo", "close"),
        (r"bring (.+) back", "restore"),
        (r"bring (.+) to the front", "focus"),
        (r"is (.+) (?:open|running)", "status"),
    ]:
        match = re.fullmatch(pat, text)
        if match:
            text = verb + " " + match[1]
            break
    match = re.fullmatch(
        r"(open|start|launch|close|exit|quit|switch to|focus|activate|minimi[zs]e|maximi[zs]e|restore|status) (?:the )?(.+)",
        text,
    )
    if not match:
        return None
    op = VERBS.get(match[1], match[1])
    if match[2] in {"ise", "isko", "\u0907\u0938\u0947"} and op == "close":
        return command("close it", last)
    contextual = match[2] in {"it", "that window", "that app", "this app"}
    if contextual and not last:
        return "answer", "Which application do you mean? Please name it so I can verify the window."
    name = last.app if contextual and last else ALIASES.get(match[2])
    if not name:
        return None
    if op == "open":
        return "launch", name
    handles = visible_windows(name, executable(name), minimized=True)
    try:
        if last and last.app == name and current(last):
            target = last
        elif (
            last
            and name == last.app == "VS Code"
            and last.hwnd in handles
            and op in {"minimize", "restore", "maximize", "focus"}
        ):
            # Electron updates its title while loading. Bind the new title before
            # review only for presentation actions on the same process/window.
            target = identify(name, last.hwnd)
            if (target.pid, target.started) != (last.pid, last.started):
                return "answer", "The previous window changed. Please select it again."
        elif contextual:
            return "answer", "The previous window has changed. Please name the application again."
        elif len(handles) == 1:
            target = identify(name, next(iter(handles)))
        elif not handles:
            return "answer", f"I couldn't find an open {name} window."
        else:
            return (
                "answer",
                f"I found several {name} windows. Select the one you want in App Launcher.",
            )
    except (OSError, psutil.Error, win32gui.error):
        return "answer", "The window changed. Please try again."
    return "app-window", json.dumps({"operation": op, **asdict(target)}, ensure_ascii=False)


def parse(payload: str) -> tuple[str, Target]:
    try:
        row = json.loads(payload)
        op = row.pop("operation")
        t = Target(**row)
        if (
            op in OPS
            and t.app in (*APPS, *INSTALLED)
            and type(t.pid) is int
            and type(t.hwnd) is int
            and min(t.hwnd, t.pid) > 0
            and type(t.started) is float
            and type(t.title) is str
            and t.title.strip()
            and len(t.title) <= 512
        ):
            return op, t
    except (AttributeError, TypeError, ValueError, KeyError):
        pass
    raise ValueError("Invalid window request")


def current(t: Target) -> bool:
    if not win32gui.IsWindow(t.hwnd) or identify(t.app, t.hwnd) != t:
        return False
    if t.hwnd in visible_windows(t.app, executable(t.app), minimized=True):
        return True
    # A minimized UWP frame can detach its CoreWindow. Only accept a frame
    # already authenticated during discovery, never a title-only match.
    return (
        t in _frames
        and bool(win32gui.IsIconic(t.hwnd))
        and win32gui.GetClassName(t.hwnd) == "ApplicationFrameWindow"
    )


def matches(op: str, t: Target) -> bool:
    if op == "close":
        return not win32gui.IsWindow(t.hwnd)
    if not current(t):
        return False
    if op == "status":
        return True
    if op == "focus":
        return win32gui.GetForegroundWindow() == t.hwnd
    state = win32gui.GetWindowPlacement(t.hwnd)[1]
    return state == {"maximize": 3, "minimize": 2, "restore": 1}[op]


def execute(payload: str, stop: Event) -> str:
    from .control import window

    op, t = parse(payload)
    with GUI:
        if stop.is_set():
            raise InterruptedError
        if not current(t):
            raise PermissionError("Window changed before approval")
        if op == "close":
            win32gui.PostMessage(t.hwnd, win32con.WM_CLOSE, 0, 0)
            until = time.monotonic() + 3
            while not matches(op, t):
                if stop.wait(0.05):
                    raise InterruptedError
                if time.monotonic() > until:
                    raise TimeoutError("Window still open")
        if op == "close":
            _frames.discard(t)
        if op == "status":
            return "Window minimized" if win32gui.IsIconic(t.hwnd) else "Window visible"
    if op not in {"close", "status"}:
        window(op + "\n" + json.dumps([t.hwnd, t.pid, t.title]), stop)
    if not matches(op, t):
        raise ValueError("Window outcome unverified")
    return "Verified " + op + " on " + t.app


def response(action: str, payload: str, result: str, request: str = "") -> str:
    if action in ("launch", "app-window"):
        op, app = "open", payload
        if action == "app-window":
            op, target = parse(payload)
            app = target.app
        if re.search(r"[\u0900-\u097f]", request) and op in ("open", "close"):
            return app + (
                " \u0916\u0941\u0932 \u0917\u092f\u093e \u0939\u0948\u0964"
                if op == "open"
                else " \u092c\u0902\u0926 \u0939\u094b \u0917\u092f\u093e \u0939\u0948\u0964"
            )
        if re.search(r"(?i)\b(kholo|band karo)\b", request):
            return app + (" khul gaya hai." if op == "open" else " band ho gaya hai.")
    if action == "launch":
        return payload + " is open."
    if action == "notepad-text":
        return f"I opened Notepad and wrote “{payload}”. The document is unsaved."
    if action == "audio-mute":
        return "Your audio is " + payload + "d."
    if action == "mkdir":
        return f"I created {payload} in your workspace."
    if action == "volume":
        return "Your system volume is now " + result.split()[-1] + "."
    if action == "app-window":
        op, t = parse(payload)
        if op == "status":
            return t.app + (" is minimized." if result == "Window minimized" else " is open.")
        if op == "close":
            return f"I closed the selected {t.app} window."
        return (
            t.app
            + " is "
            + {
                "maximize": "maximized",
                "minimize": "minimized",
                "restore": "restored",
                "focus": "in front",
            }[op]
            + "."
        )
    return ""
