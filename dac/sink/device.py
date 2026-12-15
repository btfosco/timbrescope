"""The device sink [design 4.1, 4.2, 6.1]: codes played to one of the computer's audio output devices, with sole use of
it, through the audio layer (dac.sink.hal: Core Audio, or its fake in the suite). How it opens, plays and puts a device
back is the program's own; the conditions it is judged by are dac.sink.base.conditions, as for every sink.

Opening, in order: what setting cannot mend is refused before anything changes (the device gone; its transport outside
the allow-list; sole use held by another program; the device running for another program; the rate, the channels or
an integer physical format not offered; a callback format other than 32-bit float); (1) the settings as found (rate,
physical format, volume and mute of each control, sole use free) are written to a restore record and the guard is
started (dac.sink.restore); (2) sole use is taken; (3) the rate set and waited for; (4) the physical format; (5) the
volume of every control to unity and every mute off; (6) everything read back and judged by refuse_unless, a refusal
putting the device back as found. Closing (and the guard after a crash, through the same applier) stops the callback,
puts volume, mute, format and rate back and gives up sole use last, then reads everything back.

Samples reach the device as 32-bit floats: a code c of word length b is c / 2^(b-1), exact for every b up to 24
(to_float, from_float), carried by the device's callback (native code, dac.native.Ring) from a ring a pump thread
fills ahead of it. The callback counts frames delivered, frames it filled with silence and the overloads the device
reports; a play with any underrun or overload says so (StreamStatus) and is not exact.

The computer's default output is read (`describe`: "default"), never changed. Importing this module registers the
"coreaudio" and "fakehal" appliers for restore records; it never imports the real layer itself."""
from __future__ import annotations

import math
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from dac.errors import OpenRefused
from dac.sink import restore
from dac.sink.base import (Device, Feed, Feeder, OpenRequest, Readback, Sink, Stream, StreamStatus, conditions,
                           format_is_integer, format_width, refuse_unless, _rate_words)
from dac.sink.hal import DeviceGone, HalError, PhysFormat

APPLIER_REAL = "coreaudio"
APPLIER_FAKE = "fakehal"
FAKE_STATE_FILE = restore.STATE_FILES[APPLIER_FAKE]     # the one file a "fakehal" record may name

RESTORED = ("rate", "physical", "volumeDb", "muted", "soleUse")
# The ring the callback plays from holds this long of the stream (the program's choice: far longer than a device's
# buffer, short enough that a Stop is heard at once).
RING_S = 0.5
CHUNK_FRAMES = 2048
# How long a pump waits for room in the ring between tries, and how long the callback is given to take the frames
# written before the stream counts as ended.
PUMP_WAIT_S = 0.002
# The volume set and read back counts as unity within this (base.VOLUME_UNITY_TOL_DB's own figure).
VOLUME_TOL_DB = 1e-3
WATCH_S = 0.2

IN_USE_WORDS = ("The device is in use by another program (it is running for it): taking sole use would cut that "
                "program off. Stop the other program's sound, then run again.")
HELD_WORDS = "Sole use of the device is held by another program: other sounds could be mixed in."
NOT_OFFERED_WORDS = "The device does not offer {rate}: it offers {rates}."
NO_INTEGER_WORDS = ("The device offers no integer physical format (it offers {formats}): the system would convert "
                    "the codes.")
NOT_FLOAT_WORDS = ("The device's callback takes {virtual}, not 32-bit float: the program hands samples over as "
                   "32-bit float only.")
GONE_WORDS = "The device went away while the program held it."
LOST_WORDS = "Sole use of the device was lost."


# ---------------------------------------------------------------------------------------------------------------------
# Samples as 32-bit floats

def to_float(codes: np.ndarray, bits: int) -> np.ndarray:
    """Integer codes of word length `bits` as 32-bit floats, c / 2^(bits-1): exact for every width up to 24 (a float32
    carries 24 bits of mantissa, and the scale is a power of two)."""
    b = int(bits)
    if not 1 <= b <= 24:
        raise ValueError(f"codes of 1 to 24 bits are handed over exactly as floats, not {bits!r}")
    return np.asarray(codes).astype(np.float32) * np.float32(2.0 ** -(b - 1))


def from_float(x: np.ndarray, bits: int) -> np.ndarray:
    """32-bit floats back to integer codes of word length `bits` (to_float's inverse, exact for its output)."""
    b = int(bits)
    return np.rint(np.asarray(x, dtype=np.float64) * float(2 ** (b - 1))).astype(np.int64)


def _rates_words(rates) -> str:
    rs = [_rate_words(r) for r in rates]
    return ", ".join(rs[:-1]) + (" and " if len(rs) > 1 else "") + rs[-1] if rs else "no rate at all"


def choose_format(formats: Tuple[PhysFormat, ...], need: int) -> Optional[PhysFormat]:
    """The physical format to set [design 4.2, 6.1]: 24-bit integer when it carries the signal, else the widest integer
    format offered; None when none is offered."""
    ints = [f for f in formats if f.integer and format_is_integer(f.name) and format_width(f.name)]
    if not ints:
        return None
    if need <= 24:
        f24 = [f for f in ints if f.name == "int24"]
        if f24:
            return max(f24, key=lambda f: int(f.asbd.get("mBytesPerFrame", 0)))
    return max(ints, key=lambda f: f.width)


# ---------------------------------------------------------------------------------------------------------------------
# The applier: the one way a device's settings are put back, in this process or in the guard

def _layer_for(rec: restore.RestoreRecord) -> Any:
    from dac.sink.hal import layer
    if rec.applier_kind == APPLIER_REAL:
        return layer("coreaudio")
    return layer("fake", state_file=rec.applier_arg)


def put_back(hal: Any, uid: str, settings: Dict[str, Any], wait_s: float = 1.0) -> bool:
    """One attempt to put a device back as `settings` found it: refused while a process other than this one holds sole
    use (a process that just died may still show as the holder); volume and mute, the physical format, the rate, then
    sole use given up last when this process holds it; then everything read back and compared. True when it all
    reads back as found."""
    if not hal.alive(uid):
        return False
    held = hal.hog_pid(uid)
    if held not in (-1, hal.pid):
        return False
    if "rate" in settings and float(hal.rate(uid)) != float(settings["rate"]):
        hal.set_rate(uid, float(settings["rate"]))
        hal.wait(lambda: float(hal.rate(uid)), lambda v: v == float(settings["rate"]), wait_s)
    if settings.get("physical"):
        want = PhysFormat.from_json(settings["physical"])
        if not hal.physical(uid).same(want):
            hal.set_physical(uid, want, float(settings.get("rate") or hal.rate(uid)))
            hal.wait(lambda: hal.physical(uid), lambda f: f.same(want), wait_s)
    for key, db in (settings.get("volumeDb") or {}).items():
        now = hal.volume_db(uid).get(key)
        if db is not None and (now is None or abs(float(now) - float(db)) > VOLUME_TOL_DB):
            hal.set_volume_db(uid, key, float(db))
    for key, on in (settings.get("muted") or {}).items():
        if on is not None and hal.muted(uid).get(key) != bool(on):
            hal.set_mute(uid, key, bool(on))
    if int(settings.get("soleUse", -1)) == -1 and hal.hog_pid(uid) == hal.pid:
        hal.give_sole_use(uid)
    return reads_as(hal, uid, settings)


def reads_as(hal: Any, uid: str, settings: Dict[str, Any]) -> bool:
    """Whether the device reads back as `settings` (sole use: no longer held by this process)."""
    if not hal.alive(uid):
        return False
    if "rate" in settings and float(hal.rate(uid)) != float(settings["rate"]):
        return False
    if settings.get("physical") and not hal.physical(uid).same(PhysFormat.from_json(settings["physical"])):
        return False
    vol = hal.volume_db(uid)
    for key, db in (settings.get("volumeDb") or {}).items():
        if db is not None and (vol.get(key) is None or abs(float(vol[key]) - float(db)) > VOLUME_TOL_DB):
            return False
    mut = hal.muted(uid)
    for key, on in (settings.get("muted") or {}).items():
        if on is not None and mut.get(key) != bool(on):
            return False
    return int(settings.get("soleUse", -1)) != -1 or hal.hog_pid(uid) != hal.pid


def _device_applier(rec: restore.RestoreRecord) -> bool:
    hal = _layer_for(rec)
    try:
        return put_back(hal, rec.device_id, rec.settings)
    except DeviceGone:
        return False


restore.APPLIERS[APPLIER_REAL] = _device_applier
restore.APPLIERS[APPLIER_FAKE] = _device_applier


# ---------------------------------------------------------------------------------------------------------------------
# The sink

def device_of(h: Any) -> Device:
    """The sink's Device for a device the layer lists: its identifier, name, transport, channels, rates, physical
    formats by name, whether it has volume and mute controls."""
    about = []
    if getattr(h, "default", False):
        about.append("the computer's default output")
    return Device(id=h.uid, name=h.name or h.uid, transport=h.transport, channels=max(1, int(h.channels)),
                  rates=tuple(int(r) for r in h.rates), formats=h.format_names(), volume=bool(h.volume),
                  mute=bool(h.mute), dop=False, about="; ".join(about))


def describe(hal: Any) -> List[Dict[str, Any]]:
    """Each output device the layer lists, as the window lists it: Device.to_json, and whether it is the computer's
    default output (`default`), is running for another program (`inUse`), or is held by another (`heldElsewhere`).
    Reads only."""
    out = []
    for h in hal.list():
        j = device_of(h).to_json()
        held = int(h.hog_pid)
        j.update({"default": bool(h.default), "inUse": bool(h.running_elsewhere) and held != hal.pid,
                  "heldElsewhere": held not in (-1, hal.pid)})
        out.append(j)
    return out


class DeviceSink(Sink):
    """The computer's audio output devices through `hal` (the real layer or the fake). `state_dir` holds the restore
    records (and the fake's state file). `guard`: start a guard process per open stream. Records left by a session that
    died are applied when the sink is made, for the devices attached (`restored`)."""

    kind = "device"

    def __init__(self, hal: Any, state_dir: Path, *, guard: bool = True):
        self.hal = hal
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.guard = bool(guard)
        self.applier = (f"{APPLIER_REAL}:" if getattr(hal, "kind", "") == "coreaudio" else
                        f"{APPLIER_FAKE}:{getattr(hal, 'state_file', '')}")
        self._streams: Dict[str, "DeviceStream"] = {}
        self.restored: List[restore.RestoreRecord] = []
        self.refused: List[Tuple[Path, str]] = []
        try:
            attached = [d.uid for d in hal.list()]
        except Exception:                                # noqa: BLE001  a layer that can't list: nothing to apply
            attached = []
        now, _ = restore.pending(self.state_dir, attached)
        for p, rec in now:
            if rec.applier_kind not in (APPLIER_REAL, APPLIER_FAKE) or restore.held_here(p):
                continue
            try:
                if restore.apply_file(p):
                    self.restored.append(rec)
            except restore.OutsideFolder as e:
                self.refused.append((p, str(e)))

    def list_devices(self) -> List[Device]:
        return [device_of(h) for h in self.hal.list()]

    def describe(self) -> List[Dict[str, Any]]:
        return describe(self.hal)

    def _found(self, uid: str) -> Dict[str, Any]:
        return {"rate": float(self.hal.rate(uid)), "physical": self.hal.physical(uid).to_json(),
                "volumeDb": self.hal.volume_db(uid), "muted": self.hal.muted(uid), "soleUse": -1}

    def readback(self, device: Device) -> Readback:
        f = self.hal.physical(device.id)
        return Readback(rate=float(self.hal.rate(device.id)), physical=f.name, integer=bool(f.integer),
                        width=int(f.width), volume_db=self.hal.volume_db(device.id),
                        unity_db=self.hal.unity_db(device.id), muted=self.hal.muted(device.id),
                        sole_use=self.hal.hog_pid(device.id) == self.hal.pid, transport=device.transport)

    def _early(self, dev: Device, req: OpenRequest) -> List[Tuple[str, str]]:
        """What setting cannot mend, found before anything changes."""
        h = self.hal.device(dev.id)
        out = [(c, w) for c, w in conditions(dev, req, Readback(rate=req.device_rate, physical="int32", integer=True,
                                                                width=32, sole_use=True, transport=dev.transport))
               if c == "transport"]
        if int(h.hog_pid) not in (-1, self.hal.pid):
            out.insert(0, ("sole_use", HELD_WORDS))
        elif h.running_elsewhere:
            out.insert(0, ("in_use", IN_USE_WORDS))
        if int(req.channels) > int(dev.channels):
            out.append(("not_offered", f"The device has {dev.channels} channels, not the {req.channels} asked for."))
        if int(req.device_rate) not in dev.rates:
            out.append(("not_offered", NOT_OFFERED_WORDS.format(rate=_rate_words(req.device_rate),
                                                                rates=_rates_words(dev.rates))))
        if choose_format(h.formats, req.width_needed) is None:
            out.append(("format", NO_INTEGER_WORDS.format(formats=", ".join(h.format_names()) or "none")))
        v = self.hal.virtual(dev.id)
        if v.name != "float32":
            out.append(("format", NOT_FLOAT_WORDS.format(virtual=v.name)))
        return out

    def open(self, req: OpenRequest) -> "DeviceStream":
        dev = self.device(req.device_id)
        try:
            early = self._early(dev, req)
        except DeviceGone:
            raise OpenRefused("gone", f"No device with the identifier {dev.id!r} is attached.", device=dev.id) from None
        if early:
            code, words = early[0]
            more = len(early) - 1
            if more:
                words += f" ({more} more condition{'s' if more > 1 else ''} also failed.)"
            raise OpenRefused(code, words, failed=[{"code": c, "words": w} for c, w in early],
                              failedWords="; ".join(f"{c}: {w}" for c, w in early), device=dev.id)
        hal, uid = self.hal, dev.id
        # (1) the settings as found, written down before anything changes, and the guard started [design 4.1]
        found = self._found(uid)
        rec = restore.RestoreRecord(uid, dev.name, found, self.applier)
        try:
            path = restore.write_record(self.state_dir, rec)
        except FileExistsError:
            raise OpenRefused("busy", "Another session has this device open, or its settings from an earlier "
                                      "session are still waiting to be put back.", device=uid) from None
        guard = None
        try:
            if self.guard:
                guard = restore.Guard.start(path)
        except BaseException:
            restore.remove(path)
            raise
        try:
            self._set(dev, req)
            refuse_unless(dev, req, self.readback(dev))                 # (6) read back [design 6.1]
        except BaseException as e:
            ok = False
            try:
                ok = restore.apply(rec, within=restore.dac_folder_of(self.state_dir), records=self.state_dir)
            finally:
                if ok:
                    restore.remove(path)
                if guard is not None:
                    if not ok:
                        restore.hand_over(path)
                    guard.clean() if ok else guard.release()
            if isinstance(e, (HalError, DeviceGone)):
                code = "gone" if isinstance(e, DeviceGone) else "busy"
                raise OpenRefused(code, f"The device could not be set: {e}", device=uid) from None
            raise
        stream = DeviceStream(self, dev, req, rec, path, guard)
        self._streams[uid] = stream
        return stream

    def _set(self, dev: Device, req: OpenRequest) -> None:
        """(2) to (5): sole use, the rate, the physical format, unity and nothing muted; each waited for."""
        hal, uid = self.hal, dev.id
        hal.take_sole_use(uid)                                          # (2) read back by refuse_unless
        self._set_rate_format(dev, req)
        for key in hal.volume_db(uid):                                  # (5) unity, nothing muted
            unity = hal.unity_db(uid).get(key)
            hal.set_volume_db(uid, key, 0.0 if unity is None else float(unity))
        for key, on in hal.muted(uid).items():
            if on:
                hal.set_mute(uid, key, False)

    def _set_rate_format(self, dev: Device, req: OpenRequest) -> None:
        hal, uid = self.hal, dev.id
        want = float(req.device_rate)
        if float(hal.rate(uid)) != want:                                 # (3) the rate
            hal.set_rate(uid, want)
            hal.wait(lambda: float(hal.rate(uid)), lambda v: v == want)
        fmt = choose_format(hal.device(uid).formats, req.width_needed)  # (4) the physical format
        if fmt is not None and not hal.physical(uid).same(fmt):
            hal.set_physical(uid, fmt, want)
            hal.wait(lambda: hal.physical(uid), lambda f: f.same(fmt))


# ---------------------------------------------------------------------------------------------------------------------
# The stream

class DeviceStream(Stream):
    """An open stream to a device, held with sole use. Made by DeviceSink.open."""

    def __init__(self, sink: DeviceSink, device: Device, req: OpenRequest, rec: restore.RestoreRecord,
                 record_path: Path, guard: Optional[restore.Guard]):
        self.sink, self.device, self.req = sink, device, req
        self.hal = sink.hal
        self.record, self.record_path, self.guard = rec, Path(record_path), guard
        self.closed = False
        self.restored_ok: Optional[bool] = None
        self.opened = self._now()
        self._ring: Any = None
        self._feeder: Optional[Feeder] = None
        self._pump: Optional[threading.Thread] = None
        self._handle: Any = None
        self._stop = threading.Event()
        self._length: Optional[int] = None
        self._lock = threading.RLock()
        self._last: Dict[str, int] = {}
        self._gone = False
        self.error: Optional[BaseException] = None

    def _now(self) -> Dict[str, Any]:
        uid = self.device.id
        return {"rate": float(self.hal.rate(uid)), "physical": self.hal.physical(uid).name,
                "volumeDb": self.hal.volume_db(uid), "muted": self.hal.muted(uid),
                "soleUse": self.hal.hog_pid(uid) == self.hal.pid}

    def readback(self) -> Readback:
        if self.closed:
            raise OpenRefused("gone", "The stream is closed.", device=self.device.id)
        try:
            return self.sink.readback(self.device)
        except DeviceGone:
            raise OpenRefused("gone", GONE_WORDS, device=self.device.id) from None

    def set_rate(self, rate: int, bits: Optional[int] = None) -> Readback:
        """Set the device to another rate (and the physical format for `bits`) under the sole use held, with nothing
        playing, read back and judged: for a test file at another rate than the one before [design 4.3]. OpenRefused
        naming the condition that fails (nothing then plays on it until it is set again)."""
        self.stop()
        req = OpenRequest(self.device.id, int(rate), int(bits if bits is not None else self.req.bits),
                          channels=self.req.channels, carrier=self.req.carrier)
        if int(req.device_rate) not in self.device.rates:
            raise OpenRefused("not_offered", NOT_OFFERED_WORDS.format(rate=_rate_words(req.device_rate),
                                                                      rates=_rates_words(self.device.rates)),
                              device=self.device.id)
        try:
            self.sink._set_rate_format(self.device, req)
        except DeviceGone:
            raise OpenRefused("gone", GONE_WORDS, device=self.device.id) from None
        rb = self.readback()
        self.req = req
        refuse_unless(self.device, req, rb)
        self.opened = self._now()
        return rb

    # -- playing
    def play(self, feed: Feed, loop: bool = False) -> None:
        """Start playing the feed through the device's callback (looped when asked); returns once the ring is full
        and the callback started. A play replaces the one before."""
        if self.closed:
            raise ValueError("the stream is closed")
        carrier = str(getattr(feed, "carrier", "pcm"))
        if carrier != self.req.carrier:
            raise ValueError(f"a {carrier} feed on a stream opened for {self.req.carrier}")
        bits = int(feed.bits)
        if bits > self.req.width_needed or bits > 24:
            raise ValueError(f"a {bits}-bit feed on a stream opened for {self.req.width_needed} bits")
        self.stop()
        from dac import native
        chans = int(feed.channels)
        rate = float(self.req.device_rate)
        cap = max(CHUNK_FRAMES * 2, int(math.ceil(RING_S * rate)))
        with self._lock:
            self._stop = threading.Event()
            self._ring = native.ring(cap, chans)
            self._feeder = Feeder(feed, capacity=max(cap, CHUNK_FRAMES * 4), chunk=CHUNK_FRAMES, loop=loop).start()
            self._length = None if (loop or feed.length is None) else int(feed.length)
            self._last = {}
            self.error = None
            ready = threading.Event()
            self._pump = threading.Thread(target=self._run_pump, args=(self._ring, self._feeder, bits, chans,
                                                                       self._stop, ready),
                                          name="dac-device-pump", daemon=True)
            self._pump.start()
        ready.wait(5.0)
        if self.error is not None:
            err = self.error
            self.stop()
            raise err
        try:
            self._handle = self.hal.start(self.device.id, self._ring)
        except (HalError, DeviceGone) as e:
            self.stop()
            raise OpenRefused("gone" if isinstance(e, DeviceGone) else "busy",
                              f"The device could not be started: {e}", device=self.device.id) from None
        threading.Thread(target=self._watch, args=(self._stop,), name="dac-device-watch", daemon=True).start()

    def _run_pump(self, ring: Any, feeder: Feeder, bits: int, chans: int, stop: threading.Event,
                  ready: threading.Event) -> None:
        buf = np.zeros((CHUNK_FRAMES, chans), dtype=np.int32)
        try:
            while not stop.is_set():
                if feeder.ended:
                    ring.end()
                    break
                k = feeder.read_into(buf, block=True, timeout=0.5)
                if k == 0:
                    if feeder.ended or feeder.error is not None:
                        if feeder.error is not None:
                            raise feeder.error
                        ring.end()
                        break
                    continue
                x = to_float(buf[:k], bits)
                done = 0
                while done < k and not stop.is_set():
                    n = ring.write(x[done:])
                    done += n
                    if done < k:
                        ready.set()                       # the ring is full: the callback may start
                        time.sleep(PUMP_WAIT_S)
            ready.set()
        except BaseException as e:                         # noqa: BLE001  kept for play() and status()
            self.error = e
            ready.set()

    def _watch(self, stop: threading.Event) -> None:
        """Be told when the device goes away while playing: the callback is stopped at once (nothing more can reach
        it), the change said by status()."""
        while not stop.wait(WATCH_S):
            if not self.hal.alive(self.device.id):
                self._gone = True
                with self._lock:
                    h, self._handle = self._handle, None
                if h is not None:
                    try:
                        self.hal.stop(h)
                    except Exception:                      # noqa: BLE001  a device gone may refuse even the stop
                        pass
                return

    def counts(self) -> Dict[str, int]:
        """The callback's counts of the play now (or the last one): frames delivered, silent frames, underruns,
        overloads."""
        with self._lock:
            if self._ring is not None and self._ring.ptr is not None:
                self._last = self._ring.counts()
            return dict(self._last)

    def status(self) -> StreamStatus:
        c = self.counts()
        played = int(c.get("delivered", 0))
        ended = bool(c.get("ended")) and int(c.get("read", 0)) >= int(c.get("written", 0))
        playing = (self._handle is not None and not self.closed and not ended
                   and (self._length is None or played < self._length))
        return StreamStatus(frames_played=played, underruns=int(c.get("underruns", 0)),
                            overloads=int(c.get("overloads", 0)), changes=self._changes(), playing=playing)

    def _changes(self) -> List[str]:
        if self.closed:
            return []
        if self._gone or not self.hal.alive(self.device.id):
            return [GONE_WORDS]
        try:
            now = self._now()
        except DeviceGone:
            return [GONE_WORDS]
        words = []
        if not now["soleUse"] and self.opened.get("soleUse"):
            words.append(LOST_WORDS)
        if now["rate"] != self.opened["rate"]:
            words.append(f"The device's rate changed from {_rate_words(self.opened['rate'])} to "
                         f"{_rate_words(now['rate'])}.")
        if now["physical"] != self.opened["physical"]:
            words.append(f"The device's physical format changed from {self.opened['physical']} to "
                         f"{now['physical']}.")
        if now["volumeDb"] != self.opened["volumeDb"]:
            words.append("The device's volume changed.")
        if now["muted"] != self.opened["muted"]:
            words.append("The device's mute changed.")
        return words

    def stop(self) -> None:
        with self._lock:
            h, self._handle = self._handle, None
            ring, feeder, pump = self._ring, self._feeder, self._pump
            self._stop.set()
        if h is not None:
            try:
                self.hal.stop(h)
            except Exception:                              # noqa: BLE001  a device gone: nothing more calls the ring
                pass
        if feeder is not None:
            feeder.stop()
        if pump is not None and pump is not threading.current_thread():
            pump.join(2.0)
        with self._lock:
            if ring is not None and ring is self._ring:
                if ring.ptr is not None:
                    self._last = ring.counts()
                ring.close()                               # the callback was let go of first: nothing can call it
                self._ring = None
            self._feeder, self._pump = None, None

    def close(self) -> None:
        """Stop, put the device back as found (sole use given up last) [design 4.1], remove the record and tell the
        guard "clean". When it will not go back the record is kept and the guard left to try."""
        if self.closed:
            return
        self.stop()
        ok = False
        try:
            ok = restore.apply(self.record, within=restore.dac_folder_of(self.sink.state_dir),
                               records=self.sink.state_dir)
            if ok:
                restore.remove(self.record_path)
            if self.guard is not None:
                if not ok:
                    restore.hand_over(self.record_path)
                self.guard.clean() if ok else self.guard.release()
        finally:
            self.closed = True
            self.restored_ok = ok
            if self.sink._streams.get(self.device.id) is self:
                del self.sink._streams[self.device.id]
