import subprocess
import os
import time
import win32gui
import win32process
import psutil
from pathlib import Path
from threading import Lock

import win32api
from win32com.shell import shell, shellcon

GUI = Lock()
EDITORS = ("VS Code", "Antigravity")
APPS = ("Notepad", "Calculator", *EDITORS)


def discover_apps() -> dict[str, Path]:
    """Machine App Paths only. Do not execute shortcut arguments or user-supplied paths."""
    import winreg
    import re

    labels = {
        "chrome": "Chrome",
        "msedge": "Edge",
        "firefox": "Firefox",
        "winword": "Word",
        "excel": "Excel",
        "powerpnt": "PowerPoint",
        "spotify": "Spotify",
        "telegram": "Telegram",
        "whatsapp": "WhatsApp",
    }
    roots = [
        Path(os.environ[k]).resolve()
        for k in ("ProgramFiles", "ProgramFiles(x86)")
        if os.environ.get(k)
    ]
    found = {
        "Task Manager": Path(win32api.GetSystemDirectory()) / "Taskmgr.exe",
        "File Explorer": Path(win32api.GetWindowsDirectory()) / "explorer.exe",
    }
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
        ) as base:
            for i in range(min(256, winreg.QueryInfoKey(base)[0])):
                try:
                    key = winreg.EnumKey(base, i)
                    if not re.fullmatch(r"(?i)[a-z0-9_-]{2,48}\.exe", key):
                        continue
                    with winreg.OpenKey(base, key) as sub:
                        value, kind = winreg.QueryValueEx(sub, "")
                    if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                        continue
                    path = Path(os.path.expandvars(value.strip('"')))
                    if path.name.casefold() != key.casefold() or not any(
                        root in path.parents for root in roots
                    ):
                        continue
                    if path.resolve(strict=True) != path or not path.is_file():
                        continue
                    label = labels.get(path.stem.lower(), path.stem)
                    if label.casefold() not in {a.casefold() for a in (*APPS, *found)}:
                        found[label] = path
                except (OSError, ValueError):
                    continue
    except OSError:
        pass
    return found


INSTALLED = discover_apps()


def executable(name: str) -> Path:
    if name in INSTALLED:
        return INSTALLED[name]
    if name not in APPS:
        raise ValueError("Unsupported app")
    if name in APPS[:2]:
        return Path(win32api.GetSystemDirectory()) / (
            "notepad.exe" if name == "Notepad" else "calc.exe"
        )
    local = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_LOCAL_APPDATA, 0, 0))
    return (
        local
        / "Programs"
        / ("Microsoft VS Code/Code.exe" if name == "VS Code" else "Antigravity/Antigravity.exe")
    )


def visible_windows(name: str, path: Path, *, minimized: bool = False) -> set[int]:
    found: set[int] = set()

    def inspect(hwnd, unused):
        if win32gui.IsWindowVisible(hwnd) and (minimized or not win32gui.IsIconic(hwnd)):
            try:
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                image = Path(psutil.Process(pid).exe())
                if name == "Calculator":
                    if (
                        image == Path(win32api.GetSystemDirectory()) / "ApplicationFrameHost.exe"
                        and win32gui.GetClassName(hwnd) == "ApplicationFrameWindow"
                    ):
                        child = win32gui.FindWindowEx(hwnd, 0, "Windows.UI.Core.CoreWindow", None)
                        if not child:
                            return True
                        image = Path(
                            psutil.Process(win32process.GetWindowThreadProcessId(child)[1]).exe()
                        )
                    elif win32gui.GetClassName(hwnd) == "Windows.UI.Core.CoreWindow":
                        # This transient surface is reparented into the actual desktop frame.
                        return True
                if image == path or (
                    name in APPS[:2]
                    and image.name.lower()
                    in (
                        {"calculatorapp.exe", "calculator.exe"}
                        if name == "Calculator"
                        else {"notepad.exe"}
                    )
                    and "windowsapps" in [p.lower() for p in image.parts]
                    and (
                        name != "Calculator"
                        or image.parent.name.lower().startswith("microsoft.windowscalculator_")
                    )
                ):
                    found.add(hwnd)
            except (psutil.Error, OSError, win32gui.error):
                pass
        return True

    win32gui.EnumWindows(inspect, None)
    return found


def editor_environment() -> dict[str, str]:
    """Do not inherit the hosting IDE's Electron/Node process mode or provider secrets."""
    allowed = {
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "PATH",
        "PATHEXT",
        "COMSPEC",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "COMMONPROGRAMFILES",
        "TEMP",
        "TMP",
        "HOMEDRIVE",
        "HOMEPATH",
        "USERNAME",
        "USERDOMAIN",
        "OS",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
        "PUBLIC",
        "COMPUTERNAME",
    }
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


def launch(name: str, folder: Path, source: Path | None = None, line: int = 1) -> str:
    with GUI:
        path = executable(name)
        if path.resolve(strict=True) != path or not path.is_file():
            raise PermissionError
        cmd = [str(path)]
        if source is not None:
            if (
                name not in EDITORS
                or not source.is_file()
                or not source.resolve().is_relative_to(folder.resolve())
            ):
                raise PermissionError
            if name == "VS Code":
                cmd.extend(["--goto", f"{source}:{line}"])
            else:
                cmd.append(str(source))
        elif name in EDITORS:
            cmd.append(str(folder))
        before = visible_windows(name, path)
        if name in EDITORS or name in INSTALLED:
            process = subprocess.Popen(cmd, cwd=path.parent, shell=False, env=editor_environment())
        else:
            process = subprocess.Popen(cmd, cwd=path.parent, shell=False)
        try:
            status = process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            status = None
        if status not in (None, 0):
            raise OSError("Launch failed")
        if source is None:
            until = time.monotonic() + 6
            while time.monotonic() < until:
                windows = visible_windows(name, path)
                front = win32gui.GetForegroundWindow()
                fresh = windows - before
                if len(fresh) == 1 or front in windows:
                    candidate = next(iter(fresh)) if len(fresh) == 1 else front
                    if name == "Calculator":
                        time.sleep(0.45)
                        if candidate not in visible_windows(
                            name, path
                        ) or not win32gui.GetWindowText(candidate):
                            continue
                    from .lifecycle import receipt

                    return receipt(
                        f"Verified visible {name} window",
                        name,
                        next(iter(fresh)) if len(fresh) == 1 else front,
                    )
                time.sleep(0.15)
        return f"{name} launch requested. Window unverified."
