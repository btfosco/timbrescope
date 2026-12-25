"""While a block is being captured the state is bumped once a second (docs/api.md, the job's capture progress). A
block that starts just as the ticker of the one before retires still gets its ticks: the ticker's last look and the
capture's change are made under the same lock (the program's own way).

A Controller with no analyzer, the job stood in for by a plain object; the ticker held just before its last look."""
import threading
import time
import types

from app.controller import Controller
from app.store import Store


class _HeldLock:
    """The ticker's lock, held for the ticker on its way in once it has seen no capture, until `go`."""

    def __init__(self, c):
        self.c, self.real = c, threading.Lock()
        self.at, self.go, self.done = threading.Event(), threading.Event(), False

    def __enter__(self):
        job = self.c.job
        if (not self.done and threading.current_thread().name == "qa403-app-capture" and job is not None
                and job.capture is None):
            self.done = True
            self.at.set()
            self.go.wait(5)
        self.real.acquire()
        return self

    def __exit__(self, *a):
        self.real.release()


def test_a_block_started_as_the_ticker_retires_still_ticks(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        job = types.SimpleNamespace(state="running", kind="measure", capture=None, thread=None)
        with c.lock:
            c.job = job
        held = _HeldLock(c)
        c._tick_lock = held
        c._on_capture(5.0)                               # a block: the ticker starts
        assert c._capture_ticker is not None
        c._on_capture(None)                              # the block ends
        assert held.at.wait(5)                           # the ticker on its way out
        c._on_capture(5.0)                               # the next block starts just then
        held.go.set()
        rev = c.rev
        time.sleep(2.5)
        t = c._capture_ticker
        assert t is not None and t.is_alive(), "the new block has no ticker"
        assert c.rev >= rev + 2, "no per-second update for the new block"
    finally:
        job.state, job.capture = "done", None
        c.shutdown()
