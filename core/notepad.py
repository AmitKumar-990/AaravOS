"""Address only the empty, uniquely titled document created for this operation."""

import ctypes as c
from pathlib import Path
import subprocess
from threading import Event
from time import monotonic
from uuid import uuid4
import win32gui
from .desktop import GUI, executable, visible_windows


def message(hwnd: int, code: int, length: int, data) -> int:
    result = c.c_size_t()
    sent = c.windll.user32.SendMessageTimeoutW(
        c.c_void_p(hwnd), code, length, data, 2, 1000, c.byref(result)
    )
    if not sent:
        raise TimeoutError("Editor unavailable")
    return result.value


def write_note(folder: Path, text: str, stop: Event) -> str:
    if not text.isprintable() or not 1 <= len(text) <= 256:
        raise ValueError("One plain text line required")
    with GUI:
        if stop.is_set():
            raise InterruptedError
        path = executable("Notepad")
        if path.resolve(strict=True) != path or folder.resolve() != folder:
            raise PermissionError
        file = folder / ("Note-" + uuid4().hex + ".txt")
        with file.open("xb"):
            pass
        subprocess.Popen([str(path), str(file)], cwd=path.parent, shell=False)
        deadline = monotonic() + 12
        requested_focus = False
        while monotonic() < deadline:
            if stop.wait(0.15):
                raise InterruptedError
            windows = [
                h
                for h in visible_windows("Notepad", path)
                if file.stem in win32gui.GetWindowText(h)
            ]
            if len(windows) != 1:
                continue
            hwnd = windows[0]
            controls = []

            def collect(child, unused):
                if win32gui.IsWindowVisible(child) and win32gui.GetClassName(child).lower() in (
                    "edit",
                    "richeditd2dpt",
                    "richedit50w",
                ):
                    controls.append(child)
                return True

            win32gui.EnumChildWindows(hwnd, collect, None)
            if len(controls) != 1:
                continue
            field = controls[0]

            def verify():
                if stop.is_set():
                    raise InterruptedError
                if (
                    win32gui.GetAncestor(field, 2) != hwnd
                    or not win32gui.IsWindowVisible(field)
                    or file.stem not in win32gui.GetWindowText(hwnd)
                    or win32gui.GetForegroundWindow() != hwnd
                ):
                    raise PermissionError("Editor focus changed")

            if win32gui.GetForegroundWindow() != hwnd:
                if not requested_focus and file.stem in win32gui.GetWindowText(hwnd):
                    requested_focus = True
                    try:
                        win32gui.ShowWindow(hwnd, 5)
                        win32gui.SetForegroundWindow(hwnd)
                    except win32gui.error:
                        pass
                continue
            verify()
            if message(field, 14, 0, None):
                raise PermissionError("Editor no longer empty")
            verify()
            if not message(field, 12, 0, c.c_wchar_p(text)):
                raise OSError("Input declined")
            verify()
            buffer = c.create_unicode_buffer(1024)
            message(field, 13, len(buffer), buffer)
            if buffer.value != text:
                raise ValueError("Text readback mismatch")
            from .lifecycle import receipt

            return receipt("Verified Notepad text in " + file.name + " (unsaved)", "Notepad", hwnd)
        raise TimeoutError("New Notepad document was not identified")
