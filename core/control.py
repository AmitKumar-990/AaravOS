"""Small reviewed desktop operations. No key sequences or remote command interpreter."""

import ctypes
import json
import os
import time
from threading import Event

import win32api
import win32clipboard
import win32con
import win32gui
import win32process

from .desktop import GUI


def targets() -> list[str]:
    found: list[str] = []

    def collect(hwnd, unused):
        if win32gui.IsWindowVisible(hwnd):
            try:
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                title = win32gui.GetWindowText(hwnd)
                if pid != os.getpid() and title and len(title) <= 160:
                    found.append(json.dumps([hwnd, pid, title], ensure_ascii=False))
            except win32gui.error:
                pass
        return True

    win32gui.EnumWindows(collect, None)
    return found


def parse(payload: str) -> tuple[str, int, int, str]:
    action, _, target = payload.partition("\n")
    target, _, args = target.partition("\n")
    control, _, text = args.partition("\n")
    if action == "invoke-button" and text not in {
        "Next",
        "Previous",
        "Back",
        "Refresh",
        "Find",
        "Zoom in",
        "Zoom out",
        "Help",
    }:
        raise ValueError("Choose a supported navigation button label")
    if action in ("focus-field", "fill-field", "invoke-button"):
        if (
            not 0 < len(control) <= 100
            or not control.isprintable()
            or (
                action in ("fill-field", "invoke-button")
                and (not text.isprintable() or not 0 < len(text.strip()) or len(text) > 256)
            )
            or (action == "focus-field" and text)
        ):
            raise ValueError("Specify one control ID and plain text only")
    elif args:
        raise ValueError("Unexpected parameters")
    values = json.loads(target)
    if (
        action
        not in (
            "focus",
            "maximize",
            "minimize",
            "restore",
            "center-pointer",
            "inspect-controls",
            "accessibility",
            "focus-field",
            "fill-field",
            "invoke-button",
            "resize-960x640",
        )
        or type(values) is not list
        or len(values) != 3
    ):
        raise ValueError("Invalid window operation")
    hwnd, pid, title = values
    if (
        type(hwnd) is not int
        or type(pid) is not int
        or min(hwnd, pid) < 1
        or type(title) is not str
        or not title
    ):
        raise ValueError("Invalid window identity")
    return action, hwnd, pid, title


def window(payload: str, stop: Event) -> str:
    op, hwnd, pid, title = parse(payload)

    def verify():
        if stop.is_set():
            raise InterruptedError
        if (
            pid == os.getpid()
            or win32process.GetWindowThreadProcessId(hwnd)[1] != pid
            or win32gui.GetWindowText(hwnd) != title
        ):
            raise PermissionError("Target changed")

    with GUI:
        verify()
        if op in ("accessibility", "focus-field", "fill-field", "invoke-button"):
            from .accessibility import interact

            _, _, params = payload.partition("\n")
            control, _, text = params.partition("\n")[2].partition("\n")
            return interact(hwnd, pid, title, op, control, text, stop)
        if op == "resize-960x640":
            win32gui.SetWindowPos(
                hwnd,
                0,
                0,
                0,
                960,
                640,
                win32con.SWP_NOMOVE
                | win32con.SWP_NOZORDER
                | win32con.SWP_NOACTIVATE
                | win32con.SWP_ASYNCWINDOWPOS,
            )
            for _ in range(20):
                verify()
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                if (right - left, bottom - top) == (960, 640):
                    return "Verified window size 960×640"
                stop.wait(0.05)
            raise TimeoutError
        if op == "inspect-controls":
            labels: list[str] = []

            def inspect(child, unused):
                if len(labels) < 100 and win32gui.IsWindowVisible(child):
                    labels.append(win32gui.GetClassName(child))
                return True

            win32gui.EnumChildWindows(hwnd, inspect, None)
            return "\n".join(labels) or "No native child controls exposed"
        if op == "center-pointer":
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            pos = ((left + right) // 2, (top + bottom) // 2)
            if win32gui.GetAncestor(win32gui.WindowFromPoint(pos), 2) != hwnd:
                raise PermissionError("Obscured target")
            start = last = win32api.GetCursorPos()
            for tick in range(1, 21):
                if stop.wait(0.018):
                    raise InterruptedError
                verify()
                if (
                    win32api.GetCursorPos() != last
                    or win32gui.GetWindowRect(hwnd) != (left, top, right, bottom)
                    or win32gui.GetAncestor(win32gui.WindowFromPoint(pos), 2) != hwnd
                    or any(win32api.GetAsyncKeyState(b) & 0x8000 for b in (1, 2, 4, 5, 6))
                ):
                    raise PermissionError("Pointer, buttons or target changed")
                t = tick / 20
                fraction = t * t * (3 - 2 * t)
                last = (
                    round(start[0] + (pos[0] - start[0]) * fraction),
                    round(start[1] + (pos[1] - start[1]) * fraction),
                )
                win32api.SetCursorPos(last)
            if win32api.GetCursorPos() != pos:
                raise OSError("Pointer verification failed")
            return "Pointer position verified"
        if op == "focus":
            win32gui.SetForegroundWindow(hwnd)
        else:
            ctypes.windll.user32.ShowWindowAsync(
                hwnd, {"maximize": 3, "minimize": 6, "restore": 1}[op]
            )
        until = time.monotonic() + 2
        while time.monotonic() < until:
            verify()
            state = win32gui.GetWindowPlacement(hwnd)[1]
            if (op == "focus" and win32gui.GetForegroundWindow() == hwnd) or state == {
                "maximize": 3,
                "minimize": 2,
                "restore": 1,
            }.get(op):
                return "Verified window operation: " + op
            stop.wait(0.08)
    raise TimeoutError("Window state unverified")


def clipboard(text: str) -> str:
    with GUI:
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)
            if win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT) != text:
                raise OSError("Clipboard verification failed")
        finally:
            win32clipboard.CloseClipboard()
    return "Verified clipboard text replacement"
