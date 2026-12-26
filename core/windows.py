from pathlib import Path

import win32api
import win32cred
import win32file
import win32security as sec

TARGET = "AaravOS/openrouter"


def private_root(base: Path) -> Path:
    token = sec.OpenProcessToken(win32api.GetCurrentProcess(), 8)
    user = sec.GetTokenInformation(token, sec.TokenUser)[0]
    sid = sec.ConvertSidToStringSid(user)
    path = base.resolve(strict=True) / ("storage-" + sid)
    if not path.exists():
        attr = sec.SECURITY_ATTRIBUTES()
        attr.SECURITY_DESCRIPTOR = sec.ConvertStringSecurityDescriptorToSecurityDescriptor(
            f"D:P(A;OICI;FA;;;{sid})", 1
        )
        win32file.CreateDirectory(str(path), attr)
    if path.resolve() != path or path.stat().st_file_attributes & 1024:
        raise PermissionError("Redirected data directory")
    desc = sec.GetFileSecurity(str(path), 5)
    acl = desc.GetSecurityDescriptorDacl()
    if (
        not acl
        or acl.GetAceCount() != 1
        or acl.GetAce(0)[2] != user
        or desc.GetSecurityDescriptorOwner() != user
    ):
        raise PermissionError("Private directory permissions required")
    return path


def credential(value: str | None = None, provider: str = "openrouter") -> str:
    prefixes = {
        "openrouter": "sk-or-",
        "groq": "gsk_",
        "gemini": "AIza",
        "telegram": "",
        "elevenlabs": "",
        "gmail": "",
    }
    if provider not in prefixes:
        raise ValueError("Unsupported service")
    target = "AaravOS/" + provider
    if value is None:
        try:
            return win32cred.CredRead(target, 1)["CredentialBlob"].decode("utf-16-le")
        except win32api.error as exc:
            if exc.winerror == 1168:
                return ""
            raise
    if value:
        if (
            not value.startswith(prefixes[provider])
            or not value.isascii()
            or not value.isprintable()
            or " " in value
            or not 16 <= len(value) <= 512
        ):
            raise ValueError("Invalid credential format")
        win32cred.CredWrite(
            dict(
                Type=1,
                TargetName=target,
                UserName="AaravOS",
                CredentialBlob=value,  # pywin32 encodes Unicode for CredWriteW
                Persist=2,
            ),
            0,
        )
        from hmac import compare_digest

        if not compare_digest(credential(provider=provider).encode(), value.encode()):
            raise ValueError("Windows vault readback failed. Check the selected service.")
    elif credential(provider=provider):
        win32cred.CredDelete(target, 1)
    return ""


def metrics() -> list:
    import psutil

    values = [psutil.cpu_percent(), psutil.virtual_memory().percent]
    for drive in ("C:\\", "D:\\"):
        try:
            values.append(psutil.disk_usage(drive).percent)
        except OSError:
            values.append(-1)
    return values


def health(values: list) -> dict:
    import psutil

    notes = []
    for label, value, limit in zip(("CPU", "RAM", "C:", "D:"), values, (90, 90, 95, 95)):
        if value >= limit:
            notes.append(label + " high usage")
    try:
        battery = psutil.sensors_battery()
        power = (
            f"{battery.percent:.0f}%" + (" AC" if battery.power_plugged else "")
            if battery
            else "N/A"
        )
    except OSError:
        power = "N/A"
    net = psutil.net_io_counters()
    return dict(
        power=power,
        memory=round(psutil.Process().memory_info().rss / 1048576),
        traffic=net.bytes_sent + net.bytes_recv if net else -1,
        warnings=" • ".join(notes),
    )
