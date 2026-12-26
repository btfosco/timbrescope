"""An analyzer that loses frames, or pauses, when the computer is late, for the tests of a listening run and of single
acquisitions (single: the real UsbTransport._stream over the same modelled device).

The simulated analyzer (qa403.fake) makes its data when it is asked for it, so a late reader loses nothing on it. Here the
real stream of the USB transport (qa403.transport._UsbStream, its threads and its locks) runs over a modelled device whose
clock never waits: each transfer takes its place in time as it is queued, and what falls due while no transfer is queued
is gone. Told to (`pauses`), it waits instead: what it sends stays consecutive, and only comes later. WHICH OF THE TWO A
REAL UNIT DOES IS NOT KNOWN, nor whether it does a third thing: nobody has seen it. The lengths these tests give are the
model's. A transfer that ends longer after it was queued than its timeout allows comes back timed out, as libusb's do. The
model can also refuse to queue one (`refuse`), and never give the queued ones back (`stuck`).

Every frame is numbered: its number is in the two inputs' raw values, and numbers() reads it back out of a run's volts. The
simulated analyzer numbers its frames the same way with Numbered as its source."""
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


class NotFound(OSError):
    """usb1's error for a device that has left the bus."""


class Device:
    """Stands in for usb1, its context and the analyzer's handle."""

    def __init__(self, fs, pauses=False, refuse=None):
        self.fs, self.lock = fs, threading.Lock()
        self.pauses = pauses
        self.refuse = refuse or (lambda ep, k: False)      # (endpoint, the how-manieth submission on it, from 1): not queued; or the error for it
        self.asked = {P.EP_DATA_IN: 0, P.EP_DATA_OUT: 0}
        self.sent = {P.EP_DATA_IN: 0, P.EP_DATA_OUT: 0}
        self.paused = []                        # (number of the first frame after a pause, how many frames long it was)
        self.stuck = False
        self.gone = False                       # unplugged: no longer on the bus
        self.stops = 0                          # times the stream was told to stop
        self.due = []                           # (when, the transfer), in order
        self.ends = {P.EP_DATA_IN: 0.0, P.EP_DATA_OUT: 0.0}
        self.t0 = None
        self.lost = []                          # (number of the first frame lost, how many): the truth
        self.timeouts = set()
        self.pump_threads = set()
        self.late, self.whole = {}, False       # single(): the program held up before it hands over these pairs, {number: s}
        self.asked_for = 0                      # getTransfer calls: two a pair
        self.handed, self.ended = [], []        # (endpoint, number) of each transfer queued, and (.., .., its status) as it ended
        self.usb1 = types.SimpleNamespace(TRANSFER_COMPLETED=0, TRANSFER_CANCELLED=3, TRANSFER_NO_DEVICE=5, USBError=OSError,
                                          USBErrorNoDevice=ConnectionError, USBErrorNotFound=NotFound, USBErrorIO=IOError,
                                          USBErrorPipe=BrokenPipeError)

    def getTransfer(self):
        k, half = divmod(self.asked_for, 2)
        self.asked_for += 1
        hold = self.late.pop(k, None) if not half else None
        if hold:
            stop_the_program(int(hold * 1e6)) if self.whole else time.sleep(hold)
        return Transfer(self)

    def queue(self, tr):
        now = time.monotonic()
        with self.lock:
            self.asked[tr.ep] += 1
            no = self.refuse(tr.ep, self.asked[tr.ep])
            if no:
                raise no if isinstance(no, OSError) else OSError("no room for another transfer")
            if self.t0 is None:
                self.t0, self.ends = now, dict.fromkeys(self.ends, now)
            end = self.ends[tr.ep]
            start = max(end, now) if tr.idx else end      # (the first ones are where time begins)
            if tr.ep == P.EP_DATA_IN and start > end:
                a, b = round((end - self.t0) * self.fs), round((start - self.t0) * self.fs)
                if self.pauses:
                    self.paused.append((self.sent[tr.ep], b - a))
                else:
                    self.lost.append((a, b - a))
            self.ends[tr.ep] = start + CHUNK / self.fs
            tr.first, tr.out, tr.queued = self.sent[tr.ep] if self.pauses else round((start - self.t0) * self.fs), True, now
            self.sent[tr.ep] += CHUNK
            self.timeouts.add(tr.timeout)
            self.handed.append((tr.ep, tr.idx))
            self.due.append((self.ends[tr.ep], tr))
            self.due.sort(key=lambda x: x[0])

    def cancel(self, tr):
        with self.lock:
            if self.stuck:
                return
            tr.status = self.usb1.TRANSFER_CANCELLED
            self.due = sorted([(0.0 if t is tr else w, t) for w, t in self.due], key=lambda x: x[0])

    def handleEventsTimeout(self, timeout):
        self.pump_threads.add(threading.current_thread().name)
        now = time.monotonic()
        with self.lock:
            ready = [x for x in self.due if x[0] <= now] if not self.stuck else []
            self.due = self.due[len(ready):]
            wait = min(timeout, self.due[0][0] - now) if self.due else min(timeout, 0.002)
        for when, tr in ready:
            tr.out = False
            if tr.status == 0 and when - tr.queued > tr.timeout / 1000:
                tr.status = TIMED_OUT
            self.ended.append((tr.ep, tr.idx, tr.status))
            tr.done(tr)
        if not ready:
            time.sleep(max(0.0, wait))

    def bulkWrite(self, ep, data, timeout):
        self.stops += data == P.pack_write(P.REG_STREAM, P.STREAM_STOP)
        return 8

    bulkRead = lambda self, *a: bytes(4)  # noqa: E731
    getByVendorIDAndProductID = lambda self, *a: None if self.gone else self  # noqa: E731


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


def heard(lost, first, n):
    """The numbers of the n frames that come from number `first` on, the `lost` [(number of the first, how many)] never sent."""
    k = np.arange(first, first + n + sum(m for _, m in lost))
    for a, m in lost:
        k = k[(k < a) | (k >= a + m)]
    return k[:n]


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


def analyzer(fs=FS, late=(), whole=False, **how):
    """(a connected QA403 on +42 dBV whose continuous streams are the model's, the list of the modelled devices: one a
    stream). Registers and single acquisitions are the simulated analyzer's. how: the Device's own."""
    fake = FakeAnalyzer(realtime=True, noise=False)
    qa = QA403(fake, relock_s=0, sample_rate=fs)
    qa.connect()
    qa.set_input_range(42)
    qa._input_changed_at -= 100
    qa.settle_s = 0.0
    devices = []

    def open_stream(*a, **k):
        dev = Device(fs, **how)
        t = T.UsbTransport()
        t._usb1, t._h, t._ctx, t.ping_in_streams = dev.usb1, dev, dev, False
        devices.append(dev)
        return LateReader(t.open_stream(*a, **k), late, whole)
    fake.open_stream = open_stream
    return qa, devices


def single(fs=FS, late=(), whole=False, clock=None, **how):
    """(a connected QA403 on +42 dBV whose single acquisitions are the model's, the list of the modelled devices: one an
    acquisition). late: in the first acquisition, the program held up before it hands over these pairs of transfers,
    {number: seconds}; whole: with every thread of it. clock: the sample rate the device really runs at, for one that takes
    its time. how: the Device's own."""
    fake = FakeAnalyzer(noise=False)
    qa = QA403(fake, relock_s=0, sample_rate=fs)
    qa.connect()
    qa.set_input_range(42)
    qa._input_changed_at -= 100
    qa.settle_s = 0.0
    devices = []

    def stream(out, in_flight=None, started=None, stop=None, stop_gate=None, times=None):
        dev = Device(clock or fs, **how)
        dev.late, dev.whole = dict(late) if not devices else {}, whole
        t = T.UsbTransport()
        t._usb1, t._h, t._ctx, t.ping_in_streams = dev.usb1, dev, dev, False
        devices.append(dev)
        return t.stream(out, in_flight, started, stop, stop_gate, times)
    fake.stream = stream
    return qa, devices


def units(qa, rng):
    """A raw value over 4096 for each volt on IN L and IN R."""
    return [P.FULL_SCALE / (10 ** (db / 20) * 10 ** ((rng - 6) / 20)) / 4096 for db in qa.calibration.adc_db[rng]]


class Numbered:
    """For the simulated analyzer's `source`: every frame carries its number, those it was told to lose counted too."""

    def __init__(self, qa, rng=42):
        self.unit = dict(zip("LR", units(qa, rng)))

    def volts(self, ch, fs, t0, n):
        k = np.arange(n) + round(t0 * fs)
        return (k & 0xFFF if ch == "L" else k >> 12) / self.unit[ch]


def numbers(qa, left, right, rng=42):
    """The number of each frame of a run's volts; 0 where a run put silence in."""
    unit = units(qa, rng)
    low, high = (np.rint(np.asarray(x, float) * u).astype(np.int64) for x, u in zip((left, right), unit))
    return (high << 12) | low


def gaps(k):
    """[(place, frames missing just before it)] in a run of frame numbers."""
    d = np.diff(k)
    return [(int(i) + 1, int(d[i]) - 1) for i in np.flatnonzero(d != 1)]
