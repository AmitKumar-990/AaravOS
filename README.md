# AaravOS for Windows

Development source, 26 December 2026. Launch from source. Existing binaries predate the voice-only transition.

## Start

In PowerShell, run the following from the existing checkout. For a fresh development environment, run scripts\setup.ps1 once before sourcing env.ps1. Setup uses the pinned dependencies and managed Python 3.12.

```powershell
Set-Location D:\AaravOS
. .\scripts\env.ps1
& $python main.py
```

Click START locally. Say "Aarav", wait for listening, then ask "What is my name?" or "Open Calculator". Push to talk is also available. See [user guide](docs/GUIDE.md), [practical checks](docs/ACCEPTANCE.md) and [checkpoint](docs/NEXT_SESSION.md).

## Layout and dependencies

- main.py and app/ contain the PySide6 Qt Quick bridge, dashboard and reactor.
- core/ contains local intents, task scheduling, permissions, Windows integrations, cloud routing, Telegram, document handling and browser tools.
- tests/ and scripts/ contain regression tests and Windows tooling. Use scripts/standby.py --speech for the current UI. Pre-transition composer probes are historical.
- requirements.txt and requirements.lock specify the runtime and development dependencies. PySide6 Essentials, pywin32, psutil, HTTPX, Playwright, Windows Runtime bindings, PDF and Office libraries are used. No local language model is required.
- The source default is a per-user storage-SID directory under the project. Use --data with an existing writable local directory for another profile. Preserve the database and workspace together. Credentials are in Windows Credential Manager and may be shared across profiles on the same Windows account.
- installer/AaravOS.iss specifies a per-user Startup shortcut. Running source does not install it. Do not distribute existing files at build/staging/AaravOS/AaravOS.exe, dist/AaravOS/AaravOS.exe or build/installer/AaravOS-Setup.exe. Packaging remains blocked.

The final voice-only directive governs product work. Legacy trackers remain for compatibility with the existing build gate. pre-voice-source.zip contains a recoverable source and documentation checkpoint, excluding personal profiles.
