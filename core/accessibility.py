"""Windows UI Automation with explicit process, window and control identity."""

import json
import subprocess
import time
from threading import Event
from pathlib import Path
import win32api

SCRIPT = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
try {
  $providers=Add-Type -AssemblyName UIAutomationClientsideProviders -PassThru -ErrorAction Stop
  [Windows.Automation.ClientSettings]::RegisterClientSideProviderAssembly($providers[0].Assembly.GetName())
} catch {
  # Frameworks with native UIA providers still work without legacy proxies.
}
$inputData=[Console]::ReadLine() | ConvertFrom-Json
$node=[Windows.Automation.AutomationElement]::FromHandle([IntPtr][long]$inputData.handle)
if ($node.Current.ProcessId -ne $inputData.pid -or $node.Current.Name -cne $inputData.title) {throw 'Changed target'}
$walker=[Windows.Automation.TreeWalker]::ControlViewWalker
$queue=[Collections.Queue]::new()
$queue.Enqueue($node)
$matchesFound=@()
$list=@()
$count=0
while($queue.Count -gt 0 -and $count -lt 120) {
  $item=$queue.Dequeue()
  $count++
  if ($item.Current.ProcessId -ne $inputData.pid -or $item.Current.IsPassword) {continue}
  $id=$item.Current.AutomationId
  $kind=$item.Current.ControlType.ProgrammaticName
  if ($id -and $item.Current.IsEnabled -and -not $item.Current.IsOffscreen) {
    if ($kind -eq 'ControlType.Button') {$list+=($kind+' '+$id+' '+$item.Current.Name)}
    else {$list+=($kind+' '+$id)}
    if ($id -ceq $inputData.control) {$matchesFound+=$item}
  }
  $child=$walker.GetFirstChild($item)
  while ($null -ne $child -and ($queue.Count+$count) -lt 121) {
    $queue.Enqueue($child)
    $child=$walker.GetNextSibling($child)
  }
}
if (!$inputData.control) { $list; exit 0 }
if ($count -ge 120 -or $matchesFound.Count -ne 1) {throw 'Incomplete tree or ambiguous control'}
$field=$matchesFound[0]
if ($field.Current.IsPassword -or $field.Current.ProcessId -ne $inputData.pid -or $field.Current.AutomationId -cne $inputData.control) {throw 'Changed field'}
if (!$node.Current.IsEnabled -or $node.Current.Name -cne $inputData.title -or
    !$field.Current.IsEnabled -or $field.Current.IsOffscreen) {throw 'Target unavailable'}
if ($inputData.operation -eq 'invoke-button') {
  if ($field.Current.ControlType -ne [Windows.Automation.ControlType]::Button -or
      $field.Current.Name -cne $inputData.text) {throw 'Button identity mismatch'}
  $invoke=$field.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern)
  $invoke.Invoke()
  'Button invocation dispatched. Verify the application result.'
} elseif ($inputData.operation -eq 'focus-field') {
  $field.SetFocus()
  if (!$field.Current.HasKeyboardFocus) {throw 'Focus failed'}
  'Keyboard focus verified'
} elseif ($inputData.operation -eq 'fill-field') {
  if ($field.Current.ControlType -ne [Windows.Automation.ControlType]::Edit) {throw 'Edit control required'}
  $value=$field.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)
  if ($value.Current.IsReadOnly -or $value.Current.Value.Length -ne 0) {throw 'Empty writable field required'}
  $value.SetValue($inputData.text)
  if ($value.Current.Value -cne $inputData.text) {throw 'Readback failed'}
  'Field content verified'
}
"""


def interact(
    hwnd: int, pid: int, title: str, operation: str, control: str, text: str, stop: Event
) -> str:
    binary = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell/v1.0/powershell.exe"
    data = (
        json.dumps(
            dict(handle=hwnd, pid=pid, title=title, operation=operation, control=control, text=text)
        ).encode("ascii")
        + b"\n"
    )
    with subprocess.Popen(
        [str(binary), "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as process:
        deadline = time.monotonic() + 12
        try:
            while not stop.is_set() and time.monotonic() < deadline:
                try:
                    result, _ = process.communicate(data or None, timeout=0.2)
                    if process.returncode:
                        raise PermissionError("UI Automation declined operation")
                    return (
                        result.decode("utf8", errors="replace").strip()[:6000]
                        or "No visible control IDs"
                    )
                except subprocess.TimeoutExpired:
                    data = b""
            if stop.is_set():
                raise InterruptedError
            raise TimeoutError
        finally:
            if process.poll() is None:
                process.kill()
