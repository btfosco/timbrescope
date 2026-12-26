"""Getting bytes to and from the analyzer: the libusb transport, and the interface the simulated analyzer also
implements (qa403.fake). Nothing here knows about ranges, volts or safety; that is qa403.analyzer."""
from __future__ import annotations

import math
import contextlib
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from . import protocol as P
from . import scheduling
from .errors import AnalyzerBusy, AnalyzerNotFound, QA403Error, ShortRead, Silenced, TransferError, Unplugged

REGISTER_TIMEOUT_MS = 1000
TRANSFER_TIMEOUT_MS = 1000
_NO_LOCK = __import__("contextlib").nullcontext()
OUT_IN_FLIGHT = 5                    # as PyQa40x: up to five output transfers queued, one input read per output
STREAM_QUEUE_S = 0.2                 # every stream keeps at least this much output queued (5 chunks at 48 kHz)
GET_S, PLAY_OUT_S, CANCEL_S = 2.0, 2.0, 2.0      # the longest a continuous stream waits, with that much queued: for a transfer, and as
#                                      it closes for what is queued to play and for what it then cancels


def stream_depth(sample_rate: int, ahead_s: float = STREAM_QUEUE_S) -> int:
    """Output chunks that a single acquisition and a continuous stream keep in flight: OUT_IN_FLIGHT at 48 kHz, and enough
    for STREAM_QUEUE_S at the higher rates, where a chunk lasts 21 or 11 ms. ahead_s: for more than that."""
    return max(OUT_IN_FLIGHT, math.ceil(ahead_s * sample_rate / P.CHUNK_FRAMES))


@dataclass
class StreamStats:
    chunks: int = 0                  # output chunks queued
    underruns: int = 0               # times the queue had run dry when the next chunk arrived: the output may have gapped
    errors: List[int] = field(default_factory=list)


class Stream:
    """A continuous acquisition: put() queues one output chunk (and the input read that goes with it), get() returns
    the input chunks in order (ShortRead, with what it brought, for one that came back short), close() lets the queued output play out and stops streaming. The analyzer streams for as
    long as output keeps coming; put() blocks while `depth` chunks are already queued. False from put(): the chunk isn't
    queued, since no more than `depth` are taken, which is then fewer than were asked for."""

    stats: StreamStats
    depth: int
    arrived: Optional[float] = None          # time.monotonic() as the chunk the last get() returned was complete
    stop_failed: Optional[str] = None        # why close() couldn't stop the analyzer's stream; None: it did, or isn't closed

    def put(self, chunk: bytes) -> Optional[bool]:
        raise NotImplementedError

    def get(self, timeout: Optional[float] = None) -> bytes:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


@dataclass(frozen=True)
class DeviceInfo:
    manufacturer: str
    product: str
    serial: str
    configuration_before: int


class Transport:
    """What the analyzer layer needs from a transport."""

    def open(self) -> DeviceInfo:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def write_register(self, reg: int, value: int) -> None:
        raise NotImplementedError

    def read_register(self, reg: int) -> int:
        raise NotImplementedError

    def stream(self, out: bytes, in_flight: Optional[int] = None, started: Optional[Callable[..., None]] = None,
               stop: Optional[Callable[[], bool]] = None, stop_gate=None,
               times: Optional[List[Tuple[float, float]]] = None) -> bytes:
        """Play `out` (whole CHUNK_BYTES chunks) and return the same number of bytes from the inputs. in_flight: how
        many output chunks to keep queued (OUT_IN_FLIGHT unless given: stream_depth's, for as long at every rate).
        started: told once the samples flow (QA403.on_started), with the frames already past and the time seen. stop:
        asked before each chunk is handed over, while waiting for a free output slot and while the last chunks drain;
        True stops the stream there (Silenced), nothing more sent. stop_gate: a lock held around the last look at stop
        and the handing over of the chunk (the one a disarm takes). times: a list to put (when it was handed over, when it
        was complete) in for each input transfer, on time.monotonic(), once all have come (arrivals.of_acquisition)."""
        raise NotImplementedError

    def open_stream(self, depth: int, ahead_s: float = STREAM_QUEUE_S) -> Stream:
        """Start a continuous acquisition (see Stream). ahead_s: how long `depth` chunks last, where that is more than
        usual: every wait that has to outlast the queue is as much longer."""
        raise NotImplementedError

    def is_streaming(self) -> bool:
        """Whether a continuous stream is open. Register traffic must wait while it is: tonebench saw a register
        exchange during in-flight sample transfers hang a QA403 until it was power-cycled."""
        return False

    def io_lock(self):
        """The lock that serialises register exchanges and acquisitions (a transport without one returns a dummy)."""
        lock = getattr(self, "_io", None)
        return lock if lock is not None else _NO_LOCK

    ping_in_streams = False          # may the LINK ping run while samples are streaming?
    last_ping = -1e9                 # time.monotonic() of the last ping, wherever it came from

    def ping(self) -> bool:
        """Write a fresh pattern to the scratch register and read it back: keeps LINK lit and proves the link. True when
        the pattern came back."""
        with self.io_lock():
            self._ping_n = (getattr(self, "_ping_n", 0) + 1) & 0xFFFF
            value = 0x51A40000 | self._ping_n
            self.write_register(P.REG_SCRATCH, value)
            ok = self.read_register(P.REG_SCRATCH) == value
            self.last_ping = time.monotonic()
            return ok


class StartNotice:
    """One acquisition's notice that its samples flow (QA403.on_started), told from a thread of its own: signal(), from
    the USB event pump, only stamps the time and wakes it, so whatever the listener does (start a player, take a lock)
    never holds up the pump or the acquisition's teardown. Told once; a fault of the listener's is its own."""

    def __init__(self, listener: Callable[..., None]):
        self._listener = listener
        self._event = threading.Event()
        self._done = threading.Event()
        self._stamp: Optional[Tuple[int, float]] = None
        self._thread = threading.Thread(target=self._run, name="qa403-started", daemon=True)
        self._thread.start()

    def signal(self, frames_before: int) -> None:
        if self._stamp is None:
            self._stamp = (int(frames_before), time.monotonic())
            self._event.set()

    def _run(self) -> None:
        while not self._done.is_set():
            if self._event.wait(timeout=0.05):
                frames, at = self._stamp
                try:
                    self._listener(frames, at=at)
                except Exception:              # noqa: BLE001  a listener's fault never breaks the acquisition
                    pass
                return

    def close(self) -> None:
        """No more to tell: a notice signalled is told first (briefly waited for), one never signalled is dropped."""
        if self._stamp is None:
            self._done.set()
        self._thread.join(timeout=1.0)
        self._done.set()


class UsbTransport(Transport):
    """The real analyzer over libusb (Homebrew libusb plus the `libusb1` package)."""

    def __init__(self, pid: int = P.PID_QA403):
        self.pid = pid
        self._ctx = None
        self._h = None
        self._io = threading.RLock()      # one register exchange or acquisition at a time, from any thread
        self.continuous = False           # a continuous stream (live, idle tone) is open
        # QuantAsylum's application writes the scratch register during measurements (qa40x-rs's captures), and so does
        # this transport, to keep LINK lit. Tested on the bench 10 Nov 2026; a ping that fails during an acquisition
        # turns it off for the rest of that acquisition (_stream), and the keepalive's for the rest of a live session
        # (QA403.keepalive): this switch stays as it is.
        self.ping_in_streams = True
        self.undrained = 0                # transfers of a single acquisition that never came back: nothing more streams here

    # -- open and close ---------------------------------------------------------------------------------------------
    def open(self) -> DeviceInfo:
        import usb1  # imported here so the rest of the package (and its tests) work without libusb

        self._usb1 = usb1
        self.undrained = 0
        try:
            return self._open(usb1)
        except QA403Error:
            raise
        except usb1.USBError as e:
            # libusb's own errors other than those mapped below (I/O, no device, not found, pipe...): seen while the
            # analyzer re-enumerates after a replug or a wake. Said as this package's own, so whoever is connecting (or
            # looking for a lost analyzer) carries on rather than ending on an error it doesn't know.
            try:
                self.close()
            except Exception:
                pass
            if isinstance(e, (usb1.USBErrorBusy, usb1.USBErrorAccess)):
                raise AnalyzerBusy("The QA403 is in use by another program (QuantAsylum's application, or another "
                                   "window of this one). Close it and try again.") from None
            if isinstance(e, (usb1.USBErrorNoDevice, usb1.USBErrorNotFound)):
                raise AnalyzerNotFound("The QA403 went away as it was being opened (it may still be starting up after "
                                       "being plugged in): wait a moment and connect again.") from None
            raise TransferError(f"The QA403 couldn't be opened ({e}): unplug it, plug it back in and connect again.") from None

    def _open(self, usb1) -> DeviceInfo:
        self._ctx = usb1.USBContext()
        self._ctx.open()
        try:
            h = self._ctx.openByVendorIDAndProductID(P.VID, self.pid)
        except usb1.USBErrorAccess:
            self._abandon()
            raise AnalyzerBusy("The QA403 is there but can't be opened: another program has it.") from None
        if h is None:
            self._abandon()
            raise AnalyzerNotFound("No QA403 on USB. Check the cable; if a virtual machine is running, see that the QA403 "
                                   "isn't passed through to it, so the Mac can use it.")
        self._h = h
        try:
            before = h.getConfiguration()
            if before != 1:                      # macOS leaves the analyzer unconfigured: no driver claims it
                h.setConfiguration(1)
            h.claimInterface(0)
        except (usb1.USBErrorBusy, usb1.USBErrorAccess):
            self.close()
            raise AnalyzerBusy("The QA403 is in use by another program (QuantAsylum's application, or another "
                               "window of this one). Close it and try again.") from None
        self._recover()
        return DeviceInfo(self._string(h.getManufacturer), self._string(h.getProduct),
                          self._string(h.getSerialNumber), before)

    def _recover(self) -> None:
        """Undo what a program that died mid-acquisition leaves behind: register 8 is device state, so the analyzer
        keeps streaming after its host is gone (only a power cycle stopped it, for QuantAsylum's application too, per
        tonebench), and samples or a register answer may be waiting. Stop streaming, then drain both IN endpoints."""
        usb1, h = self._usb1, self._h
        try:
            h.bulkWrite(P.EP_REG_OUT, P.pack_write(P.REG_STREAM, P.STREAM_STOP), REGISTER_TIMEOUT_MS)
        except usb1.USBError:
            pass
        for ep, size in ((P.EP_DATA_IN, P.CHUNK_BYTES), (P.EP_REG_IN, 4)):
            for _ in range(64):
                try:
                    h.bulkRead(ep, size, 50)
                except usb1.USBErrorTimeout:
                    break
                except usb1.USBError:
                    try:
                        h.clearHalt(ep)
                    except usb1.USBError:
                        pass
                    break

    @staticmethod
    def _string(getter) -> str:
        try:
            return getter() or ""
        except Exception:
            return ""

    def close(self) -> None:
        h, ctx = self._h, self._ctx
        self._h = self._ctx = None
        try:
            if h is not None:
                try:
                    h.releaseInterface(0)
                except Exception:
                    pass
                h.close()
        finally:
            if ctx is not None:
                ctx.close()

    def _abandon(self) -> None:
        if self._ctx is not None:
            self._ctx.close()
            self._ctx = None

    # -- registers --------------------------------------------------------------------------------------------------
    def _handle(self):
        if self._h is None:
            raise Unplugged("The analyzer connection is closed.")
        return self._h

    def _gone(self) -> bool:
        """Whether the analyzer has left the bus (an I/O or pipe error can mean either a glitch or an unplug)."""
        try:
            return self._ctx is None or self._ctx.getByVendorIDAndProductID(P.VID, self.pid) is None
        except Exception:
            return False

    def _usb_error(self, e: Exception, what: str) -> Exception:
        usb1 = self._usb1
        if isinstance(e, (usb1.USBErrorNoDevice, usb1.USBErrorNotFound)) or (
                isinstance(e, (usb1.USBErrorIO, usb1.USBErrorPipe)) and self._gone()):
            return Unplugged("The analyzer was unplugged.")
        return TransferError(f"{what} failed: {e}")

    def write_register(self, reg: int, value: int) -> None:
        with self._io:
            try:
                self._handle().bulkWrite(P.EP_REG_OUT, P.pack_write(reg, value), REGISTER_TIMEOUT_MS)
            except self._usb1.USBError as e:
                raise self._usb_error(e, f"register {reg} write") from None

    def read_register(self, reg: int) -> int:
        with self._io:
            try:
                h = self._handle()
                h.bulkWrite(P.EP_REG_OUT, P.pack_read(reg), REGISTER_TIMEOUT_MS)
                return P.unpack_read(h.bulkRead(P.EP_REG_IN, 4, REGISTER_TIMEOUT_MS))
            except self._usb1.USBError as e:
                raise self._usb_error(e, f"register {reg} read") from None

    def is_streaming(self) -> bool:
        return self.continuous

    # -- streaming --------------------------------------------------------------------------------------------------
    def _drained(self) -> None:
        """No stream begins on a connection that still has an acquisition's transfers pending: only opening it anew stops the
        analyzer and drains it (_recover)."""
        if self.undrained:
            n = self.undrained
            raise TransferError(f"{n} USB transfer{'s' if n > 1 else ''} to the analyzer did not come back, so nothing more can be "
                                "played or recorded on this connection. Disconnect the analyzer, then connect it again.")

    def stream(self, out: bytes, in_flight: Optional[int] = None, started: Optional[Callable[..., None]] = None,
               stop: Optional[Callable[[], bool]] = None, stop_gate=None,
               times: Optional[List[Tuple[float, float]]] = None) -> bytes:
        with self._io:
            return self._stream(out, max(OUT_IN_FLIGHT, int(in_flight or 0)), started, stop, stop_gate, times)

    def _stream(self, out: bytes, in_flight: int = OUT_IN_FLIGHT, started: Optional[Callable[..., None]] = None,
                stop_asked: Optional[Callable[[], bool]] = None, gate=None,
                times: Optional[List[Tuple[float, float]]] = None) -> bytes:
        usb1 = self._usb1
        h = self._handle()
        self._drained()
        if not out or len(out) % P.CHUNK_BYTES:
            raise ValueError(f"stream length {len(out)} is not a whole number of {P.CHUNK_BYTES}-byte chunks")
        chunks = [out[i:i + P.CHUNK_BYTES] for i in range(0, len(out), P.CHUNK_BYTES)]
        received: List[Optional[bytes]] = [None] * len(chunks)
        queued, arrived = [0.0] * len(chunks), [0.0] * len(chunks)
        errors: list = []
        free_out = threading.Semaphore(in_flight)
        cv = threading.Condition()
        remaining = [2 * len(chunks)]       # transfers still to complete before the acquisition is whole
        inflight = [0]                      # submitted and not yet completed (what teardown has to wait for)
        finished = threading.Event()

        def done(t):
            at = time.monotonic()               # first of all: when the transfer was complete, as near as can be told
            ep, idx, status = t.getEndpoint(), t.getUserData(), t.getStatus()
            if status != usb1.TRANSFER_COMPLETED:
                errors.append(status)
            elif ep == P.EP_DATA_IN:
                received[idx], arrived[idx] = bytes(t.getBuffer()[:t.getActualLength()]), at
                if idx == 0 and notice is not None:
                    notice.signal(P.CHUNK_FRAMES)  # the first input chunk is back: a stamp and a signal, nothing more
            if ep == P.EP_DATA_OUT:
                free_out.release()
            with cv:
                remaining[0] -= 1
                inflight[0] -= 1
                if remaining[0] == 0:
                    finished.set()
                cv.notify_all()

        pinging = [self.ping_in_streams]

        def ping_if_due():
            if pinging[0] and time.monotonic() - self.last_ping >= P.KEEPALIVE_S:
                try:
                    self.ping()
                except TransferError:
                    pinging[0] = False          # never again during this acquisition

        def submit(t):
            with cv:
                inflight[0] += 1
            try:
                t.submit()
            except usb1.USBError as e:
                with cv:
                    inflight[0] -= 1
                raise self._usb_error(e, "queueing a transfer") from None

        stop = threading.Event()
        notice = StartNotice(started) if started is not None else None

        def pump():
            scheduling.user_interactive()       # (this thread's own, and it ends with the acquisition)
            while not stop.is_set():
                self._ctx.handleEventsTimeout(0.05)

        worker = threading.Thread(target=pump, name="qa403-usb-events", daemon=True)
        worker.start()
        transfers = []
        try:
            self.write_register(P.REG_STREAM, P.STREAM_START)
            def stopped(i):
                # its authorisation went: nothing more is handed over (the finally below takes back what's queued)
                if stop_asked is not None and stop_asked():
                    raise Silenced(f"stopped at chunk {i} of {len(chunks)}: the outputs were disarmed")
            held = gate if gate is not None else contextlib.nullcontext()
            for i, chunk in enumerate(chunks):
                stopped(i)
                deadline = time.monotonic() + 5
                while not free_out.acquire(timeout=0.05):
                    stopped(i)
                    if time.monotonic() > deadline:
                        raise TransferError(f"the analyzer stopped taking samples at chunk {i} of {len(chunks)}")
                    ping_if_due()
                t_out, t_in = h.getTransfer(), h.getTransfer()
                t_out.setBulk(P.EP_DATA_OUT, chunk, callback=done, user_data=i, timeout=TRANSFER_TIMEOUT_MS)
                t_in.setBulk(P.EP_DATA_IN, P.CHUNK_BYTES, callback=done, user_data=i, timeout=TRANSFER_TIMEOUT_MS)
                transfers += [t_out, t_in]
                with held:                      # the last look and the handing over: one step to a disarm
                    if stop_asked is not None and stop_asked():
                        free_out.release()
                        raise Silenced(f"stopped at chunk {i} of {len(chunks)}: the outputs were disarmed")
                    submit(t_out)
                    submit(t_in)
                    queued[i] = time.monotonic()        # (held up on the way here: the analyzer had it no later than this)
                ping_if_due()
            frames = len(out) // P.FRAME_BYTES
            deadline = time.monotonic() + 5 + frames / 48000
            while not finished.wait(timeout=0.05):
                stopped(len(chunks))           # draining: what is queued is taken back at once, not played out
                if time.monotonic() > deadline:
                    raise TransferError("the analyzer did not finish the acquisition")
                ping_if_due()
        finally:
            for t in transfers:
                if t.isSubmitted():
                    try:
                        t.cancel()
                    except usb1.USBError:
                        pass
            with cv:                        # every transfer that went out has to come back before streaming stops
                cv.wait_for(lambda: inflight[0] <= 0, 2.0)
            try:
                self.write_register(P.REG_STREAM, P.STREAM_STOP)
                with cv:                    # (any still out: the last they are waited for, the analyzer now told to stop)
                    cv.wait_for(lambda: inflight[0] <= 0, 0.5)
            finally:
                stop.set()
                worker.join()
                self.undrained = max(0, inflight[0])      # nothing takes them back from here on
                if notice is not None:
                    notice.close()
        if self.undrained and not (usb1.TRANSFER_NO_DEVICE in errors or self._gone()):
            self._drained()
        if errors:
            if usb1.TRANSFER_NO_DEVICE in errors or self._gone():
                raise Unplugged("The analyzer was unplugged during an acquisition.")
            raise TransferError(f"USB transfer errors during the acquisition (libusb status {sorted(set(errors))})")
        data = b"".join(r for r in received if r is not None)
        if len(data) != len(out):
            raise TransferError(f"received {len(data)} bytes for {len(out)} sent")
        if times is not None:
            times.extend(zip(queued, arrived))
        return data

    def open_stream(self, depth: int, ahead_s: float = STREAM_QUEUE_S) -> Stream:
        self._drained()
        return _UsbStream(self, depth, ahead_s)


class _UsbStream(Stream):
    """The continuous stream over libusb: each put() submits one output transfer and one input read, as the single
    acquisitions do, but without an end; an event thread completes them."""

    def __init__(self, transport: UsbTransport, depth: int, ahead_s: float = STREAM_QUEUE_S):
        self.t = transport
        self.more_s = max(0.0, ahead_s - STREAM_QUEUE_S)       # a transfer waits this much longer behind those before it
        self.timeout_ms = TRANSFER_TIMEOUT_MS + int(round(1000 * self.more_s))
        self.usb1 = transport._usb1
        self.h = transport._handle()
        self.depth = depth
        self.usual = max(OUT_IN_FLIGHT, math.ceil(depth * STREAM_QUEUE_S / ahead_s - 1e-9))     # what every stream has to get
        self.owed = None                      # an input read that couldn't be queued with its output, and is to follow
        self.stats = StreamStats()
        self.cv = threading.Condition()
        self.inputs: Dict[int, Tuple[bytes, float]] = {}       # each input chunk, and when it was complete
        self.pending_out = self.pending_in = 0                 # (an owed input read counts: its pair is not back)
        self.live = set()                     # submitted transfers, kept referenced until they complete
        self.next_put = self.next_get = 0
        self.closed = False
        self.stop_pump = threading.Event()
        self.pump = threading.Thread(target=self._pump, name="qa403-usb-stream", daemon=True)
        self.pump.start()
        try:
            with transport._io:                       # flagged before streaming starts: no register traffic from here
                transport.continuous = True
                transport.write_register(P.REG_STREAM, P.STREAM_START)
        except Exception:
            transport.continuous = False
            self.stop_pump.set()
            self.pump.join()
            raise

    def _pump(self) -> None:
        scheduling.user_interactive()
        while not self.stop_pump.is_set():
            self.t._ctx.handleEventsTimeout(0.05)

    def _done(self, tr) -> None:
        at = time.monotonic()                 # before any lock: when the transfer was complete, as near as can be told
        ep, idx, status = tr.getEndpoint(), tr.getUserData(), tr.getStatus()
        with self.cv:
            if status != self.usb1.TRANSFER_COMPLETED:
                if status != self.usb1.TRANSFER_CANCELLED or not self.closed:
                    self.stats.errors.append(status)
            elif ep == P.EP_DATA_IN:
                self.inputs[idx] = (bytes(tr.getBuffer()[:tr.getActualLength()]), at)
            if ep == P.EP_DATA_OUT:
                self.pending_out -= 1
            else:
                self.pending_in -= 1
            self.live.discard(tr)
            self.cv.notify_all()

    def _raise_errors(self) -> None:
        errs = self.stats.errors
        if errs:
            if self.usb1.TRANSFER_NO_DEVICE in errs or self.t._gone():
                raise Unplugged("The analyzer was unplugged during a live acquisition.")
            raise TransferError(f"USB transfer errors during a live acquisition (libusb status {sorted(set(errs))})")

    @property
    def _pairs(self) -> int:
        """The pairs in flight, one of which only one half is still out among them (self.cv held)."""
        return max(self.pending_out, self.pending_in)

    def _fewer(self, e: Exception, queued: int) -> bool:
        """A transfer was refused (e) with `queued` whole pairs in flight (self.cv held). While the queue is being filled past
        the usual depth, it is as deep as it gets, and the stream goes on with that; else False: it is an error."""
        if isinstance(e, Unplugged) or not (self.next_put < self.depth and self.usual <= queued):
            return False
        self.depth = queued
        return True

    def _submit_owed(self) -> None:
        tr, self.owed = self.owed, None
        with self.cv:
            self.live.add(tr)
        try:
            tr.submit()
        except self.usb1.USBError as e:
            with self.cv:
                self.live.discard(tr)
                self.pending_in -= 1
            raise self.t._usb_error(e, "queueing a live transfer") from None

    def put(self, chunk: bytes) -> bool:
        if len(chunk) != P.CHUNK_BYTES:
            raise ValueError(f"a stream chunk is {P.CHUNK_BYTES} bytes, not {len(chunk)}")
        with self.cv:
            self._raise_errors()
            room = self.cv.wait_for(lambda: self._pairs < self.depth, 5 + self.more_s)
        if not room:
            raise TransferError("the analyzer stopped taking samples")
        if self.owed is not None:
            self._submit_owed()
        with self.cv:
            if self.next_put >= self.depth and self.pending_out == 0:
                self.stats.underruns += 1     # everything queued had already played: the output may have gapped
            self.pending_out += 1
            self.pending_in += 1
            idx = self.next_put
            t_out, t_in = self.h.getTransfer(), self.h.getTransfer()
            t_out.setBulk(P.EP_DATA_OUT, chunk, callback=self._done, user_data=idx, timeout=self.timeout_ms)
            t_in.setBulk(P.EP_DATA_IN, P.CHUNK_BYTES, callback=self._done, user_data=idx, timeout=self.timeout_ms)
            self.live.update((t_out, t_in))
        try:
            t_out.submit()
        except self.usb1.USBError as e:       # neither is in flight: nothing will come back for them
            err = self.t._usb_error(e, "queueing a live transfer")         # (asks the bus: not under the lock)
            with self.cv:
                self.live.difference_update((t_out, t_in))
                self.pending_out -= 1
                self.pending_in -= 1
                fewer = self._fewer(err, self._pairs)
            if fewer:
                return False
            raise err from None
        try:
            t_in.submit()
        except self.usb1.USBError as e:       # (its output is on its way, and gives its place back as it completes)
            err = self.t._usb_error(e, "queueing a live transfer")
            with self.cv:
                self.live.discard(t_in)
                fewer = self._fewer(err, self._pairs - 1)
                if not fewer:
                    self.pending_in -= 1
            if not fewer:
                raise err from None
            self.owed = t_in
        self.next_put += 1
        self.stats.chunks += 1
        return True

    def get(self, timeout: Optional[float] = None) -> bytes:
        if self.owed is not None and self.owed.getUserData() == self.next_get:
            self._submit_owed()
        with self.cv:
            ok = self.cv.wait_for(lambda: self.next_get in self.inputs or bool(self.stats.errors),
                                  GET_S + self.more_s if timeout is None else timeout)
            self._raise_errors()
            if not ok:
                raise TransferError("no input from the analyzer during a live acquisition")
            data, self.arrived = self.inputs.pop(self.next_get)
            self.next_get += 1
        if len(data) != P.CHUNK_BYTES:
            raise ShortRead(f"a live input chunk came back with {len(data)} bytes", data)
        return data

    def close(self) -> None:
        """Let the queued output finish (it ends in silence when the caller ended it so), cancel the input reads still
        pending, and stop streaming. A transfer that still hasn't come back then is said in stop_failed."""
        with self.cv:
            if not self.closed:
                self.cv.wait_for(lambda: self.pending_out == 0 or bool(self.stats.errors), PLAY_OUT_S + self.more_s)
            if self.closed:                   # (closed already, or by another thread meanwhile)
                return
            self.closed = True
            pending = list(self.live)
        try:
            for tr in pending:
                try:
                    if tr.isSubmitted():
                        tr.cancel()
                except self.usb1.USBError:
                    pass
            with self.cv:
                self.cv.wait_for(lambda: not self.live, CANCEL_S)
                left = len(self.live)
            if left:
                self.stop_failed = f"{left} transfer{'s' if left > 1 else ''} did not come back"
            self.t.continuous = False
            try:
                self.t.write_register(P.REG_STREAM, P.STREAM_STOP)
            except Exception as e:            # noqa: BLE001  told, not raised: whoever closes a stream may be ending on an error
                self.stop_failed = str(e) or type(e).__name__
        finally:
            self.t.continuous = False
            self.stop_pump.set()
            self.pump.join()
