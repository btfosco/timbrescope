"""What the window can call (window.pywebview.api.*). Thin: the Backend does the work."""
from __future__ import annotations

import threading
from typing import Optional


class Api:
    def __init__(self, backend, smoke: Optional[str] = None):          # smoke: None, "demo" or "hw"
        self._backend = backend
        self._smoke = smoke
        self._smoke_result: Optional[dict] = None
        self._window = None

    def hello(self) -> dict:
        st = self._backend.status()
        st["smoke"] = self._smoke
        return st

    def connect(self, demo=None) -> dict:
        return self._backend.connect(demo)

    def status(self) -> dict:
        return self._backend.status()

    def start(self, cfg: dict) -> dict:
        return self._backend.start(cfg)

    def stop(self) -> dict:
        return self._backend.stop()

    def set_tone(self, freq, level, channels=None) -> dict:
        return self._backend.set_tone(freq, level, channels)

    def set_range(self, dbv) -> dict:
        return self._backend.set_range(dbv)

    def set_window(self, name) -> dict:
        return self._backend.set_window(name)

    def latest(self, after=0):
        return self._backend.latest_after(after)

    def log(self, message) -> dict:
        print("[window]", message, flush=True)
        return {"ok": True}

    def smoke_report(self, result: dict) -> dict:
        self._smoke_result = result
        if self._window is not None:          # close a moment later, so this call can return to the page first
            threading.Timer(0.2, self._window.destroy).start()
        return {"ok": True}
