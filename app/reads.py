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

import collections
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from dac.dsd.watch import NotWanted, asking as _asking

# what a read is for, as the state says it (the window words each one)
PURPOSES = ("analysis", "spectrum", "axis", "zoom", "overlay")


class Read:
    """One read of a recording: its slot (what it fills: ("analysis", page), ("spectrum", page), ...), its identity
    (the same identity asked again joins it), the page and run it is for, and how it ended."""

    def __init__(self, slot: Tuple[str, str], ident: Any, page: str, run: str, what: str):
        self.slot, self.ident, self.page, self.run, self.what = slot, ident, page, run, what
        self.since = time.time()
        self.state = "waiting"                         # waiting (behind another of its slot), held (till a measurement's
                                                       # capture ends), reading, done, failed, superseded
        self.result: Any = None
        self.error: Optional[BaseException] = None
        self.superseded = False
        self.asked_later = False                       # a request in the window's form was told to ask again once it ends
        self.successor: Optional["Read"] = None        # the read of its slot that took its place
        self.extra: Dict[str, Any] = {}                # said with it in the state (an analysis: the settings it applies)
        self.ended = threading.Event()

    @property
    def active(self) -> bool:
        return self.state in ("waiting", "held", "reading")

    def public(self) -> dict:
        return dict({"page": self.page, "run": self.run, "for": self.what, "state": self.state,
                     "since": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.since))}, **self.extra)


def _wanted(read: Read) -> None:
    """Asked between the pieces of a DSD signal a read makes again, which takes up to minutes (dac.dsd.watch): a read whose
    place is taken gives it up, and the newer one starts."""
    if read.superseded:
        raise NotWanted("a newer read took this one's place")


class Failed:
    """Why a read with no page to land on failed, kept for the request that was told to ask again once it had ended."""

    def __init__(self, error: BaseException):
        self.error = error


class Reads:
    """The reads of the open project. Every method but `wait` is called with the controller's lock held.

    A slot has at most one worker (the read at work, known to the slot until it ends, even once dropped) and at most
    one read waiting for it, the newest: a newer one takes its place and the one it replaced ends at once (its
    successor named, so whoever waited on it can follow). A read always ends: its thread's every path sets `ended`,
    and a thread that cannot be started ends its read as failed. While `held()` (a measurement capturing), a read
    waits before its work starts: the measurement's capture and timing come first."""

    def __init__(self, lock, changed: Callable[[], None]):
        self.lock = lock
        self.changed = changed                         # (the lock held) the state moved: the window is told
        self.workers: Dict[Tuple[str, str], Read] = {}     # the read at work in each slot (dropped ones too, till they end)
        self.waiting: Dict[Tuple[str, str], tuple] = {}    # the newest read waiting for the slot's worker: (read, work, apply)
        self.held: Callable[[], bool] = lambda: False
        self.calm = threading.Condition(lock)          # notified when a measurement ends (Controller._reads_free)
        # a test hook (the tests and the self-test, never the program's own path): while set to an Event not yet set,
        # a read's result waits for it before it is applied, so a slow read can be watched without a slow computer
        self.gate: Optional[threading.Event] = None
        # what reads with no page to land on (an overlay, a zoom) brought, by slot and identity, the newest 16: a request asked
        # again once its read has ended (the window's, which never waits) is answered from here
        self.kept: "collections.OrderedDict" = collections.OrderedDict()

    def find(self, slot) -> Optional[Read]:
        w = self.waiting.get(slot)
        if w is not None and not w[0].superseded:
            return w[0]
        r = self.workers.get(slot)
        return r if r is not None and r.active and not r.superseded else None

    def start(self, slot, ident, page: str, run: str, what: str, work: Callable[[], Any],
              apply: Optional[Callable[[Read], None]] = None) -> Read:
        """The read of `slot` with identity `ident` (the caller puts the project in it): the one at work or waiting if
        it is the same, else a new one that takes the place of any still waiting in that slot and of the one at work
        (whose result is then dropped). `work` runs without the lock; `apply(read)` runs with it held, once the read
        has ended and only if nothing took its place (read.result or read.error set)."""
        cur = self.find(slot)
        if cur is not None and cur.ident == ident:
            return cur
        r = Read(slot, ident, page, run, what)
        w = self.waiting.pop(slot, None)
        if w is not None:                              # the one waiting never starts: it ends now, its place taken
            w[0].superseded, w[0].successor = True, r
            self._end(w[0], "superseded")
        worker = self.workers.get(slot)
        if worker is not None and worker.active:
            if not worker.superseded:
                worker.superseded, worker.successor = True, r
            self.waiting[slot] = (r, work, apply)      # it starts when the worker ends: one at a time a slot
        else:
            self._launch(r, work, apply)
        self.changed()
        return r

    def _launch(self, r: Read, work, apply) -> None:
        self.workers[r.slot] = r
        try:
            threading.Thread(target=self._run, args=(r, work, apply), name=f"qa403-read-{r.what}", daemon=True).start()
        except BaseException as e:                     # noqa: BLE001  (no thread: the read ends, failed, and says why)
            r.error = e
            if self.workers.get(r.slot) is r:
                del self.workers[r.slot]
            if apply is not None and not r.superseded:
                try:
                    apply(r)                           # (as any failed read: the page says why, the last good stays)
                except Exception:                      # noqa: BLE001
                    pass
            self._end(r, "failed")

    def drop(self, slot) -> None:
        """What `slot` reads is no longer wanted (its run let go, its page shown otherwise): the read waiting ends at
        once; the worker, which is stopped only while it makes a long DSD signal again (_wanted), stays known to the slot
        until it ends, its result dropped."""
        w = self.waiting.pop(slot, None)
        if w is not None:
            w[0].superseded = True
            self._end(w[0], "superseded")
        r = self.workers.get(slot)
        if r is not None and r.active and not r.superseded:
            r.superseded = True
            self.changed()

    def drop_run(self, run: str) -> None:
        """Every read of run `run` (gone to the Trash, or purged), and nothing kept of any."""
        self.kept.clear()
        for slot in set(self.workers) | set(self.waiting):
            r = self.find(slot)
            if r is not None and r.run == run:
                self.drop(slot)

    def drop_all(self) -> None:
        self.kept.clear()
        for slot in set(self.workers) | set(self.waiting):
            self.drop(slot)

    def public(self) -> List[dict]:
        out = [r.public() for r in self.workers.values() if r.active and not r.superseded]
        return out + [w[0].public() for w in self.waiting.values() if not w[0].superseded]

    def at_work(self) -> int:
        """How many threads are reading just now (dropped ones included)."""
        return sum(1 for r in self.workers.values() if r.active)

    def _run(self, r: Read, work, apply) -> None:
        state = "failed"
        try:
            with self.lock:
                while self.held() and not r.superseded:    # (a measurement capturing: it comes first, said so)
                    if r.state != "held":
                        r.state = "held"
                        self.changed()
                    self.calm.wait(1.0)
                if r.superseded:
                    state = "superseded"
                    return
                r.state = "reading"
                self.changed()
            try:
                with _asking(lambda: _wanted(r)):
                    r.result = work()
            except BaseException as e:                 # noqa: BLE001  (said where the read is shown)
                r.error = e
            gate = self.gate
            if gate is not None:
                gate.wait(120.0)
            with self.lock:
                if r.superseded:
                    state = "superseded"
                    return
                if apply is not None:
                    try:
                        apply(r)                       # (it may find the page moved on, and mark the read superseded)
                    except Exception as e:             # noqa: BLE001
                        r.error = r.error or e
                elif r.error is None or r.asked_later:
                    # (a failure is kept only for a request told to ask again: it is told why, never left to ask for ever)
                    self.kept[(r.slot, r.ident)] = r.result if r.error is None else Failed(r.error)
                    while len(self.kept) > 16:
                        self.kept.popitem(last=False)
                state = "superseded" if r.superseded else "failed" if r.error is not None else "done"
        except BaseException as e:                     # noqa: BLE001  (whatever it was: the read still ends)
            r.error = r.error or e
            state = "failed"
        finally:
            with self.lock:
                self._end(r, state)
                if self.workers.get(r.slot) is r:
                    del self.workers[r.slot]
                    nxt = self.waiting.pop(r.slot, None)
                    if nxt is not None:                # the newest waiting read: its turn
                        self._launch(*nxt)

    def _end(self, r: Read, state: str) -> None:
        if r.ended.is_set():
            return
        r.state = state
        r.result = r.result if state == "done" else None      # (nothing kept of a read whose result is dropped)
        r.ended.set()
        try:
            self.changed()
        except Exception:                              # noqa: BLE001  (the read has ended whatever the state's bump did)
            pass


def wait(read: Read, timeout: float = 600.0) -> Read:
    """Wait for a read to end, the controller's lock not held."""
    read.ended.wait(timeout)
    return read
