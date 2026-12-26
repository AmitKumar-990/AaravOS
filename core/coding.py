import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from threading import Event
from typing import Callable
from uuid import uuid4

from .store import redact

EXTENSIONS = "py|js|mjs|ts|tsx|jsx|html|css|md|txt|json|sql|go|rs|java|cpp|c|h|cs|rb|php|kt|swift|dart|csv|ps1"
TASKS = ("read", "check", "test", "test-installed", "git-status", "git-init")


def pins(payload: str) -> tuple[str, list[str]]:
    project, _, spec = payload.partition("\n")
    validate_path(project + "/test.py")
    requested = spec.splitlines()
    if "/" in project or not 1 <= len(requested) <= 12:
        raise ValueError("Use one project folder and exact package pins")
    if any(
        not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}==[0-9]{1,5}(?:\.[0-9]{1,5}){1,4}", p)
        for p in requested
    ):
        raise ValueError("Use lowercase package==version pins only")
    names = {p.split("=")[0].replace("_", "-") for p in requested}
    if len(names) != len(requested):
        raise ValueError("Duplicate dependency")
    return project, requested


def install(folder: Path, payload: str, stop: Event, log: Callable[[str], None]) -> str:
    from importlib.metadata import distributions

    project, requested = pins(payload)
    root = location(folder, project + "/test.py").parent
    destination = root / ".aarav-packages"
    if not root.is_dir() or os.path.lexists(destination):
        raise ValueError("Use an existing project without installed dependencies")
    home = Path(__file__).resolve().parents[1]
    uv = home / "runtime/uv/bin/uv.exe"
    with tempfile.TemporaryDirectory(dir=root) as staging:
        target = Path(staging) / "packages"
        args = [
            str(uv),
            "--offline",
            "--no-config",
            "--no-python-downloads",
            "--cache-dir",
            str(home / "cache/uv"),
            "pip",
            "install",
            "--python",
            sys.executable,
            "--target",
            str(target),
            "--link-mode",
            "copy",
            "--no-deps",
            "--only-binary",
            ":all:",
            *requested,
        ]
        execute_command(folder, root, args, stop, log)
        found = {
            d.metadata["Name"].lower().replace("_", "-") + "==" + d.version
            for d in distributions(path=[str(target)])
        }
        if found != {p.replace("_", "-") for p in requested}:
            raise ValueError("Installed metadata differs from reviewed pins")
        for item in target.rglob("*"):
            if stop.is_set():
                raise InterruptedError
            if item.is_symlink() or item.is_junction() or item.lstat().st_file_attributes & 1024:
                raise PermissionError("Redirected package")
        if stop.is_set() or root != location(folder, project + "/test.py").parent:
            raise InterruptedError
        target.rename(destination)
    return "Verified isolated packages: " + ", ".join(sorted(found))


def validate_path(name: str) -> None:
    parts = name.split("/")
    if (
        len(parts) > 5
        or len(name) > 170
        or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", p) for p in parts[:-1])
        or any(
            p.split(".")[0].lower()
            in {"con", "nul", "aux", "prn", *(f"{v}{n}" for v in ("com", "lpt") for n in range(10))}
            for p in parts
        )
    ):
        raise ValueError("Unsafe project path")
    if not re.fullmatch(rf"[A-Za-z0-9_-]{{1,80}}\.(?:{EXTENSIONS})", parts[-1]):
        raise ValueError("Unsupported project filename")


def location(folder: Path, name: str, create: bool = False) -> Path:
    validate_path(name)
    current = folder
    for part in name.split("/"):
        current = current / part
        if current.resolve() != current or current.is_symlink() or current.is_junction():
            raise PermissionError("Redirected path")
        if current.exists():
            stat = current.stat()
            if stat.st_file_attributes & 1024 or (current.is_file() and stat.st_nlink != 1):
                raise PermissionError
        elif create and current.suffix == "":
            current.mkdir()
    return current


def replace(path: Path, content: str, expected: str | None = None) -> str:
    if not path.is_file() or path.stat().st_size > 128000:
        raise ValueError("File too large")
    old = path.read_bytes()
    if expected is not None:
        from hashlib import sha256

        if sha256(old).hexdigest() != expected:
            raise ValueError("Source changed after repair review")
    new = content.encode()
    backup = path.with_name(path.name + "." + uuid4().hex + ".bak")
    with backup.open("xb") as f:
        f.write(old)
    if backup.read_bytes() != old:
        raise OSError("Backup failed")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(new)
    try:
        if path.read_bytes() != old:
            raise ValueError("Changed during edit")
        os.replace(tmp, path)
        if path.read_bytes() != new:
            raise OSError("Verification failed")
    finally:
        tmp.unlink(missing_ok=True)
    return "Verified replacement. Backup: " + backup.name


def command(action: str, path: Path) -> list[str]:
    if action == "test-installed":
        packages = path.parent / ".aarav-packages"
        if (
            path.suffix != ".py"
            or not packages.is_dir()
            or packages.resolve() != packages
            or packages.is_junction()
        ):
            raise ValueError("Select a Python test beside the isolated packages")
        return [
            sys.executable,
            "-I",
            "-B",
            "-S",
            "-c",
            "import runpy,sys;sys.path.insert(0,sys.argv.pop(1));runpy.run_path(sys.argv[1],run_name='__main__')",
            str(packages),
            str(path),
        ]
    if action.startswith("git-"):
        git = Path(os.environ["ProgramFiles"]) / "Git/cmd/git.exe"
        args = ["init"] if action == "git-init" else ["status", "--short"]
        return [
            str(git),
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.hooksPath=NUL",
            "--no-pager",
            *args,
        ]
    if path.suffix == ".py":
        if getattr(sys, "frozen", False):
            raise ValueError("Python developer runtime required")
        if action == "test":
            return [sys.executable, "-I", "-B", "-S", str(path)]
        return [sys.executable, "-I", "-B", "-S", "-m", "py_compile", str(path)]
    if path.suffix in (".js", ".mjs", ".ts"):
        node = Path(os.environ["ProgramFiles"]) / "nodejs/node.exe"
        if action == "check" and path.suffix == ".ts":
            # Parse the stripped ES module without evaluating the selected program.
            return [
                str(node),
                "--experimental-vm-modules",
                "--eval",
                "const code=require('node:fs').readFileSync(process.argv[1],'utf8');"
                "const js=require('node:module').stripTypeScriptTypes(code);"
                "new (require('node:vm').SourceTextModule)(js);",
                str(path),
            ]
        return [str(node), "--test" if action == "test" else "--check", str(path)]
    raise ValueError("Supported runners: Python and JavaScript")


def execute(folder: Path, action: str, name: str, stop: Event, log: Callable[[str], None]) -> str:
    path = location(folder, name)
    if action == "read":
        if path.stat().st_size > 64000:
            raise ValueError("Source too large")
        return path.read_bytes().decode("utf8")
    if action == "check" and path.suffix == ".json":
        if path.stat().st_size > 64000:
            raise ValueError("File too large")
        json.loads(path.read_bytes())
        return "JSON parsed"
    if action.startswith("git-") and not path.is_file():
        raise ValueError("Select an existing project file")
    if not path.is_file():
        raise ValueError("Select an existing source file")
    args = command(action, path)
    return execute_command(folder, path.parent, args, stop, log)


def execute_command(
    folder: Path, cwd: Path, args: list[str], stop: Event, log: Callable[[str], None]
) -> str:
    binary = Path(args[0])
    if not binary.is_absolute() or not binary.is_file():
        raise ValueError("Required toolchain is unavailable")
    log("Running " + subprocess.list2cmdline(args))
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"SYSTEMROOT", "WINDIR", "PROGRAMFILES", "COMSPEC"}
    }
    env.update(
        TEMP=str(folder),
        TMP=str(folder),
        GIT_TERMINAL_PROMPT="0",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL="NUL",
        GIT_CEILING_DIRECTORIES=str(cwd.parent),
    )
    if stop.is_set():
        raise InterruptedError
    import win32job
    import win32api
    import win32con

    job = win32job.CreateJobObject(None, "")
    info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
    with tempfile.NamedTemporaryFile(dir=folder, delete_on_close=False) as out:
        proc = subprocess.Popen(
            args,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            handle = win32api.OpenProcess(
                win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, proc.pid
            )
            win32job.AssignProcessToJobObject(job, handle)
            deadline = time.monotonic() + 25
            while True:
                code = proc.poll()
                if os.fstat(out.fileno()).st_size > 2000000 or time.monotonic() > deadline:
                    raise TimeoutError
                with open(out.name, "rb") as reader:
                    text = redact(reader.read(32000).decode("utf8", errors="replace"))
                log("Running " + subprocess.list2cmdline(args) + "\n" + text)
                if code is not None:
                    break
                if stop.wait(0.15):
                    raise InterruptedError
            if code:
                raise subprocess.CalledProcessError(code, args, output=text)
            return f"Exit {code}\n" + text
        finally:
            if proc.poll() is None:
                proc.kill()
            win32job.TerminateJobObject(job, 1)
            proc.wait(timeout=3)
