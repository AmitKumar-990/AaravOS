import json
import subprocess
import sys
from threading import Event
from unittest.mock import patch

import pytest
from core.control import parse, window


def test_invalid_target():
    for label in ("Buy", "Send", "Delete", "Next\nother", ""):
        with pytest.raises(ValueError):
            parse('invoke-button\n[1,2,"Title"]\nid\n' + label)
    with pytest.raises(ValueError):
        parse('fill-field\n[1,2,"Title"]\nid\nunsafe\nline')
    with patch("core.control.win32process.GetWindowThreadProcessId", return_value=(1, 3)):
        with pytest.raises(PermissionError):
            window('focus-field\n[1,2,"Title"]\nid', Event())


def test_owned_window():
    code = """import win32gui as gui,win32con as c
wc=gui.WNDCLASS()
wc.lpszClassName='AaravOSFixture'
wc.lpfnWndProc=gui.DefWindowProc
gui.RegisterClass(wc)
h=gui.CreateWindow(wc.lpszClassName,'AaravOS private fixture',c.WS_OVERLAPPEDWINDOW,0,0,200,200,0,0,0,None)
import os,time
print(h,os.getpid(),flush=True)
until=time.monotonic()+22
while gui.IsWindow(h) and time.monotonic()<until:
    gui.PumpWaitingMessages()
    time.sleep(.01)
"""
    with subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.PIPE,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as child:
        try:
            handle, pid = map(int, child.stdout.readline().split())
            import win32gui
            import win32process

            assert win32gui.GetWindowText(handle) == "AaravOS private fixture"
            assert win32process.GetWindowThreadProcessId(handle)[1] == pid
            identity = json.dumps([handle, pid, "AaravOS private fixture"])
            assert "Verified" in window("resize-960x640\n" + identity, Event())
            assert window("accessibility\n" + identity, Event())
            win32gui.PostMessage(handle, 16, 0, 0)
            child.wait(timeout=3)
        finally:
            child.terminate()


def test_visible_controls():
    import win32gui
    from core.control import targets
    from core.engine import Engine
    from core.store import Store
    import tempfile
    from pathlib import Path

    code = r"""
Add-Type -AssemblyName PresentationFramework
$window=[Windows.Markup.XamlReader]::Parse('<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" Title="Aarav fixture" Width="380" Height="180" ShowActivated="False"><StackPanel><Button Name="Advance" AutomationProperties.AutomationId="101">Next</Button><TextBox AutomationProperties.AutomationId="102"/></StackPanel></Window>')
$window.FindName("Advance").Add_Click({$window.Title="Aarav fixture advanced"})
$window.Show()
$handle=[Windows.Interop.WindowInteropHelper]::new($window).Handle
[Console]::WriteLine("$handle $PID")
[Windows.Threading.Dispatcher]::Run()
"""
    import win32api

    shell = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell/v1.0/powershell.exe"
    with (
        tempfile.TemporaryDirectory(dir="cache") as folder,
        subprocess.Popen(
            [str(shell), "-NoProfile", "-STA", "-NonInteractive", "-Command", code],
            stdout=subprocess.PIPE,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ) as child,
    ):
        e = Engine(Store(Path(folder).resolve()))
        try:
            handle, pid = map(int, child.stdout.readline().split())
            identity = json.dumps([handle, pid, "Aarav fixture"])
            assert identity in targets()

            def reviewed(op, params=""):
                key = e.submit("fixture", "window", op + "\n" + identity + params)
                e.tick()
                assert e.preview[0] == key
                e.approve(key)
                result = e.future.result(16)
                e.tick()
                return result

            assert reviewed("inspect-controls")
            assert "101 Next" in reviewed("accessibility")
            assert "verified" in reviewed("fill-field", "\n102\nSample text")
            assert "dispatched" in reviewed("invoke-button", "\n101\nNext")
            import time

            for _ in range(30):
                if win32gui.GetWindowText(handle) == "Aarav fixture advanced":
                    break
                time.sleep(0.05)
            assert win32gui.GetWindowText(handle) == "Aarav fixture advanced"
            with pytest.raises(PermissionError):
                reviewed("inspect-controls")
        finally:
            child.terminate()
            e.pool.shutdown()
            e.s.db.close()
