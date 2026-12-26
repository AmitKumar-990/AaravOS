"""Thread-owned Windows hotkey. Cancellation events do not wait for Qt."""

import ctypes
from ctypes import wintypes
from threading import Thread, Event


class Hotkey(Thread):
    def __init__(self, trigger):
        super().__init__(daemon=True)
        self.trigger = trigger
        self.ready = Event()
        self.registered = False
        self.done = Event()

    def run(self):
        api = ctypes.windll.user32
        self.registered = bool(api.RegisterHotKey(None, 1, 0x4003, 0x1B))
        self.ready.set()
        if not self.registered:
            return
        try:
            message = wintypes.MSG()
            while not self.done.wait(0.025):
                if api.PeekMessageW(ctypes.byref(message), None, 0x312, 0x312, 1):
                    self.trigger()
        finally:
            api.UnregisterHotKey(None, 1)
