"""Default Windows playback endpoint. Only bounded, verified changes."""

import ctypes as c
from uuid import UUID
from contextlib import contextmanager
from .desktop import GUI


@contextmanager
def _endpoint(muting: bool = False):
    import pythoncom

    pythoncom.CoInitialize()
    try:
        owned = []

        def guid(text):
            return c.create_string_buffer(UUID(text).bytes_le)

        def call(obj, index, types, *args):
            table = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p))).contents
            fn = c.WINFUNCTYPE(c.c_long, c.c_void_p, *types)(table[index])
            if fn(obj, *args) < 0:
                raise OSError("Audio endpoint unavailable")

        try:
            enumerator = c.c_void_p()
            ptr = c.c_void_p
            if (
                c.windll.ole32.CoCreateInstance(
                    guid("BCDE0395-E52F-467C-8E3D-C4579291692E"),
                    None,
                    1,
                    guid("A95664D2-9614-4F35-A746-DE8DB63617E6"),
                    c.byref(enumerator),
                )
                < 0
            ):
                raise OSError("Cannot enumerate playback endpoints")
            owned.append(enumerator)
            device = ptr()
            call(enumerator, 4, [c.c_int, c.c_int, ptr], 0, 1, c.byref(device))
            owned.append(device)
            volume = ptr()
            call(
                device,
                3,
                [ptr, c.c_ulong, ptr, ptr],
                guid("5CDF2C82-841E-4546-9722-0CF74078229A"),
                23,
                None,
                c.byref(volume),
            )
            owned.append(volume)

            def read():
                scalar = c.c_float()
                call(volume, 9, [ptr], c.byref(scalar))
                return scalar.value

            def write(scalar):
                call(volume, 7, [c.c_float, ptr], scalar, None)

            def muted():
                result = c.c_int()
                call(volume, 15, [ptr], c.byref(result))
                return bool(result.value)

            def mute(flag):
                call(volume, 14, [c.c_int, ptr], int(flag), None)

            yield (muted, mute) if muting else (read, write)
        finally:
            for item in reversed(owned):
                call(item, 2, [])
    finally:
        pythoncom.CoUninitialize()


@contextmanager
def restore_after_test():
    with _endpoint() as (read, write):
        original = read()
        try:
            yield
        finally:
            with GUI:
                write(original)
                if abs(read() - original) > 0.0001:
                    raise OSError("Original volume not restored")


def set_mute(flag: bool) -> str:
    with GUI, _endpoint(True) as (read, write):
        write(flag)
        if read() != flag:
            raise OSError("Mute readback failed")
    return "Playback muted" if flag else "Playback unmuted"


def endpoint(delta: int, *, absolute: int | None = None, trial: bool = False) -> str:
    if absolute is not None and not 0 <= absolute <= 100:
        raise ValueError("Invalid volume")
    if delta not in (-5, 0, 5):
        raise ValueError("Unsupported volume step")
    with GUI, _endpoint() as (read, write):
        old = read()
        if trial:
            try:
                write(0.5)
                if abs(read() - 0.5) > 0.015:
                    raise OSError("50 percent readback failed")
            finally:
                write(old)
                if abs(read() - old) > 0.0001:
                    raise OSError("Original volume not restored")
            return "50 percent verified and original scalar restored"
        target = max(0, min(1, old + delta / 100))
        if absolute is not None:
            target = absolute / 100
        if delta or absolute is not None:
            write(target)
        actual = read()
        if abs(actual - target) > 0.015:
            raise OSError("Volume readback mismatch")
        return f"Verified volume {old:.0%} to {actual:.0%}"
