"""The real audio layer: macOS's Core Audio, through ctypes (the interface of dac.sink.hal). It lists the output
devices and reads their properties; it sets a device's rate and physical format, its volume and mute, and takes and
gives up sole use (Core Audio's "hog mode"); it starts and stops the device's callback, which is native code in the
program's own helper (dac.native: `dacnative_ioproc`), never Python.

This module is imported only when the layer is asked for by name (dac.sink.hal.layer("coreaudio")): nothing in the
program's start-up, the simulated runs or the suite loads it.

The property selectors are Core Audio's own four-letter codes (AudioHardware.h, AudioHardwareBase.h of the macOS SDK);
the safety rules around them are the program's own:

- sole use is a toggle in Core Audio (setting kAudioDevicePropertyHogMode takes it when nobody holds it and gives it
  up when this process holds it); `take_sole_use` sets it only when it reads -1 and `give_sole_use` only when it reads
  this process's pid, so neither can ever undo another program's hold;
- the computer's default output is read, never set: there is no method that sets it."""
from __future__ import annotations

import ctypes
import os
import struct
import time
from ctypes import POINTER, Structure, byref, c_double, c_float, c_int32, c_uint32, c_void_p, sizeof
from typing import Any, Dict, List, Optional, Tuple

from dac.sink.hal import DeviceGone, HalDevice, HalError, PhysFormat, rates_in

CORE_AUDIO = "/System/Library/Frameworks/CoreAudio.framework/CoreAudio"
CORE_FOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"


def fourcc(s: str) -> int:
    return struct.unpack(">I", s.encode("ascii"))[0]


def letters(code: int) -> str:
    """A status or selector as its four letters where it is printable, else its number."""
    try:
        b = struct.pack(">i", int(code))
    except struct.error:
        return str(code)
    return b.decode("ascii") if all(32 <= c < 127 for c in b) else str(code)


SYSTEM = 1                              # kAudioObjectSystemObject
GLOBAL, OUTPUT = fourcc("glob"), fourcc("outp")
MAIN = 0                                # kAudioObjectPropertyElementMain
SEL = {k: fourcc(v) for k, v in {
    "devices": "dev#", "default_output": "dOut", "system_output": "sOut", "data_source": "ssrc", "uid": "uid ", "name": "lnam", "transport": "tran",
    "rate": "nsrt", "rates": "nsr#", "streams": "stm#", "layout": "slay", "running_somewhere": "gone",
    "alive": "livn", "hog": "oink", "buffer": "fsiz", "overload": "over", "physical": "pft ",
    "physicals": "pfta", "virtual": "sfmt", "volume_db": "vold", "volume_range": "vdb#", "mute": "mute"}.items()}
LPCM = fourcc("lpcm")
FLAG_FLOAT, FLAG_BIG, FLAG_SIGNED, FLAG_PACKED, FLAG_HIGH, FLAG_NONINTERLEAVED = 1, 2, 4, 8, 16, 32
TRANSPORTS = {"bltn": "built-in", "usb ": "usb", "fwre": "firewire", "blue": "bluetooth", "blea": "bluetooth-le",
              "hdmi": "hdmi", "dprt": "displayport", "airp": "airplay", "grup": "aggregate", "virt": "virtual",
              "thun": "thunderbolt", "pci ": "pci", "eavb": "network", "cntt": "virtual"}
# An output's data source (kAudioDevicePropertyDataSource's four letters, the program's grouping of them)
SOURCES = {"ispk": "speakers", "espk": "speakers", "hdpn": "headphones"}
UTF8 = 0x08000100                       # kCFStringEncodingUTF8
# How long a set rate or format is waited for, steady, before it counts as not taken (the program's choice: a USB DAC
# may take a second or two to relock and re-describe its streams after a rate change; five seconds leaves room)
SETTLE_S = 5.0
POLL_S = 0.01


class Addr(Structure):
    _fields_ = [("selector", c_uint32), ("scope", c_uint32), ("element", c_uint32)]


class ASBD(Structure):
    _fields_ = [("mSampleRate", c_double), ("mFormatID", c_uint32), ("mFormatFlags", c_uint32),
                ("mBytesPerPacket", c_uint32), ("mFramesPerPacket", c_uint32), ("mBytesPerFrame", c_uint32),
                ("mChannelsPerFrame", c_uint32), ("mBitsPerChannel", c_uint32), ("mReserved", c_uint32)]


class ValueRange(Structure):
    _fields_ = [("mMinimum", c_double), ("mMaximum", c_double)]


class RangedASBD(Structure):
    _fields_ = [("mFormat", ASBD), ("mSampleRateRange", ValueRange)]


class AudioBuffer(Structure):
    _fields_ = [("mNumberChannels", c_uint32), ("mDataByteSize", c_uint32), ("mData", c_void_p)]


_ASBD_FIELDS = ("mFormatID", "mFormatFlags", "mBytesPerPacket", "mFramesPerPacket", "mBytesPerFrame",
                "mChannelsPerFrame", "mBitsPerChannel")


def phys_of(a: ASBD) -> PhysFormat:
    """A PhysFormat from the system's description."""
    flags, bits = int(a.mFormatFlags), int(a.mBitsPerChannel)
    if int(a.mFormatID) != LPCM:
        name, integer = "other", False
    elif flags & FLAG_FLOAT:
        name, integer = f"float{bits}", False
    elif flags & FLAG_SIGNED:
        name, integer = f"int{bits}", True
    else:
        name, integer = f"uint{bits}", False
    asbd = {k: int(getattr(a, k)) for k in _ASBD_FIELDS}
    asbd["rate"] = float(a.mSampleRate)
    return PhysFormat(name=name, integer=integer, width=bits, rate=float(a.mSampleRate), asbd=asbd)


def asbd_of(f: PhysFormat, rate: Optional[float] = None) -> ASBD:
    a = ASBD()
    for k in _ASBD_FIELDS:
        setattr(a, k, int(f.asbd.get(k, 0)))
    a.mSampleRate = float(f.rate if rate is None else rate)
    return a


class CoreAudioHal:
    """Core Audio, through ctypes. Made only on macOS; HalError when the framework can't be loaded."""

    kind = "coreaudio"

    def __init__(self, **_: Any):
        try:
            self._ca = ctypes.CDLL(CORE_AUDIO)
            self._cf = ctypes.CDLL(CORE_FOUNDATION)
        except OSError as e:
            raise HalError(f"Core Audio could not be loaded: {e}") from None
        ca, cf = self._ca, self._cf
        P = POINTER
        ca.AudioObjectGetPropertyDataSize.argtypes = [c_uint32, P(Addr), c_uint32, c_void_p, P(c_uint32)]
        ca.AudioObjectGetPropertyData.argtypes = [c_uint32, P(Addr), c_uint32, c_void_p, P(c_uint32), c_void_p]
        ca.AudioObjectSetPropertyData.argtypes = [c_uint32, P(Addr), c_uint32, c_void_p, c_uint32, c_void_p]
        ca.AudioObjectHasProperty.argtypes = [c_uint32, P(Addr)]
        ca.AudioObjectHasProperty.restype = ctypes.c_ubyte
        ca.AudioObjectIsPropertySettable.argtypes = [c_uint32, P(Addr), P(ctypes.c_ubyte)]
        ca.AudioObjectAddPropertyListener.argtypes = [c_uint32, P(Addr), c_void_p, c_void_p]
        ca.AudioObjectRemovePropertyListener.argtypes = [c_uint32, P(Addr), c_void_p, c_void_p]
        ca.AudioDeviceCreateIOProcID.argtypes = [c_uint32, c_void_p, c_void_p, P(c_void_p)]
        ca.AudioDeviceDestroyIOProcID.argtypes = [c_uint32, c_void_p]
        ca.AudioDeviceStart.argtypes = [c_uint32, c_void_p]
        ca.AudioDeviceStop.argtypes = [c_uint32, c_void_p]
        for fn in ("AudioObjectGetPropertyDataSize", "AudioObjectGetPropertyData", "AudioObjectSetPropertyData",
                   "AudioObjectIsPropertySettable", "AudioObjectAddPropertyListener",
                   "AudioObjectRemovePropertyListener", "AudioDeviceCreateIOProcID", "AudioDeviceDestroyIOProcID",
                   "AudioDeviceStart", "AudioDeviceStop"):
            getattr(ca, fn).restype = c_int32
        cf.CFStringGetCString.argtypes = [c_void_p, ctypes.c_char_p, ctypes.c_long, c_uint32]
        cf.CFStringGetCString.restype = ctypes.c_ubyte
        cf.CFStringGetLength.argtypes = [c_void_p]
        cf.CFStringGetLength.restype = ctypes.c_long
        cf.CFRelease.argtypes = [c_void_p]
        cf.CFRelease.restype = None
        self.pid = os.getpid()

    # -- properties, raw
    def _has(self, obj: int, sel: int, scope: int = GLOBAL, elem: int = MAIN) -> bool:
        a = Addr(sel, scope, elem)
        return bool(self._ca.AudioObjectHasProperty(obj, byref(a)))

    def _settable(self, obj: int, sel: int, scope: int = GLOBAL, elem: int = MAIN) -> bool:
        a, out = Addr(sel, scope, elem), ctypes.c_ubyte(0)
        if not self._has(obj, sel, scope, elem):
            return False
        return self._ca.AudioObjectIsPropertySettable(obj, byref(a), byref(out)) == 0 and bool(out.value)

    def _size(self, obj: int, sel: int, scope: int = GLOBAL, elem: int = MAIN) -> int:
        a, n = Addr(sel, scope, elem), c_uint32(0)
        st = self._ca.AudioObjectGetPropertyDataSize(obj, byref(a), 0, None, byref(n))
        if st != 0:
            raise HalError(f"the size of property '{letters(sel)}' could not be read ({letters(st)})", st)
        return int(n.value)

    def _get(self, obj: int, sel: int, ctype: Any, scope: int = GLOBAL, elem: int = MAIN) -> Any:
        a, v = Addr(sel, scope, elem), ctype()
        n = c_uint32(sizeof(v))
        st = self._ca.AudioObjectGetPropertyData(obj, byref(a), 0, None, byref(n), byref(v))
        if st != 0:
            raise HalError(f"property '{letters(sel)}' could not be read ({letters(st)})", st)
        return v

    def _get_array(self, obj: int, sel: int, ctype: Any, scope: int = GLOBAL, elem: int = MAIN) -> List[Any]:
        size = self._size(obj, sel, scope, elem)
        count = size // sizeof(ctype)
        if count == 0:
            return []
        arr = (ctype * count)()
        a, n = Addr(sel, scope, elem), c_uint32(size)
        st = self._ca.AudioObjectGetPropertyData(obj, byref(a), 0, None, byref(n), byref(arr))
        if st != 0:
            raise HalError(f"property '{letters(sel)}' could not be read ({letters(st)})", st)
        return list(arr)[: int(n.value) // sizeof(ctype)]

    def _set(self, obj: int, sel: int, value: Any, scope: int = GLOBAL, elem: int = MAIN) -> None:
        a = Addr(sel, scope, elem)
        st = self._ca.AudioObjectSetPropertyData(obj, byref(a), 0, None, sizeof(value), byref(value))
        if st != 0:
            raise HalError(f"property '{letters(sel)}' could not be set ({letters(st)})", st)

    def _string(self, obj: int, sel: int) -> str:
        ref = self._get(obj, sel, c_void_p)
        if not ref.value:
            return ""
        try:
            n = max(1, int(self._cf.CFStringGetLength(ref))) * 4 + 1      # UTF-8 takes at most 4 bytes a character
            buf = ctypes.create_string_buffer(n)
            ok = self._cf.CFStringGetCString(ref, buf, n, UTF8)
            return buf.value.decode("utf-8", "replace") if ok else ""
        finally:
            self._cf.CFRelease(ref)

    # -- devices
    def _ids(self) -> List[int]:
        return [int(x) for x in self._get_array(SYSTEM, SEL["devices"], c_uint32)]

    def _out_streams(self, dev: int) -> List[int]:
        return [int(x) for x in self._get_array(dev, SEL["streams"], c_uint32, OUTPUT)]

    def _layout(self, dev: int) -> List[int]:
        """The channels of each output buffer the device's callback is handed (its stream configuration)."""
        try:
            size = self._size(dev, SEL["layout"], OUTPUT)
        except HalError:
            return []
        if size < 8:
            return []
        buf = ctypes.create_string_buffer(size)
        a, n = Addr(SEL["layout"], OUTPUT, MAIN), c_uint32(size)
        if self._ca.AudioObjectGetPropertyData(dev, byref(a), 0, None, byref(n), buf) != 0:
            return []
        got = min(int(n.value), size)
        nbuf = struct.unpack_from("I", buf.raw, 0)[0]
        out, off = [], 8                        # the buffers start at offset 8 (natural alignment on 64-bit)
        for _ in range(nbuf):
            if off + sizeof(AudioBuffer) > got:   # (never read past what the system wrote)
                break
            out.append(int(struct.unpack_from("I", buf.raw, off)[0]))
            off += sizeof(AudioBuffer)
        return out

    def _out_channels(self, dev: int) -> int:
        return int(sum(self._layout(dev)))

    def layout(self, uid: str) -> List[int]:
        return self._layout(self._find(uid))

    def _uid_of(self, dev: int) -> str:
        return self._string(dev, SEL["uid"])

    def _find(self, uid: str) -> int:
        for dev in self._ids():
            try:
                if self._uid_of(dev) == uid:
                    return dev
            except HalError:
                continue
        raise DeviceGone(f"no audio device with the identifier {uid!r} is attached")

    def _u32(self, dev: int, sel: int, scope: int = GLOBAL, elem: int = MAIN) -> int:
        return int(self._get(dev, sel, c_uint32, scope, elem).value)

    def _controls(self, dev: int, sel: int, channels: int) -> Tuple[str, ...]:
        out = []
        for elem in range(0, channels + 1):
            if self._settable(dev, sel, OUTPUT, elem):
                out.append("master" if elem == 0 else str(elem))
        return tuple(out)

    def _describe(self, dev: int, default_id: int) -> Optional[HalDevice]:
        chans = self._out_channels(dev)
        if chans <= 0:
            return None
        uid = self._uid_of(dev)
        tcode = self._u32(dev, SEL["transport"]) if self._has(dev, SEL["transport"]) else 0
        transport = TRANSPORTS.get(letters(tcode), "unknown") if tcode else "unknown"
        ranges = [(r.mMinimum, r.mMaximum) for r in self._get_array(dev, SEL["rates"], ValueRange)]
        fmts: List[PhysFormat] = []
        streams = self._out_streams(dev)
        if streams:
            # each format once, with every rate range it is offered at
            grouped: Dict[tuple, List[Tuple[float, float]]] = {}
            first: Dict[tuple, PhysFormat] = {}
            for r in self._get_array(streams[0], SEL["physicals"], RangedASBD):
                f = phys_of(r.mFormat)
                key = tuple(sorted((k, v) for k, v in f.asbd.items() if k != "rate"))
                first.setdefault(key, f)
                grouped.setdefault(key, []).append((float(r.mSampleRateRange.mMinimum),
                                                    float(r.mSampleRateRange.mMaximum)))
            for key, f in first.items():
                fmts.append(PhysFormat(f.name, f.integer, f.width, 0.0,
                                       {k: v for k, v in f.asbd.items() if k != "rate"},
                                       tuple(dict.fromkeys(grouped[key]))))
        hog = int(self._get(dev, SEL["hog"], c_int32).value) if self._has(dev, SEL["hog"]) else -1
        return HalDevice(uid=uid, name=self._string(dev, SEL["name"]), transport=transport, channels=chans,
                         rates=rates_in(ranges), formats=tuple(fmts),
                         running_elsewhere=bool(self._u32(dev, SEL["running_somewhere"])), hog_pid=hog,
                         default=dev == default_id, alive=bool(self._u32(dev, SEL["alive"])),
                         volume=self._controls(dev, SEL["volume_db"], chans),
                         mute=self._controls(dev, SEL["mute"], chans), object_id=dev,
                         source=self._source(dev), source_code=self._source_code(dev))

    def _source_code(self, dev: int) -> str:
        try:
            return letters(self._u32(dev, SEL["data_source"], OUTPUT)) if self._has(dev, SEL["data_source"], OUTPUT) else ""
        except HalError:
            return ""

    def _source(self, dev: int) -> str:
        """The output's data source in the program's word ("speakers", "headphones"), or its own four letters as
        they are for any other code (treated as the allowed-with-check kind); "" where the device has none."""
        if not self._has(dev, SEL["data_source"], OUTPUT):
            return ""
        try:
            code = self._u32(dev, SEL["data_source"], OUTPUT)
        except HalError:
            return "unreadable"
        return SOURCES.get(letters(code), f"'{letters(code)}'")

    def data_source(self, uid: str) -> str:
        return self._source(self._find(uid))

    def list(self) -> List[HalDevice]:
        """Every output device attached, as the system lists it."""
        default_id = self._u32(SYSTEM, SEL["default_output"])
        out = []
        for dev in self._ids():
            try:
                d = self._describe(dev, default_id)
            except HalError as e:                      # (said, never dropped from the list in silence)
                raise HalError(f"device {dev} could not be read ({e})", e.status) from None
            if d is not None:
                out.append(d)
        return out

    def device(self, uid: str) -> HalDevice:
        dev = self._find(uid)
        d = self._describe(dev, self._u32(SYSTEM, SEL["default_output"]))
        if d is None:
            raise DeviceGone(f"the audio device {uid!r} has no output channels")
        return d

    def default_output_uid(self) -> str:
        """The computer's default output, by its identifier (read only: nothing here sets it)."""
        return self._uid_of(self._u32(SYSTEM, SEL["default_output"]))

    def default_outputs(self) -> Dict[str, str]:
        """The computer's default output and the output its alert sounds go to, by identifier (read only)."""
        out = {}
        for k, sel in (("default", "default_output"), ("system", "system_output")):
            try:
                out[k] = self._uid_of(self._u32(SYSTEM, SEL[sel]))
            except HalError:
                out[k] = ""
        return out

    # -- reads of one device
    def alive(self, uid: str) -> bool:
        try:
            return bool(self._u32(self._find(uid), SEL["alive"]))
        except DeviceGone:
            return False

    def running_elsewhere(self, uid: str) -> bool:
        return bool(self._u32(self._find(uid), SEL["running_somewhere"]))

    def rate(self, uid: str) -> float:
        return float(self._get(self._find(uid), SEL["rate"], c_double).value)

    def physical(self, uid: str) -> PhysFormat:
        streams = self._out_streams(self._find(uid))
        if not streams:
            raise HalError("the device has no output stream")
        return phys_of(self._get(streams[0], SEL["physical"], ASBD))

    def virtual(self, uid: str) -> PhysFormat:
        """The format the device's callback is handed samples in (the first output stream's virtual format)."""
        streams = self._out_streams(self._find(uid))
        if not streams:
            raise HalError("the device has no output stream")
        return phys_of(self._get(streams[0], SEL["virtual"], ASBD))

    def virtuals(self, uid: str) -> List[PhysFormat]:
        """Every output stream's virtual format (the callback is handed all of them)."""
        return [phys_of(self._get(st, SEL["virtual"], ASBD)) for st in self._out_streams(self._find(uid))]

    def hog_pid(self, uid: str) -> int:
        return int(self._get(self._find(uid), SEL["hog"], c_int32).value)

    def volume_db(self, uid: str) -> Dict[str, Optional[float]]:
        dev = self._find(uid)
        out: Dict[str, Optional[float]] = {}
        for elem in range(0, self._out_channels(dev) + 1):
            if self._has(dev, SEL["volume_db"], OUTPUT, elem):
                try:
                    out["master" if elem == 0 else str(elem)] = float(
                        self._get(dev, SEL["volume_db"], c_float, OUTPUT, elem).value)
                except HalError:
                    out["master" if elem == 0 else str(elem)] = None
        return out

    def unity_db(self, uid: str) -> Dict[str, Optional[float]]:
        """The setting each volume control calls unity: 0 dB in Core Audio's decibel scale."""
        return {k: 0.0 for k in self.volume_db(uid)}

    def volume_range(self, uid: str, key: str) -> Optional[Tuple[float, float]]:
        """A volume control's range in dB (kAudioDevicePropertyVolumeRangeDecibels), or None when it says none."""
        elem = 0 if key == "master" else int(key)
        try:
            r = self._get(self._find(uid), SEL["volume_range"], ValueRange, OUTPUT, elem)
        except HalError:
            return None
        return float(r.mMinimum), float(r.mMaximum)

    def muted(self, uid: str) -> Dict[str, Optional[bool]]:
        dev = self._find(uid)
        out: Dict[str, Optional[bool]] = {}
        for elem in range(0, self._out_channels(dev) + 1):
            if self._has(dev, SEL["mute"], OUTPUT, elem):
                try:
                    out["master" if elem == 0 else str(elem)] = bool(self._u32(dev, SEL["mute"], OUTPUT, elem))
                except HalError:
                    out["master" if elem == 0 else str(elem)] = None
        return out

    def buffer_frames(self, uid: str) -> int:
        return self._u32(self._find(uid), SEL["buffer"])

    # -- changes
    def set_rate(self, uid: str, hz: float) -> None:
        self._set(self._find(uid), SEL["rate"], c_double(float(hz)))

    def set_physical(self, uid: str, fmt: PhysFormat, rate: Optional[float] = None) -> None:
        dev = self._find(uid)
        streams = self._out_streams(dev)
        if not streams:
            raise HalError("the device has no output stream")
        hz = float(rate) if rate is not None else self.rate(uid)
        self._set(streams[0], SEL["physical"], asbd_of(fmt, hz))

    def set_volume_db(self, uid: str, key: str, db: float) -> None:
        elem = 0 if key == "master" else int(key)
        self._set(self._find(uid), SEL["volume_db"], c_float(float(db)), OUTPUT, elem)

    def set_mute(self, uid: str, key: str, on: bool) -> None:
        elem = 0 if key == "master" else int(key)
        self._set(self._find(uid), SEL["mute"], c_uint32(1 if on else 0), OUTPUT, elem)

    def take_sole_use(self, uid: str) -> int:
        """Take sole use when nobody holds it; the holder read back (this process's pid when taken). Never touches a
        hold of another process."""
        dev = self._find(uid)
        now = int(self._get(dev, SEL["hog"], c_int32).value)
        if now != -1:
            return now
        v = c_int32(self.pid)
        self._set(dev, SEL["hog"], v)
        return int(self._get(dev, SEL["hog"], c_int32).value)

    def give_sole_use(self, uid: str) -> int:
        """Give up sole use when this process holds it; the holder read back (-1 when given up). Never touches a hold
        of another process."""
        dev = self._find(uid)
        now = int(self._get(dev, SEL["hog"], c_int32).value)
        if now != self.pid:
            return now
        v = c_int32(-1)
        self._set(dev, SEL["hog"], v)
        return int(self._get(dev, SEL["hog"], c_int32).value)

    # -- the callback
    def start(self, uid: str, ring: Any) -> Any:
        """Start the device's callback on a native ring (dac.native.Ring): the native callback copies its frames out
        and counts; the device's overloads are counted by a native listener. A handle for stop()."""
        dev = self._find(uid)
        proc_id = c_void_p()
        st = self._ca.AudioDeviceCreateIOProcID(dev, ring.ioproc, ring.ptr, byref(proc_id))
        if st != 0:
            raise HalError(f"the device's callback could not be made ({letters(st)})", st)
        over = Addr(SEL["overload"], GLOBAL, MAIN)
        listening = self._ca.AudioObjectAddPropertyListener(dev, byref(over), ring.listener, ring.ptr) == 0
        ring.set_listening(listening)
        st = self._ca.AudioDeviceStart(dev, proc_id)
        if st != 0:
            failed = []
            if listening:
                r = self._ca.AudioObjectRemovePropertyListener(dev, byref(over), ring.listener, ring.ptr)
                if r != 0:
                    failed.append(f"the overload listener could not be removed ({letters(r)})")
            r = self._ca.AudioDeviceDestroyIOProcID(dev, proc_id)
            if r != 0:
                failed.append(f"the device's callback could not be let go of ({letters(r)})")
            err = HalError(f"the device could not be started ({letters(st)})", st)
            err.failed = failed                        # (the stream keeps the ring's storage when any failed)
            raise err
        return {"dev": dev, "proc": proc_id, "listening": listening, "ring": ring}

    def stop(self, handle: Any) -> List[str]:
        """Stop the callback, let go of it and remove the overload listener; every step tried. What failed, in words
        ([] when all of it was done: only then may the ring's storage be freed). Safe to call twice."""
        if not handle or handle.get("stopped"):
            return list(handle.get("failed") or []) if handle else []
        dev, proc_id, ring = handle["dev"], handle["proc"], handle["ring"]
        failed = []
        st = self._ca.AudioDeviceStop(dev, proc_id)
        if st != 0:
            failed.append(f"the device's callback did not stop ({letters(st)})")
        st = self._ca.AudioDeviceDestroyIOProcID(dev, proc_id)
        if st != 0:
            failed.append(f"the device's callback could not be let go of ({letters(st)})")
        if handle.get("listening"):
            over = Addr(SEL["overload"], GLOBAL, MAIN)
            st = self._ca.AudioObjectRemovePropertyListener(dev, byref(over), ring.listener, ring.ptr)
            if st != 0:
                failed.append(f"the overload listener could not be removed ({letters(st)})")
        handle["stopped"] = True
        handle["failed"] = failed
        return failed

    def wait(self, read, want, timeout: float = SETTLE_S) -> Any:
        """Read until `want(value)` holds or `timeout` passes; the last value read."""
        end = time.monotonic() + float(timeout)
        v = read()
        while not want(v) and time.monotonic() < end:
            time.sleep(POLL_S)
            v = read()
        return v
