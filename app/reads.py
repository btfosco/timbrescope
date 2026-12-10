"""Reading a kept run's recording off the window's path.

Whatever needs a run's recording (its analysis again under today's settings, a DAC tone's spectrum drawn from its raw
capture, a spectrum's columns for another axis or a zoomed stretch, an overlay analysed as the page is set) is a read:
it has an identity (the slot it fills, the run, what it is for, and what it is worked out with), it is worked out in a
thread of its own with the controller's lock released, and its result is applied under the lock only if nothing has
taken its place meanwhile. One read at a time a slot: a newer read of the same slot waits for the one at work and takes
the place of any still waiting (whose result, if it comes, is dropped), so changes made quickly never pile up and an
older result never lands over a newer one. The window sees the reads at work in the state (`reading`), says in place
what each is for, and follows nothing that has been superseded.

The controller owns the one registry (Controller._reads) and its lock."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

# what a read is for, as the state says it (the window words each one)
PURPOSES = ("analysis", "spectrum", "axis", "zoom", "overlay")


class Read:
    """One read of a recording: its slot (what it fills: ("analysis", page), ("spectrum", page), ...), its identity
    (the same identity asked again joins it), the page and run it is for, and how it ended."""

    def __init__(self, slot: Tuple[str, str], ident: Any, page: str, run: str, what: str):
        self.slot, self.ident, self.page, self.run, self.what = slot, ident, page, run, what
        self.since = time.time()
        self.state = "waiting"                         # waiting (behind another of its slot), reading, done, failed, superseded
        self.result: Any = None
        self.error: Optional[BaseException] = None
        self.superseded = False
        self.successor: Optional["Read"] = None        # the read of its slot that took its place
        self.ended = threading.Event()

    @property
    def active(self) -> bool:
        return self.state in ("waiting", "reading")

    def public(self) -> dict:
        return {"page": self.page, "run": self.run, "for": self.what, "state": self.state,
                "since": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.since))}


class Reads:
    """The reads of the open project. Every method but `wait` is called with the controller's lock held."""

    def __init__(self, lock, changed: Callable[[], None]):
        self.lock = lock
        self.changed = changed                         # (the lock held) the state moved: the window is told
        self.slots: Dict[Tuple[str, str], Read] = {}   # the newest read of each slot, while it is at work
        # a test hook (the tests and the self-test, never the program's own path): while set to an Event not yet set,
        # a read's result waits for it before it is applied, so a slow read can be watched without a slow computer
        self.gate: Optional[threading.Event] = None

    def find(self, slot) -> Optional[Read]:
        r = self.slots.get(slot)
        return r if r is not None and r.active else None

    def start(self, slot, ident, page: str, run: str, what: str, work: Callable[[], Any],
              apply: Optional[Callable[[Read], None]] = None) -> Read:
        """The read of `slot` with identity `ident`: the one at work if it is the same, else a new one that takes the
        place of any still waiting in that slot. `work` runs without the lock; `apply(read)` runs with it held, once
        the read has ended and only if nothing took its place (read.result or read.error set)."""
        cur = self.slots.get(slot)
        if cur is not None and cur.active and cur.ident == ident and not cur.superseded:
            return cur
        before = cur if cur is not None and cur.active else None
        if before is not None:
            before.superseded = True                   # its result, if it comes, is dropped
        r0 = Read(slot, ident, page, run, what)
        if before is not None:
            before.successor = r0
        r = r0
        self.slots[slot] = r
        threading.Thread(target=self._run, args=(r, before, work, apply), name=f"qa403-read-{what}", daemon=True).start()
        self.changed()
        return r

    def drop(self, slot) -> None:
        """What `slot` reads is no longer wanted (its run let go, its page shown otherwise): its result is dropped."""
        r = self.slots.pop(slot, None)
        if r is not None and r.active:
            r.superseded = True
            self.changed()

    def drop_all(self) -> None:
        for slot in list(self.slots):
            self.drop(slot)

    def public(self) -> List[dict]:
        return [r.public() for r in self.slots.values() if r.active and not r.superseded]

    def _run(self, r: Read, before: Optional[Read], work, apply) -> None:
        if before is not None:
            before.ended.wait()                        # one at a time a slot: never a pile of the same work
        with self.lock:
            if r.superseded:
                return self._end(r, "superseded")
            r.state = "reading"
            self.changed()
        try:
            r.result = work()
        except BaseException as e:                     # noqa: BLE001  (said where the read is shown)
            r.error = e
        gate = self.gate
        if gate is not None:
            gate.wait(120.0)
        with self.lock:
            if r.superseded:
                return self._end(r, "superseded")
            if apply is not None:
                try:
                    apply(r)                           # (it may find the page moved on, and mark the read superseded)
                except Exception as e:                 # noqa: BLE001
                    r.error = r.error or e
            self._end(r, "superseded" if r.superseded else "failed" if r.error is not None else "done")

    def _end(self, r: Read, state: str) -> None:
        r.state = state
        if self.slots.get(r.slot) is r:
            del self.slots[r.slot]
        r.ended.set()
        self.changed()


def wait(read: Read, timeout: float = 600.0) -> Read:
    """Wait for a read to end, the controller's lock not held."""
    read.ended.wait(timeout)
    return read
