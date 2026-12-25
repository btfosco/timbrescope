"""An analyzer that loses frames when the computer is late, for the tests of a listening run.

The simulated analyzer (qa403.fake) makes its data when it is asked for it, so a late reader loses nothing on it. Here the
real stream of the USB transport (qa403.transport._UsbStream, its threads and its locks) runs over a modelled device whose
clock never waits: each transfer takes its place in time as it is queued, and what falls due while no transfer is queued
is gone. THAT THE FRAMES ARE DROPPED IS AN ASSUMPTION ABOUT THE REAL UNIT: it may pause instead, or hold some back; nobody
has seen what it does. The lengths these tests give are the model's. A transfer that ends longer after it was queued than
its timeout allows comes back timed out, as libusb's do.

Every frame is numbered: its number is in the two inputs' raw values, and numbers() reads it back out of a run's volts."""
import collections
import ctypes
import threading
import time
import types

import numpy as np

from qa403 import QA403
from qa403 import protocol as P
from qa403 import transport as T
from qa403.fake import FakeAnalyzer

CHUNK = P.CHUNK_FRAMES
FS = 192000
SILENCE = bytes(P.CHUNK_BYTES)
TIMED_OUT = 2


def encode(first, n=CHUNK):
    k = np.arange(first, first + n)
    return P.interleave_in((k & 0xFFF) << 12, (k >> 12) << 12)


class Device:
    """Stands in for usb1, its context and the analyzer's handle."""

    def __init__(self, fs):
        self.fs, self.lock = fs, threading.Lock()
        self.due = []                           # (when, the transfer), in order
        self.ends = {P.EP_DATA_IN: 0.0, P.EP_DATA_OUT: 0.0}
        self.t0 = None
        self.lost = []                          # (number of the first frame lost, how many): the truth
        self.timeouts = set()
        self.pump_threads = set()
        self.usb1 = types.SimpleNamespace(TRANSFER_COMPLETED=0, TRANSFER_CANCELLED=3, TRANSFER_NO_DEVICE=5, USBError=OSError,
                                          USBErrorNoDevice=ConnectionError, USBErrorNotFound=LookupError, USBErrorIO=IOError,
                                          USBErrorPipe=BrokenPipeError)

    def getTransfer(self):
        return Transfer(self)

    def queue(self, tr):
        now = time.monotonic()
        with self.lock:
            if self.t0 is None:
                self.t0, self.ends = now, dict.fromkeys(self.ends, now)
            end = self.ends[tr.ep]
            start = max(end, now) if tr.idx else end      # (the first ones are where time begins)
            if tr.ep == P.EP_DATA_IN and start > end:
                self.lost.append((round((end - self.t0) * self.fs), round((now - end) * self.fs)))
            self.ends[tr.ep] = start + CHUNK / self.fs
            tr.first, tr.out, tr.queued = round((start - self.t0) * self.fs), True, now
            self.timeouts.add(tr.timeout)
            self.due.append((self.ends[tr.ep], tr))
            self.due.sort(key=lambda x: x[0])

    def cancel(self, tr):
        with self.lock:
            tr.status = self.usb1.TRANSFER_CANCELLED
            self.due = sorted([(0.0 if t is tr else w, t) for w, t in self.due], key=lambda x: x[0])

    def handleEventsTimeout(self, timeout):
        self.pump_threads.add(threading.current_thread().name)
        now = time.monotonic()
        with self.lock:
            ready = [x for x in self.due if x[0] <= now]
            self.due = self.due[len(ready):]
            wait = min(timeout, self.due[0][0] - now) if self.due else min(timeout, 0.002)
        for when, tr in ready:
            tr.out = False
            if tr.status == 0 and when - tr.queued > tr.timeout / 1000:
                tr.status = TIMED_OUT
            tr.done(tr)
        if not ready:
            time.sleep(max(0.0, wait))

    bulkWrite = lambda self, *a: 8  # noqa: E731
    bulkRead = lambda self, *a: bytes(4)  # noqa: E731
    getByVendorIDAndProductID = lambda self, *a: self  # noqa: E731


class Transfer:
    def __init__(self, dev):
        self.dev = dev

    def setBulk(self, ep, buf, callback, user_data, timeout):
        self.ep, self.done, self.idx, self.timeout, self.status, self.out, self.first = ep, callback, user_data, timeout, 0, False, 0

    submit = lambda self: self.dev.queue(self)  # noqa: E731
    cancel = lambda self: self.dev.cancel(self)  # noqa: E731
    getEndpoint = lambda self: self.ep  # noqa: E731
    getUserData = lambda self: self.idx  # noqa: E731
    getStatus = lambda self: self.status  # noqa: E731
    getBuffer = lambda self: encode(self.first) if self.ep == P.EP_DATA_IN else SILENCE  # noqa: E731
    getActualLength = lambda self: P.CHUNK_BYTES  # noqa: E731
    isSubmitted = lambda self: self.out  # noqa: E731


# sleeps with the interpreter's lock held: every thread of the program stands still
stop_the_program = ctypes.PyDLL(None).usleep


class LateReader:
    """The stream, its reading thread held up before the given transfers: {number: seconds}. `whole`: the whole program is."""

    def __init__(self, st, late, whole):
        self.__dict__.update(st=st, late=dict(late), whole=whole, n=0)

    def __getattr__(self, name):
        return getattr(self.st, name)

    def get(self, *a, **k):
        hold = self.late.pop(self.n, None)
        self.n += 1
        if hold:
            stop_the_program(int(hold * 1e6)) if self.whole else time.sleep(hold)
        return self.st.get(*a, **k)


def analyzer(fs=FS, late=(), whole=False):
    """(a connected QA403 on +42 dBV whose continuous streams are the model's, the list of the modelled devices: one a
    stream). Registers and single acquisitions are the simulated analyzer's."""
    fake = FakeAnalyzer(realtime=True, noise=False)
    qa = QA403(fake, relock_s=0, sample_rate=fs)
    qa.connect()
    qa.set_input_range(42)
    qa._input_changed_at -= 100
    qa.settle_s = 0.0
    devices = []

    def open_stream(*a, **k):
        dev = Device(fs)
        t = T.UsbTransport()
        t._usb1, t._h, t._ctx, t.ping_in_streams = dev.usb1, dev, dev, False
        devices.append(dev)
        return LateReader(t.open_stream(*a, **k), late, whole)
    fake.open_stream = open_stream
    return qa, devices


def numbers(qa, left, right, rng=42):
    """The number of each frame of a run's volts; 0 where a run put silence in."""
    unit = [P.FULL_SCALE / (10 ** (db / 20) * 10 ** ((rng - 6) / 20)) / 4096 for db in qa.calibration.adc_db[rng]]
    low, high = (np.rint(np.asarray(x, float) * u).astype(np.int64) for x, u in zip((left, right), unit))
    return (high << 12) | low


def gaps(k):
    """[(place, frames missing just before it)] in a run of frame numbers."""
    d = np.diff(k)
    return [(int(i) + 1, int(d[i]) - 1) for i in np.flatnonzero(d != 1)]
