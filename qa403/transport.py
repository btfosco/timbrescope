"""Getting bytes to and from the analyzer: the libusb transport, and the interface the simulated analyzer also
implements (qa403.fake). Nothing here knows about ranges, volts or safety; that is qa403.analyzer."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import List, Optional

from . import protocol as P
from .errors import AnalyzerBusy, AnalyzerNotFound, TransferError, Unplugged

REGISTER_TIMEOUT_MS = 1000
TRANSFER_TIMEOUT_MS = 1000
OUT_IN_FLIGHT = 5                    # as PyQa40x: up to five output transfers queued, one input read per output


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
