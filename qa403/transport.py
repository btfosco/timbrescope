"""Getting bytes to and from the analyzer: the libusb transport, and the interface the simulated analyzer also
implements (qa403.fake). Nothing here knows about ranges, volts or safety; that is qa403.analyzer."""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import protocol as P
from .errors import AnalyzerBusy, AnalyzerNotFound, TransferError, Unplugged

REGISTER_TIMEOUT_MS = 1000
TRANSFER_TIMEOUT_MS = 1000
OUT_IN_FLIGHT = 5                    # as PyQa40x: up to five output transfers queued, one input read per output
STREAM_QUEUE_S = 0.2                 # a continuous stream keeps at least this much output queued (5 chunks at 48 kHz)


def stream_depth(sample_rate: int) -> int:
    """Output chunks a continuous stream keeps in flight: OUT_IN_FLIGHT at 48 kHz, as for single acquisitions, and
    enough for STREAM_QUEUE_S at the higher rates, where a chunk lasts 21 or 11 ms."""
    return max(OUT_IN_FLIGHT, math.ceil(STREAM_QUEUE_S * sample_rate / P.CHUNK_FRAMES))


@dataclass
class StreamStats:
    chunks: int = 0                  # output chunks queued
    underruns: int = 0               # times the queue had run dry when the next chunk arrived: the output may have gapped
    errors: List[int] = field(default_factory=list)


class Stream:
    """A continuous acquisition: put() queues one output chunk (and the input read that goes with it), get() returns
    the input chunks in order, close() lets the queued output play out and stops streaming. The analyzer streams for as
    long as output keeps coming; put() blocks while `depth` chunks are already queued."""

    stats: StreamStats

    def put(self, chunk: bytes) -> None:
        raise NotImplementedError

    def get(self, timeout: float = 2.0) -> bytes:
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

    def stream(self, out: bytes) -> bytes:
        """Play `out` (whole CHUNK_BYTES chunks) and return the same number of bytes from the inputs."""
        raise NotImplementedError

    def open_stream(self, depth: int) -> Stream:
        """Start a continuous acquisition (see Stream)."""
        raise NotImplementedError


class UsbTransport(Transport):
    """The real analyzer over libusb (Homebrew libusb plus the `libusb1` package)."""

    def __init__(self, pid: int = P.PID_QA403):
        self.pid = pid
        self._ctx = None
        self._h = None

    # -- open and close ---------------------------------------------------------------------------------------------
    def open(self) -> DeviceInfo:
        import usb1  # imported here so the rest of the package (and its tests) work without libusb

        self._usb1 = usb1
        self._ctx = usb1.USBContext()
        self._ctx.open()
        try:
            h = self._ctx.openByVendorIDAndProductID(P.VID, self.pid)
        except usb1.USBErrorAccess:
            self._abandon()
            raise AnalyzerBusy("The QA403 is there but can't be opened: another program has it.") from None
        if h is None:
            self._abandon()
            raise AnalyzerNotFound("No QA403 on USB. Check the cable; if Parallels is running, untick the QA403 under "
                                   "Devices > USB & Bluetooth so the Mac can use it.")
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
        return DeviceInfo(self._string(h.getManufacturer), self._string(h.getProduct),
                          self._string(h.getSerialNumber), before)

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

    def write_register(self, reg: int, value: int) -> None:
        try:
            self._handle().bulkWrite(P.EP_REG_OUT, P.pack_write(reg, value), REGISTER_TIMEOUT_MS)
        except self._usb1.USBErrorNoDevice:
            raise Unplugged("The analyzer was unplugged.") from None
        except self._usb1.USBError as e:
            raise TransferError(f"register {reg} write failed: {e}") from None

    def read_register(self, reg: int) -> int:
        try:
            h = self._handle()
            h.bulkWrite(P.EP_REG_OUT, P.pack_read(reg), REGISTER_TIMEOUT_MS)
            return P.unpack_read(h.bulkRead(P.EP_REG_IN, 4, REGISTER_TIMEOUT_MS))
        except self._usb1.USBErrorNoDevice:
            raise Unplugged("The analyzer was unplugged.") from None
        except self._usb1.USBError as e:
            raise TransferError(f"register {reg} read failed: {e}") from None

    # -- streaming --------------------------------------------------------------------------------------------------
    def stream(self, out: bytes) -> bytes:
        usb1 = self._usb1
        h = self._handle()
        if not out or len(out) % P.CHUNK_BYTES:
            raise ValueError(f"stream length {len(out)} is not a whole number of {P.CHUNK_BYTES}-byte chunks")
        chunks = [out[i:i + P.CHUNK_BYTES] for i in range(0, len(out), P.CHUNK_BYTES)]
        received: List[Optional[bytes]] = [None] * len(chunks)
        errors: list = []
        free_out = threading.Semaphore(OUT_IN_FLIGHT)
        lock = threading.Lock()
        remaining = [2 * len(chunks)]
        finished = threading.Event()

        def done(t):
            ep, idx, status = t.getEndpoint(), t.getUserData(), t.getStatus()
            if status != usb1.TRANSFER_COMPLETED:
                errors.append(status)
            elif ep == P.EP_DATA_IN:
                received[idx] = bytes(t.getBuffer()[:t.getActualLength()])
            if ep == P.EP_DATA_OUT:
                free_out.release()
            with lock:
                remaining[0] -= 1
                if remaining[0] == 0:
                    finished.set()

        stop = threading.Event()

        def pump():
            while not stop.is_set():
                self._ctx.handleEventsTimeout(0.05)

        worker = threading.Thread(target=pump, name="qa403-usb-events", daemon=True)
        worker.start()
        transfers = []
        try:
            self.write_register(P.REG_STREAM, P.STREAM_START)
            for i, chunk in enumerate(chunks):
                if not free_out.acquire(timeout=5):
                    raise TransferError(f"the analyzer stopped taking samples at chunk {i} of {len(chunks)}")
                t_out, t_in = h.getTransfer(), h.getTransfer()
                t_out.setBulk(P.EP_DATA_OUT, chunk, callback=done, user_data=i, timeout=TRANSFER_TIMEOUT_MS)
                t_in.setBulk(P.EP_DATA_IN, P.CHUNK_BYTES, callback=done, user_data=i, timeout=TRANSFER_TIMEOUT_MS)
                transfers += [t_out, t_in]
                t_out.submit()
                t_in.submit()
            frames = len(out) // P.FRAME_BYTES
            if not finished.wait(timeout=5 + frames / 48000):
                raise TransferError("the analyzer did not finish the acquisition")
        finally:
            for t in transfers:
                if t.isSubmitted():
                    try:
                        t.cancel()
                    except usb1.USBError:
                        pass
            finished.wait(timeout=2)
            try:
                self.write_register(P.REG_STREAM, P.STREAM_STOP)
            finally:
                stop.set()
                worker.join()
        if errors:
            if usb1.TRANSFER_NO_DEVICE in errors:
                raise Unplugged("The analyzer was unplugged during an acquisition.")
            raise TransferError(f"USB transfer errors during the acquisition (libusb status {sorted(set(errors))})")
        data = b"".join(r for r in received if r is not None)
        if len(data) != len(out):
            raise TransferError(f"received {len(data)} bytes for {len(out)} sent")
        return data

    def open_stream(self, depth: int) -> Stream:
        return _UsbStream(self, depth)


class _UsbStream(Stream):
    """The continuous stream over libusb: each put() submits one output transfer and one input read, as the single
    acquisitions do, but without an end; an event thread completes them."""

    def __init__(self, transport: UsbTransport, depth: int):
        self.t = transport
        self.usb1 = transport._usb1
        self.h = transport._handle()
        self.depth = depth
        self.stats = StreamStats()
        self.free = threading.Semaphore(depth)
        self.cv = threading.Condition()
        self.inputs: Dict[int, bytes] = {}
        self.pending_out = 0
        self.live = set()                     # submitted transfers, kept referenced until they complete
        self.next_put = self.next_get = 0
        self.closed = False
        self.stop_pump = threading.Event()
        self.pump = threading.Thread(target=self._pump, name="qa403-usb-stream", daemon=True)
        self.pump.start()
        try:
            transport.write_register(P.REG_STREAM, P.STREAM_START)
        except Exception:
            self.stop_pump.set()
            self.pump.join()
            raise

    def _pump(self) -> None:
        while not self.stop_pump.is_set():
            self.t._ctx.handleEventsTimeout(0.05)

    def _done(self, tr) -> None:
        ep, idx, status = tr.getEndpoint(), tr.getUserData(), tr.getStatus()
        with self.cv:
            if status != self.usb1.TRANSFER_COMPLETED:
                if status != self.usb1.TRANSFER_CANCELLED or not self.closed:
                    self.stats.errors.append(status)
            elif ep == P.EP_DATA_IN:
                self.inputs[idx] = bytes(tr.getBuffer()[:tr.getActualLength()])
            if ep == P.EP_DATA_OUT:
                self.pending_out -= 1
            self.live.discard(tr)
            self.cv.notify_all()
        if ep == P.EP_DATA_OUT:
            self.free.release()

    def _raise_errors(self) -> None:
        errs = self.stats.errors
        if errs:
            if self.usb1.TRANSFER_NO_DEVICE in errs:
                raise Unplugged("The analyzer was unplugged during a live acquisition.")
            raise TransferError(f"USB transfer errors during a live acquisition (libusb status {sorted(set(errs))})")

    def put(self, chunk: bytes) -> None:
        if len(chunk) != P.CHUNK_BYTES:
            raise ValueError(f"a stream chunk is {P.CHUNK_BYTES} bytes, not {len(chunk)}")
        with self.cv:
            self._raise_errors()
        if not self.free.acquire(timeout=5):
            raise TransferError("the analyzer stopped taking samples")
        with self.cv:
            if self.next_put >= self.depth and self.pending_out == 0:
                self.stats.underruns += 1     # everything queued had already played: the output may have gapped
            self.pending_out += 1
            idx = self.next_put
            self.next_put += 1
            self.stats.chunks += 1
            t_out, t_in = self.h.getTransfer(), self.h.getTransfer()
            t_out.setBulk(P.EP_DATA_OUT, chunk, callback=self._done, user_data=idx, timeout=TRANSFER_TIMEOUT_MS)
            t_in.setBulk(P.EP_DATA_IN, P.CHUNK_BYTES, callback=self._done, user_data=idx, timeout=TRANSFER_TIMEOUT_MS)
            self.live.update((t_out, t_in))
        try:
            t_out.submit()
            t_in.submit()
        except self.usb1.USBErrorNoDevice:
            raise Unplugged("The analyzer was unplugged during a live acquisition.") from None
        except self.usb1.USBError as e:
            raise TransferError(f"couldn't queue a live transfer: {e}") from None

    def get(self, timeout: float = 2.0) -> bytes:
        with self.cv:
            ok = self.cv.wait_for(lambda: self.next_get in self.inputs or bool(self.stats.errors), timeout)
            self._raise_errors()
            if not ok:
                raise TransferError("no input from the analyzer during a live acquisition")
            data = self.inputs.pop(self.next_get)
            self.next_get += 1
        if len(data) != P.CHUNK_BYTES:
            raise TransferError(f"a live input chunk came back with {len(data)} bytes")
        return data

    def close(self) -> None:
        """Let the queued output finish (it ends in silence when the caller ended it so), cancel the input reads still
        pending, and stop streaming."""
        if self.closed:
            return
        try:
            with self.cv:
                self.cv.wait_for(lambda: self.pending_out == 0 or bool(self.stats.errors), 2.0)
                self.closed = True
                pending = list(self.live)
            for tr in pending:
                try:
                    if tr.isSubmitted():
                        tr.cancel()
                except self.usb1.USBError:
                    pass
            with self.cv:
                self.cv.wait_for(lambda: not self.live, 2.0)
            try:
                self.t.write_register(P.REG_STREAM, P.STREAM_STOP)
            except Exception:
                pass
        finally:
            self.stop_pump.set()
            self.pump.join()
