"""The device sink [design 4.1, 4.2, 6.1]: codes played to one of the computer's audio output devices, with sole use of
it, through the audio layer (dac.sink.hal: Core Audio, or its fake in the suite). How it opens, plays and puts a device
back is the program's own; the conditions it is judged by are dac.sink.base.conditions, as for every sink.

The rule throughout: every write to a device is preceded by proof that the device is this process's (sole use reads
back as this process) and followed by a read-back that is acted on.

Opening, in order: what setting cannot mend is refused before anything changes (the device gone or already held by
this process; its transport outside the allow-list; sole use held by another program; the device running for another
program; this computer's own loudspeakers; the channels, the rate, or an integer, mixable physical format offered at
that rate, not offered); the settings as found are read whole (a value that can't be read is a refusal) and (1)
written to a restore record, the guard started (dac.sink.restore); "running for another program" is read again and
(2) sole use taken and read back as this process, or nothing more is written; (3, 4) what will be set is written to the
record first, then the rate and the physical format are set and read together, with every callback format, until they
hold steady as asked; (5) the volume of each control that can be set to unity, master first, and every mute off; (6)
everything read back and judged by refuse_unless. Any refusal from (1) on puts the device back first.

Putting back (closing, a refusal, the guard after a crash, the next start: one applier, `put_back`) tries every step
whatever the others did, and touches a setting only while it still reads as the program set it (one that reads
otherwise was changed by someone since, and is left as it is); never while another program holds the device or plays
through it; sole use is given up last, always tried. What could not be put back is kept in the record and said, with
what to do by hand.

Samples reach the device as 32-bit floats: a code c of word length b is c / 2^(b-1), exact for every b up to 24
(to_float, from_float), carried by the device's callback (native code, dac.native.Ring) from a ring a pump thread
fills ahead of it. The callback counts frames delivered, frames it filled with silence, overloads and layouts it was
not started for; a play with any underrun, overload or fault is not clean, and status() says so.

The computer's default output and alert-sound output are read before and after (`moved`), never set. Importing this
module registers the "coreaudio" and "fakehal" appliers for restore records; it never imports the real layer itself."""
from __future__ import annotations

import math
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from dac.errors import NotStopped, OpenRefused
from dac.sink import restore
from dac.sink.base import (Device, Feed, Feeder, OpenRequest, Readback, Sink, Stream, StreamStatus, conditions,
                           for_a_device, format_is_integer, format_width, refuse_unless, _rate_words)
from dac.sink.hal import DeviceGone, HalError, PhysFormat

APPLIER_REAL = "coreaudio"
APPLIER_FAKE = "fakehal"
FAKE_STATE_FILE = restore.STATE_FILES[APPLIER_FAKE]     # the one file a "fakehal" record may name

# The ring the callback plays from holds this long of the stream (the program's choice: far longer than a device's
# buffer, short enough that a Stop is heard at once).
RING_S = 0.5
CHUNK_FRAMES = 2048
PUMP_WAIT_S = 0.002
READY_S = 5.0                           # the pump must fill the ring within this before the device is started
# A volume read back counts as the value it was set to within this. A control holds the values it reads back exactly
# (the found value was read from it, and the value set is taken as it reads back after setting), so this only absorbs
# a float32 decibel's rounding through the system (the program's choice: 0.01 dB, coarser than any rounding, finer
# than any step a control has).
VOLUME_TOL_DB = 0.01
WATCH_S = 0.2
# Rate, physical format and callback format must read as asked, all together, for this long before they count as
# set; and do so within SETTLE_S (5 s: a USB DAC may take a second or two to relock and re-describe its streams).
STEADY_S = 0.25
SETTLE_S = 5.0
POLL_S = 0.01

IN_USE_WORDS = ("The device is in use by another program (it is playing through it): taking sole use would cut "
                "that program off. Stop the other program's sound, then run again. (This computer's own alert "
                "sounds can hold a device for a moment: run again.)")
HELD_WORDS = "Sole use of the device is held by another program: other sounds could be mixed in."
HELD_HERE_WORDS = "The device is already held by this program for another stream: release it first."
SPEAKERS_WORDS = ("This computer reports {device} as its own loudspeakers, which are not a DAC to measure: the "
                  "program plays tones at full scale. Choose the output the DAC is on.")
NO_DSD_WORDS = "This program plays PCM on {device}, not DSD."
NOT_OFFERED_WORDS = "The device does not offer {rate}: it offers {rates}."
NO_INTEGER_WORDS = ("The device offers no integer physical format at {rate} (it offers {formats}): the system would "
                    "convert the codes.")
NOT_FLOAT_WORDS = ("The device's callback format is {why}: the program hands samples over only as 32-bit float, "
                   "this computer's byte order, packed.")
UNREAD_WORDS = "The device's {what} could not be read, so it could not be put back as found: nothing was changed."
NOT_TAKEN_WORDS = "Sole use of the device could not be taken (it reads back as held by process {pid}): nothing was set."
NOT_STEADY_WORDS = ("The device did not settle at {want} within {secs:g} s (it read {got}): it was put back as found.")
GONE_WORDS = "The device went away while the program held it."
SOURCE_CONFIRMED_WORDS = ("{device}'s output reads as {now}, not {was} as when the hookup was confirmed: nothing "
                          "plays to it. Put it back as it was (headphones plugged in again), or confirm the hookup "
                          "again.")
STREAMS_WORDS = ("{device} has {n} output streams: the program sets and reads the format of a device with one output "
                 "stream only, so it is refused.")
LOST_WORDS = "Sole use of the device was lost."
SOURCE_WORDS = "The device's output moved from {was} to {now}."
FAULT_WORDS = "the device's callback was handed another buffer layout than it was started for ({n} time{s})"
LEAK_WORDS = ("The device's callback could not be confirmed stopped ({why}): its buffer is kept, not freed, until "
              "the program quits.")


def _err(e: BaseException) -> str:
    return str(getattr(e, "words", None) or e)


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


def choose_format(formats, need: int, rate: Optional[float] = None) -> Optional[PhysFormat]:
    """The physical format to set [design 4.2, 6.1]: among the integer, mixable formats offered at `rate`, 24-bit when
    it carries the signal, else the widest; None when none is offered. A non-mixable format is never chosen: it can turn
    the callback's own format to integer."""
    ints = [f for f in formats if f.integer and format_is_integer(f.name) and format_width(f.name) and f.mixable
            and (rate is None or f.offered_at(rate))]
    if not ints:
        return None
    if need <= 24:
        f24 = [f for f in ints if f.name == "int24"]
        if f24:
            return max(f24, key=lambda f: int(f.asbd.get("mBytesPerFrame", 0)))
    return max(ints, key=lambda f: f.width)


def _vol_keys(keys) -> List[str]:
    """Volume and mute controls in the order they are set and put back: the master first, then the channels."""
    ks = [str(k) for k in keys]
    return [k for k in ks if k == "master"] + sorted((k for k in ks if k != "master"),
                                                    key=lambda k: (not k.isdigit(), int(k) if k.isdigit() else 0, k))


def settle(hal: Any, uid: str, rate: float, fmt: Optional[PhysFormat], timeout: Optional[float] = None
           ) -> Tuple[bool, str]:
    """Read the nominal rate, the physical format and every callback format together until they read as asked
    (`rate`; `fmt` where given; every callback format 32-bit float at that rate) and have held so for STEADY_S, or
    `timeout` passes. A transient error while the device reconfigures is waited through. (held, what was last read)."""
    end = time.monotonic() + float(SETTLE_S if timeout is None else timeout)
    steady_since: Optional[float] = None
    got = "nothing"
    while True:
        try:
            r = float(hal.rate(uid))
            ph = hal.physical(uid)
            bad = [v.callback_ok(rate) for v in hal.virtuals(uid)]
            bad = [b for b in bad if b]
            got = f"{_rate_words(r)}, {ph.name}" + (f", callback {bad[0]}" if bad else "")
            ok = r == float(rate) and (fmt is None or ph.same(fmt)) and not bad
        except DeviceGone:
            raise
        except HalError as e:
            ok, got = False, f"an error ({e})"
        now = time.monotonic()
        if ok:
            steady_since = steady_since if steady_since is not None else now
            if now - steady_since >= STEADY_S:
                return True, got
        else:
            steady_since = None
        if now >= end:
            return False, got
        time.sleep(POLL_S)


# ---------------------------------------------------------------------------------------------------------------------
# The applier: the one way a device's settings are put back, in this process or in the guard

def _layer_for(rec: restore.RestoreRecord) -> Any:
    from dac.sink.hal import layer
    if rec.applier_kind == APPLIER_REAL:
        return layer("coreaudio")
    return layer("fake", state_file=rec.applier_arg)


# What the last attempt to put each device back left, by device: (what could not be put back, what was left alone
# because someone changed it since), for the stream's close to say
LAST: Dict[str, Tuple[List[str], List[str]]] = {}


def _near(a: Any, b: Any) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) <= VOLUME_TOL_DB


def put_back(hal: Any, uid: str, settings: Dict[str, Any], wait_s: Optional[float] = None, live: bool = True
             ) -> Tuple[bool, List[str], List[str]]:
    """One attempt to put a device back as the record found it: (all done, what could not be put back with what to do
    by hand, what was left alone because it no longer reads as the program set it). Refused while the device is gone,
    held by another process (one that just died may still show), or running for another program while nobody holds
    it. Each step is tried whatever the others did: the master's volume, the channels', the mutes, the rate, the
    physical format at that rate; sole use given up last, always tried whenever this process holds it, whatever else
    failed; then rate, format and controls read together once more, and anything not as found (and not left alone)
    is listed. `live`: put back by the program that set it (its own close, or its guard): a value it saw after its
    write counts as its own too, and a write never seen to land is written back; at a later start only the value it
    wrote last counts as its own."""
    found = settings.get("found") or {}
    intent = settings.get("set") or {}
    seen = (settings.get("seen") or {}) if live else {}
    left: List[str] = []
    alone: List[str] = []
    skipped: set = set()

    def give() -> None:
        try:
            if hal.hog_pid(uid) == hal.pid:
                hal.give_sole_use(uid)
            if hal.hog_pid(uid) == hal.pid:
                raise ValueError("it still reads as held by this program")
        except (HalError, DeviceGone, ValueError) as e:
            left.append(f"Sole use could not be given up ({_err(e)}): quit Timbrescope: the system lets go of it "
                        "when the program ends")

    try:
        if not hal.alive(uid):
            return False, ["the device is not attached: it is put back when it is next seen"], []
        held = hal.hog_pid(uid)
        if not any(intent.values()) and held != hal.pid:
            return True, [], []                     # nothing was set and nothing is held: nothing to put back
        if held not in (-1, hal.pid):
            return False, [f"another program (process {held}) holds the device: it is put back once it lets go"], []
        if held == -1 and hal.running_elsewhere(uid):
            return False, ["another program is playing through the device: it is put back once it stops"], []
    except (HalError, DeviceGone) as e:
        left.append(f"the device could not be read ({_err(e)})")
        give()                                      # (on its own, whatever else could not be read)
        return False, left, alone

    def step(what: str, fn: Callable[[], None], by_hand: str) -> None:
        try:
            fn()
        except (HalError, DeviceGone, ValueError, TypeError) as e:
            left.append(f"{what} could not be put back ({_err(e)}): {by_hand}")

    def labels(kind: str, key: str, want: Any) -> Tuple[str, str]:
        label = ("the volume" if kind == "volumeDb" else "the mute") + (" (master)" if key == "master"
                                                                       else f" of channel {key}")
        hand = (f"in Audio MIDI Setup, Output, set it to {want:g} dB" if kind == "volumeDb" and want is not None
                else f"in Audio MIDI Setup, Output, turn mute {'on' if want else 'off'}")
        return label, hand

    for kind, read, write in (("volumeDb", hal.volume_db, hal.set_volume_db), ("muted", hal.muted, hal.set_mute)):
        want_all, int_all, seen_all = found.get(kind) or {}, intent.get(kind) or {}, seen.get(kind) or {}
        same = (lambda a, b: _near(a, b)) if kind == "volumeDb" else (lambda a, b: a is not None and bool(a) == bool(b))
        for key in _vol_keys(int_all):
            want, target = want_all.get(key), int_all.get(key)
            label, hand = labels(kind, key, want)

            def one(key=key, want=want, target=target, label=label, read=read, write=write, kind=kind, same=same,
                    seen_all=seen_all):
                now = read(uid).get(key)                       # (read again: the master may have moved the channels)
                if now is None:
                    raise ValueError("it can't be read")
                if same(now, want):
                    return
                confirmed = key in seen_all
                ours = same(now, target) or (confirmed and same(now, seen_all[key]))
                if ours or (live and not confirmed):            # (a write never confirmed may still land: undone)
                    write(uid, key, float(want) if kind == "volumeDb" else bool(want))
                    return
                alone.append(f"{label} was changed since the program set it, and is left as it is")
                skipped.add((kind, key))
            step(label[0].upper() + label[1:], one, hand)

    want_r = float(found["rate"]) if found.get("rate") else None
    wrote_rate = []                                 # a rate written back here: a format it moved is this program's
    if intent.get("rate") and want_r:
        target_r = float(intent["rate"])
        seen_r = [float(x) for x in seen.get("rate") or []]

        def rate():
            now = float(hal.rate(uid))
            if now == want_r:
                if live and target_r != want_r and target_r not in seen_r:
                    hal.set_rate(uid, want_r)                   # never seen to land: written again, the last holds
                    wrote_rate.append(want_r)
                    ok, got = settle(hal, uid, want_r, None, wait_s)
                    if not ok:
                        raise ValueError(f"it reads {got}")
                return
            if now != target_r and now not in seen_r:
                alone.append("the rate was changed since the program set it, and is left as it is")
                skipped.add(("rate", ""))
                return
            hal.set_rate(uid, want_r)
            wrote_rate.append(want_r)
            ok, got = settle(hal, uid, want_r, None, wait_s)
            if not ok:
                raise ValueError(f"it reads {got}")
        step("The rate", rate, f"in Audio MIDI Setup, Format, choose {_rate_words(want_r)}")

    if intent.get("physical") and found.get("physical"):
        want_f, target_f = PhysFormat.from_json(found["physical"]), PhysFormat.from_json(intent["physical"])
        others = [PhysFormat.from_json(x) for x in seen.get("physical") or []]

        def fmt():
            now = hal.physical(uid)
            at = want_r if (want_r and ("rate", "") not in skipped) else float(hal.rate(uid))
            if now.same(want_f):
                if live and not target_f.same(want_f) and not any(o.same(target_f) for o in others):
                    hal.set_physical(uid, want_f, at)          # (never seen to land: written again)
                    ok, got = settle(hal, uid, at, want_f, wait_s)
                    if not ok:
                        raise ValueError(f"it reads {got}")
                return
            if not now.same(target_f) and not any(now.same(o) for o in others) and not wrote_rate:
                alone.append("the physical format was changed since the program set it, and is left as it is")
                skipped.add(("physical", ""))
                return
            hal.set_physical(uid, want_f, at)
            ok, got = settle(hal, uid, at, want_f, wait_s)
            if not ok:
                raise ValueError(f"it reads {got}")
        step("The physical format", fmt, f"in Audio MIDI Setup, Format, choose {want_f.name}")

    give()

    # everything read together once more: the final state is what counts (a rate change can undo a format, a master
    # its channels, a write can land late)
    try:
        if want_r and intent.get("rate") and ("rate", "") not in skipped and float(hal.rate(uid)) != want_r:
            left.append(f"The rate reads {_rate_words(hal.rate(uid))}, not {_rate_words(want_r)} as found: in Audio "
                        f"MIDI Setup, Format, choose {_rate_words(want_r)}")
        if intent.get("physical") and found.get("physical") and ("physical", "") not in skipped:
            want_f = PhysFormat.from_json(found["physical"])
            now_f = hal.physical(uid)
            if not now_f.same(want_f):
                left.append(f"The physical format reads {now_f.name}, not {want_f.name} as found: in Audio MIDI Setup, "
                            f"Format, choose {want_f.name}")
        for kind, read in (("volumeDb", hal.volume_db), ("muted", hal.muted)):
            got = read(uid)
            for key in _vol_keys(intent.get(kind) or {}):
                if (kind, key) in skipped:
                    continue
                want = (found.get(kind) or {}).get(key)
                now = got.get(key)
                ok = _near(now, want) if kind == "volumeDb" else (now is not None and bool(now) == bool(want))
                label, hand = labels(kind, key, want)
                if not ok and not any(w.lower().startswith(label) for w in left):
                    left.append(f"{label[0].upper() + label[1:]} reads {now}, not {want} as found: {hand}")
    except (HalError, DeviceGone) as e:
        left.append(f"the device could not be read back ({_err(e)})")
    return (not left), left, alone


def _device_applier(rec: restore.RestoreRecord) -> bool:
    hal = _layer_for(rec)
    # put back by the program that set it (its own process, or its guard), or at a later start
    live = int(rec.pid) == os.getpid() or restore.CONTEXT == "guard"
    ok, left, alone = put_back(hal, rec.device_id, rec.settings, live=live)
    LAST[rec.device_id] = (left, alone)
    return ok


# What the device sink has to say to the window, as alerts (kind, words), for the controller to take (drain_notices):
# what could not be put back (a failed open, a close, a recovery at the start) and the computer's sound output moved
NOTICES: List[Tuple[str, str]] = []
_NOTICES_LOCK = threading.Lock()


def notice(kind: str, words: str) -> None:
    with _NOTICES_LOCK:
        NOTICES.append((kind, words))


def drain_notices() -> List[Tuple[str, str]]:
    with _NOTICES_LOCK:
        out = list(NOTICES)
        NOTICES.clear()
    return out


def moved_words(hal: Any, before: Optional[Dict[str, str]], held: str) -> List[str]:
    """The computer's default output and alert-sound output, against what they were before the device was taken:
    each that moved, in words (by name), with what to do. Never set back by the program."""
    try:
        now = hal.default_outputs()
        names = {d.uid: d.name for d in hal.list()}
    except Exception:                                     # noqa: BLE001  can't be read: nothing said
        return []
    out = []
    for k, what in (("default", "default output"), ("system", "alert-sound output")):
        a, b = (before or {}).get(k), now.get(k)
        if a and b != a:
            out.append(f"This computer's {what} moved from {names.get(a, 'another device')} to "
                       f"{names.get(b, 'another device') if b else 'none'} while the program held {held}: choose it "
                       "again in System Settings, Sound, if you want it back.")
    return out


def not_put_back_words(name: str, left: List[str]) -> str:
    return f"{name}: " + "; ".join(left)


restore.APPLIERS[APPLIER_REAL] = _device_applier
restore.APPLIERS[APPLIER_FAKE] = _device_applier

# The devices this process holds a stream on (one holder per device): snapshot through release is serialised per
# device, so the state a stream set is never written down as found by a second one
_HOLDING: Dict[Tuple[str, str], Optional["DeviceStream"]] = {}
_HOLDING_LOCK = threading.Lock()


# ---------------------------------------------------------------------------------------------------------------------
# The sink

def device_of(h: Any) -> Device:
    """The sink's Device for a device the layer lists: its identifier, name, transport, channels, rates, physical
    formats by name, whether it has volume and mute controls that can be set."""
    about = []
    if getattr(h, "default", False):
        about.append("the computer's default output")
    return Device(id=h.uid, name=h.name or h.uid, transport=h.transport, channels=max(1, int(h.channels)),
                  rates=tuple(int(r) for r in h.rates), formats=h.format_names(), volume=bool(h.volume),
                  mute=bool(h.mute), dop=False, about="; ".join(about))


def speakers(h: Any) -> bool:
    """A built-in output whose data source is this computer's own loudspeakers."""
    return str(getattr(h, "transport", "")) == "built-in" and str(getattr(h, "source", "")) == "speakers"


def describe(hal: Any) -> List[Dict[str, Any]]:
    """Each output device the layer lists, as the window lists it: Device.to_json, and whether it is the computer's
    default output (`default`), is running for another program (`inUse`), is held by another (`heldElsewhere`), is this
    computer's own loudspeakers (`speakers`: refused), or plays through whatever it drives at full level and asks one
    more check (`drives`: a display or receiver, a built-in headphone or line output). Reads only; a layer that fails
    raises (never an empty list)."""
    out = []
    for h in hal.list():
        j = device_of(h).to_json()
        held = int(h.hog_pid)
        j.update({"default": bool(h.default), "inUse": bool(h.running_elsewhere) and held != hal.pid,
                  "heldElsewhere": held not in (-1, hal.pid), "speakers": speakers(h), "source": h.source,
                  "sourceCode": getattr(h, "source_code", ""),
                  "drives": h.transport in ("hdmi", "displayport", "built-in") and not speakers(h)})
        out.append(j)
    return out


class DeviceSink(Sink):
    """The computer's audio output devices through `hal` (the real layer or the fake). `state_dir` holds the restore
    records (and the fake's state file). `guard`: start a guard process per open stream. Records this layer made, left
    by a session that died, are applied when the sink is made, for the devices attached (`restored`); a record made by
    another layer is never applied through this one."""

    kind = "device"

    def __init__(self, hal: Any, state_dir: Path, *, guard: bool = True, expect_source: Optional[str] = None):
        self.hal = hal
        # the output's data source as the hookup was confirmed with (None: not held to one): a device whose source
        # reads otherwise when opened or before a play is refused, never taken as the new baseline
        self.expect_source = expect_source
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.guard = bool(guard)
        self.applier = (f"{APPLIER_REAL}:" if getattr(hal, "kind", "") == "coreaudio" else
                        f"{APPLIER_FAKE}:{getattr(hal, 'state_file', '')}")
        self._streams: Dict[str, "DeviceStream"] = {}
        self.restored: List[restore.RestoreRecord] = []
        self.refused: List[Tuple[Path, str]] = []
        self.kept: List[Tuple[restore.RestoreRecord, List[str]]] = []
        try:
            attached = [d.uid for d in hal.list()]
        except Exception:                                # noqa: BLE001  a layer that can't list: nothing to apply
            attached = []
        now, _ = restore.pending(self.state_dir, attached)
        for p, rec in now:
            if rec.applier != self.applier or restore.held_here(p):
                continue
            try:
                if restore.apply_file(p):
                    self.restored.append(rec)
                else:
                    left = list(LAST.get(rec.device_id, ([], []))[0])
                    self.kept.append((rec, left))
                    if left:
                        notice("dacNotPutBack", not_put_back_words(rec.device_name or rec.device_id, left))
            except restore.OutsideFolder as e:
                self.refused.append((p, str(e)))

    def list_devices(self) -> List[Device]:
        return [device_of(h) for h in self.hal.list()]

    def describe(self) -> List[Dict[str, Any]]:
        return describe(self.hal)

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
        if int(h.hog_pid) == self.hal.pid:
            out.insert(0, ("busy", HELD_HERE_WORDS))
        elif int(h.hog_pid) != -1:
            out.insert(0, ("sole_use", HELD_WORDS))
        elif h.running_elsewhere:
            out.insert(0, ("in_use", IN_USE_WORDS))
        if speakers(h):
            out.append(("speakers", SPEAKERS_WORDS.format(device=dev.name)))
        if self.expect_source is not None and str(h.source or "") != str(self.expect_source):
            out.append(("source", SOURCE_CONFIRMED_WORDS.format(device=dev.name, was=self.expect_source or "its output",
                                                                now=h.source or "another output")))
        streams = len(self.hal.layout(dev.id))
        if streams > 1:
            out.append(("format", STREAMS_WORDS.format(device=dev.name, n=streams)))
        if int(req.channels) > int(dev.channels):
            out.append(("not_offered", f"The device has {dev.channels} channels, not the {req.channels} asked for."))
        if req.carrier == "dop" and not dev.dop:
            out.append(("not_offered", NO_DSD_WORDS.format(device=dev.name)))
        if int(req.device_rate) not in dev.rates:
            out.append(("not_offered", NOT_OFFERED_WORDS.format(rate=_rate_words(req.device_rate),
                                                                rates=_rates_words(dev.rates))))
        elif choose_format(h.formats, req.width_needed, req.device_rate) is None:
            out.append(("format", NO_INTEGER_WORDS.format(rate=_rate_words(req.device_rate),
                                                          formats=", ".join(h.format_names()) or "none")))
        return out

    def _found(self, uid: str, h: Any) -> Dict[str, Any]:
        """The settings as found, whole: a value that can't be read is a refusal (never half a record)."""
        hal = self.hal
        found = {"rate": float(hal.rate(uid)), "physical": hal.physical(uid).to_json(),
                 "volumeDb": {k: v for k, v in hal.volume_db(uid).items() if k in h.volume},
                 "muted": {k: v for k, v in hal.muted(uid).items() if k in h.mute}}
        for kind, what in (("volumeDb", "volume"), ("muted", "mute")):
            missing = [k for k in (h.volume if kind == "volumeDb" else h.mute) if found[kind].get(k) is None]
            if missing:
                raise OpenRefused("volume", UNREAD_WORDS.format(what=f"{what} ({', '.join(missing)})"), device=uid)
        return found

    def _refuse(self, uid: str, failed: List[Tuple[str, str]]) -> None:
        code, words = failed[0]
        more = len(failed) - 1
        if more:
            words += f" ({more} more condition{'s' if more > 1 else ''} also failed.)"
        raise OpenRefused(code, words, failed=[{"code": c, "words": w} for c, w in failed],
                          failedWords="; ".join(f"{c}: {w}" for c, w in failed), device=uid)

    def open(self, req: OpenRequest) -> "DeviceStream":
        for_a_device(req)
        dev = self.device(req.device_id)
        uid = dev.id
        key = (self.applier, uid)
        with _HOLDING_LOCK:
            if key in _HOLDING:
                raise OpenRefused("busy", HELD_HERE_WORDS, device=uid)
            _HOLDING[key] = None                                     # (reserved through the open)
        try:
            stream = self._open(dev, req)
        except BaseException:
            with _HOLDING_LOCK:
                if _HOLDING.get(key) is None:
                    _HOLDING.pop(key, None)
            raise
        with _HOLDING_LOCK:
            _HOLDING[key] = stream
        return stream

    def _open(self, dev: Device, req: OpenRequest) -> "DeviceStream":
        hal, uid = self.hal, dev.id
        try:
            early = self._early(dev, req)
            if early:
                self._refuse(uid, early)
            h = hal.device(uid)
            found = self._found(uid, h)
            defaults = hal.default_outputs()
        except DeviceGone:
            raise OpenRefused("gone", f"No device with the identifier {uid!r} is attached.", device=uid) from None
        except HalError as e:
            raise OpenRefused("busy", f"The device could not be read: {e}", device=uid) from None
        # (1) the settings as found, written down before anything changes, and the guard started [design 4.1]
        rec = restore.RestoreRecord(uid, dev.name, {"found": found, "set": {}, "soleUse": -1}, self.applier)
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
        stream = None
        try:
            # (2) read again just before: another program may have started playing meanwhile
            if hal.running_elsewhere(uid) and hal.hog_pid(uid) == -1:
                raise OpenRefused("in_use", IN_USE_WORDS, device=uid)
            got = hal.take_sole_use(uid)
            if got != hal.pid:
                raise OpenRefused("sole_use", NOT_TAKEN_WORDS.format(pid=got), device=uid)
            stream = DeviceStream(self, dev, req, rec, path, guard, defaults)
            stream._set_rate_format(req)                                  # (3, 4)
            stream._unity()                                               # (5)
            refuse_unless(dev, req, self.readback(dev))                   # (6) read back [design 6.1]
            stream.opened = stream._now()
        except BaseException as e:
            ok = False
            try:
                ok = restore.apply(rec, within=restore.dac_folder_of(self.state_dir), records=self.state_dir)
            finally:
                if ok:
                    restore.remove(path)
                else:
                    restore.hand_over(path)
                if guard is not None:
                    guard.clean() if ok else guard.release(timeout=0.2)
                # what the rollback could not put back, and the sound output moving, said as a close says them
                left = list(LAST.get(uid, ([], []))[0]) if not ok else []
                if left:
                    notice("dacNotPutBack", not_put_back_words(dev.name, left))
                for w in moved_words(hal, defaults, dev.name):
                    notice("dacOutputMoved", w)
            if isinstance(e, (HalError, DeviceGone)):
                code = "gone" if isinstance(e, DeviceGone) else "busy"
                raise OpenRefused(code, f"The device could not be set: {e}", device=uid) from None
            raise
        self._streams[uid] = stream
        return stream


# ---------------------------------------------------------------------------------------------------------------------
# The stream

class DeviceStream(Stream):
    """An open stream to a device, held with sole use. Made by DeviceSink.open."""

    def __init__(self, sink: DeviceSink, device: Device, req: OpenRequest, rec: restore.RestoreRecord,
                 record_path: Path, guard: Optional[restore.Guard], defaults: Optional[Dict[str, str]] = None):
        self.sink, self.device, self.req = sink, device, req
        self.hal = sink.hal
        self.record, self.record_path, self.guard = rec, Path(record_path), guard
        self.closed = False
        self.restored_ok: Optional[bool] = None
        self.left: List[str] = []            # what could not be put back, with what to do by hand
        self.left_alone: List[str] = []      # what was left as someone changed it since the program set it
        self.moved: List[str] = []           # the computer's default or alert-sound output moved while held
        self.notes: List[str] = []           # what the program could not do cleanly (a buffer kept), said in the log
        self.defaults = dict(defaults or {})
        self.opened: Dict[str, Any] = {}
        self._ring: Any = None
        self._feeder: Optional[Feeder] = None
        self._pump: Optional[threading.Thread] = None
        self._handle: Any = None
        self._stop = threading.Event()
        self._length: Optional[int] = None
        self._lock = threading.RLock()
        self._last: Dict[str, int] = {}
        self._gone = False
        self._kept_rings: list = []
        self._watched: List[str] = []         # changes the watcher saw (and stopped the play for)
        self.error: Optional[BaseException] = None
        # (N1) a stop that could not be confirmed: what failed, in words (None once a stop is), and the callback's handle
        # a stop could not end, kept (never dropped) so the next stop tries it again
        self.stop_failed: Optional[str] = None
        self._unstopped: Any = None

    # -- ownership and the record
    def _own(self) -> None:
        """Proof before a write: sole use reads back as this process, else nothing is written."""
        try:
            h = self.hal.hog_pid(self.device.id)
        except DeviceGone:
            raise OpenRefused("gone", GONE_WORDS, device=self.device.id) from None
        if h != self.hal.pid:
            raise OpenRefused("sole_use", LOST_WORDS, device=self.device.id)

    def _intend(self, **values: Any) -> None:
        """Write what is about to be set into the record first, so a crash between the two leaves it known."""
        self.record.settings.setdefault("set", {})
        for k, v in values.items():
            if isinstance(v, dict) and isinstance(self.record.settings["set"].get(k), dict):
                self.record.settings["set"][k].update(v)
            else:
                self.record.settings["set"][k] = v
        restore.write_record(self.sink.state_dir, self.record, replace=True)

    def _seen(self, **values: Any) -> None:
        """What the device read after the program's writes: rate and format as lists of values seen; volume and mute
        as {control: the value confirmed} (kept apart from what the program meant to set, in "set")."""
        seen = self.record.settings.setdefault("seen", {})
        for k, v in values.items():
            if k in ("volumeDb", "muted"):
                seen.setdefault(k, {}).update(v)
            elif v not in seen.setdefault(k, []):
                seen[k].append(v)
        restore.write_record(self.sink.state_dir, self.record, replace=True)

    def _set_rate_format(self, req: OpenRequest) -> None:
        hal, uid = self.hal, self.device.id
        want = float(req.device_rate)
        fmt = choose_format(hal.device(uid).formats, req.width_needed, want)
        if fmt is None:
            raise OpenRefused("format", NO_INTEGER_WORDS.format(rate=_rate_words(want), formats="none at that rate"),
                              device=uid)
        self._own()
        self._intend(rate=want, physical=dict(fmt.to_json(), rate=want))
        if float(hal.rate(uid)) != want:                                   # (3) the rate
            self._own()
            hal.set_rate(uid, want)
        if not hal.physical(uid).same(fmt):                                # (4) the physical format
            self._own()
            hal.set_physical(uid, fmt, want)
        ok, got = settle(hal, uid, want, fmt)
        # what the device reads after the program's writes counts as the program's too (a rate read back a little
        # off, a format read back as another): putting back then knows it as set by the program, not by someone
        try:
            self._seen(rate=float(hal.rate(uid)), physical=hal.physical(uid).to_json())
        except (HalError, DeviceGone):
            pass
        if not ok:
            code = "rate" if float(hal.rate(uid)) != want else "format"
            raise OpenRefused(code, NOT_STEADY_WORDS.format(want=f"{_rate_words(want)}, {fmt.name}", secs=SETTLE_S,
                                                            got=got), device=uid)

    def _unity(self) -> None:
        """(5) Every volume control that can be set to unity, master first (the nearest its range reaches: one that
        can't reach 0 dB is the volume condition's refusal), and every mute that can be set off."""
        hal, uid = self.hal, self.device.id
        h = hal.device(uid)
        for key in _vol_keys(h.volume):
            unity = hal.unity_db(uid).get(key)
            target = 0.0 if unity is None else float(unity)
            rng = hal.volume_range(uid, key)
            if rng is not None:
                target = min(max(target, float(rng[0])), float(rng[1]))
            self._intend(volumeDb={key: target})
            self._own()
            hal.set_volume_db(uid, key, target)
            back = hal.volume_db(uid).get(key)
            if back is not None:
                self._seen(volumeDb={key: float(back)})                    # the value as the control holds it
        for key in _vol_keys(h.mute):
            if hal.muted(uid).get(key):
                self._intend(muted={key: False})
                self._own()
                hal.set_mute(uid, key, False)
                back = hal.muted(uid).get(key)
                if back is not None:
                    self._seen(muted={key: bool(back)})

    def _now(self) -> Dict[str, Any]:
        uid = self.device.id
        virt = [v.callback_ok(float(self.req.device_rate)) for v in self.hal.virtuals(uid)]
        return {"rate": float(self.hal.rate(uid)), "physical": self.hal.physical(uid).name,
                "volumeDb": self.hal.volume_db(uid), "muted": self.hal.muted(uid),
                "soleUse": self.hal.hog_pid(uid) == self.hal.pid, "callback": next((v for v in virt if v), None),
                "source": self.hal.data_source(uid)}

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
        if self.closed:
            raise OpenRefused("gone", "The stream is closed.", device=self.device.id)
        self._own()
        self.stop()
        req = OpenRequest(self.device.id, int(rate), int(bits if bits is not None else self.req.bits),
                          channels=self.req.channels, carrier=self.req.carrier)
        if int(req.device_rate) not in self.device.rates:
            raise OpenRefused("not_offered", NOT_OFFERED_WORDS.format(rate=_rate_words(req.device_rate),
                                                                      rates=_rates_words(self.device.rates)),
                              device=self.device.id)
        try:
            self._set_rate_format(req)
        except DeviceGone:
            raise OpenRefused("gone", GONE_WORDS, device=self.device.id) from None
        except HalError as e:
            raise OpenRefused("rate", f"The device could not be set to {_rate_words(req.device_rate)}: {e}",
                              device=self.device.id) from None
        rb = self.readback()
        refuse_unless(self.device, req, rb)
        self.req = req                                                      # (only once it holds)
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
        self._own()
        from dac import native
        uid = self.device.id
        rate = float(self.req.device_rate)
        bad = [v.callback_ok(rate) for v in self.hal.virtuals(uid)]          # again, just before the callback starts
        bad = [b for b in bad if b]
        if bad:
            raise OpenRefused("format", NOT_FLOAT_WORDS.format(why=bad[0]), device=uid)
        chans = int(feed.channels)
        cap = max(CHUNK_FRAMES * 2, int(math.ceil(RING_S * rate)))
        with self._lock:
            self._stop = threading.Event()
            self._ring = native.ring(cap, chans)
            checked_layout = list(self.hal.layout(uid))
            self._ring.layout(checked_layout)
            self._feeder = Feeder(feed, capacity=max(cap, CHUNK_FRAMES * 4), chunk=CHUNK_FRAMES, loop=loop).start()
            self._length = None if (loop or feed.length is None) else int(feed.length)
            self._last = {}
            self.error = None
            ready = threading.Event()
            self._pump = threading.Thread(target=self._run_pump, args=(self._ring, self._feeder, bits, chans,
                                                                       self._stop, ready),
                                          name="dac-device-pump", daemon=True)
            self._pump.start()
        if not ready.wait(READY_S) or self.error is not None:
            err = self.error or OpenRefused("busy", f"The samples did not reach the device's buffer within "
                                                    f"{READY_S:g} s: nothing was started.", device=uid)
            self.stop()
            raise err
        # again, immediately before the callback starts (filling the ring may have taken seconds): sole use, the
        # streams, every callback format, the layout and the output's source as checked; else nothing starts
        try:
            self._own()
            virt = self.hal.virtuals(uid)
            bad = [b for b in (v.callback_ok(rate) for v in virt) if b]
            lay = self.hal.layout(uid)
            why = ("the device has no output stream" if not virt else NOT_FLOAT_WORDS.format(why=bad[0]) if bad else
                   "the device's buffer layout changed" if list(lay) != list(checked_layout) else
                   SOURCE_WORDS.format(was=self.opened.get("source") or "its first output",
                                       now=self.hal.data_source(uid) or "another output")
                   if self.opened and self.hal.data_source(uid) != self.opened.get("source") else None)
        except (OpenRefused, HalError, DeviceGone) as e:
            self.stop()
            raise e if isinstance(e, OpenRefused) else OpenRefused("gone", GONE_WORDS, device=uid) from None
        if why:
            self.stop()
            raise OpenRefused("format" if "format" in why or "stream" in why or "layout" in why else "source", why,
                              device=uid)
        try:
            with self._lock:
                self._handle = self.hal.start(uid, self._ring)
        except (HalError, DeviceGone) as e:
            # a failed start: what the layer could not take apart (the callback, the listener) keeps the ring's
            # storage (the one teardown, told what failed), never freed under a callback that may still run
            self._teardown(also=list(getattr(e, "failed", None) or []))
            raise OpenRefused("gone" if isinstance(e, DeviceGone) else "busy",
                              f"The device could not be started: {e}", device=uid) from None
        threading.Thread(target=self._watch, args=(self._stop,), name="dac-device-watch", daemon=True).start()

    def _run_pump(self, ring: Any, feeder: Feeder, bits: int, chans: int, stop: threading.Event,
                  ready: threading.Event) -> None:
        buf = np.zeros((CHUNK_FRAMES, chans), dtype=np.int32)
        try:
            while not stop.is_set():
                err, ended = feeder.state()               # (one look, under the feeder's lock)
                if err is not None:                       # a feeder that failed is not the feed's end
                    raise err
                if ended:
                    ring.end()
                    break
                k = feeder.read_into(buf, block=True, timeout=0.5)
                if k == 0:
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

    def _watch(self, stop: threading.Event) -> None:
        """Each turn while playing: the device still attached, sole use still this process's, its output's source as
        it was opened. On any change the play is taken apart at once (the one teardown), so tones never go on through
        another output; the change is said by status()."""
        uid = self.device.id
        while not stop.wait(WATCH_S):
            try:
                if not self.hal.alive(uid):
                    self._gone = True
                    change = GONE_WORDS
                elif self.hal.hog_pid(uid) != self.hal.pid:
                    change = LOST_WORDS
                elif self.opened and self.hal.data_source(uid) != self.opened.get("source"):
                    change = SOURCE_WORDS.format(was=self.opened.get("source") or "its first output",
                                                 now=self.hal.data_source(uid) or "another output")
                else:
                    change = None
            except DeviceGone:
                self._gone, change = True, GONE_WORDS
            except HalError:
                change = None
            if change:
                self._watched.append(change)
                self._teardown()
                return

    def counts(self) -> Dict[str, int]:
        """The callback's counts of the play now (or the last one): frames delivered, silent frames, underruns,
        overloads, faults (layouts it was not started for), listening (overloads counted at all)."""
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
        st = StreamStatus(frames_played=played, underruns=int(c.get("underruns", 0)),
                          overloads=int(c.get("overloads", 0)), changes=self._changes(), playing=playing)
        # (beside the interface's fields: what makes a play not clean that it has no field for)
        st.faults = int(c.get("faults", 0))
        st.overloads_counted = bool(c.get("listening", 0)) if c else True
        st.error = self.error
        st.stop_failed = self.stop_failed             # (N1) a stop not confirmed: the callback may still play
        return st

    def _changes(self) -> List[str]:
        if self.closed:
            return []
        if self._gone or not self.hal.alive(self.device.id):
            return [GONE_WORDS]
        if not self.opened:
            return list(self._watched)
        try:
            now = self._now()
        except DeviceGone:
            return [GONE_WORDS]
        except HalError:
            return []
        words = []
        if not now["soleUse"] and self.opened.get("soleUse"):
            words.append(LOST_WORDS)
        if now["rate"] != self.opened["rate"]:
            words.append(f"The device's rate changed from {_rate_words(self.opened['rate'])} to "
                         f"{_rate_words(now['rate'])}.")
        if now["physical"] != self.opened["physical"]:
            words.append(f"The device's physical format changed from {self.opened['physical']} to "
                         f"{now['physical']}.")
        if now["callback"] and now["callback"] != self.opened.get("callback"):
            words.append(f"The device's callback format changed: {now['callback']}.")
        if now["source"] != self.opened.get("source"):
            words.append(SOURCE_WORDS.format(was=self.opened.get("source") or "its first output",
                                             now=now["source"] or "another output"))
        if now["volumeDb"] != self.opened["volumeDb"]:
            words.append("The device's volume changed.")
        if now["muted"] != self.opened["muted"]:
            words.append("The device's mute changed.")
        return list(dict.fromkeys(self._watched + words))

    def _teardown(self, also: Optional[List[str]] = None) -> None:
        """The one place a play is taken apart, under the stream's lock: the callback stopped and let go of and the
        listener removed (each step's failure kept), the feeder stopped, the pump ended; the ring's storage freed only
        when all of that succeeded, else kept (said in `notes`), never freed under a callback that may still run."""
        with self._lock:
            h, self._handle = self._handle, None
            retried = False
            if h is None and self._unstopped is not None:
                # (N1) a callback an earlier stop could not end: tried again, never forgotten
                h, self._unstopped, retried = self._unstopped, None, True
            ring, feeder, pump = self._ring, self._feeder, self._pump
            self._stop.set()
            failed: List[str] = list(also or [])
            now: List[str] = []                           # (N1) what failed of this stop itself
            if h is not None:
                try:
                    failed = now = list(self.hal.stop(h) or [])
                except Exception as e:                    # noqa: BLE001  kept: the storage then stays
                    failed = now = [f"the callback could not be stopped ({e})"]
                if now:
                    self._unstopped = h                   # (N1) still the device's: kept for the next stop to try
            if feeder is not None:
                feeder.stop()
            if pump is not None and pump is not threading.current_thread():
                pump.join(2.0)
                if pump.is_alive():
                    failed.append("the feeding thread did not end")
                    now = now + ["the feeding thread did not end"]
            if now:
                self.stop_failed = "; ".join(now)
            elif retried:
                self.stop_failed = None                   # the callback that would not stop has stopped now
            if ring is not None:
                if ring.ptr is not None:
                    self._last = ring.counts()
                if failed:
                    self._kept_rings.append(ring)
                    self.notes.append(LEAK_WORDS.format(why="; ".join(failed)))
                else:
                    ring.close()
                self._ring = None
            self._feeder, self._pump = None, None

    def stop(self) -> None:
        """Stop the play. (N1) A stop that could not be confirmed (the callback not stopped, the feeding thread not ended)
        raises NotStopped with what failed, and stays said (status().stop_failed) until a later stop confirms it."""
        self._teardown()
        if self.stop_failed:
            raise NotStopped(f"the stream to {self.device.name} could not be confirmed stopped ({self.stop_failed})")

    def close(self) -> None:
        """Stop, put the device back as found (sole use given up last) [design 4.1], remove the record and tell the
        guard "clean". What could not be put back is kept in the record (`left`, with what to do by hand) and the
        guard left to try; the computer's default and alert-sound outputs read again (`moved`)."""
        if self.closed:
            return
        self._teardown()                               # (a stop not confirmed stays said: stop_failed, status)
        ok = False
        try:
            ok = restore.apply(self.record, within=restore.dac_folder_of(self.sink.state_dir),
                               records=self.sink.state_dir)
            self.left, self.left_alone = [list(x) for x in LAST.get(self.device.id, ([], []))]
            if ok:
                restore.remove(self.record_path)
            else:
                restore.hand_over(self.record_path)        # the guard, or the next start, owns it now
            if self.guard is not None:
                self.guard.clean() if ok else self.guard.release(timeout=0.2)
        finally:
            self.closed = True
            self.restored_ok = ok
            self.moved = self._moved()
            if not ok and self.left:
                notice("dacNotPutBack", not_put_back_words(self.device.name, self.left))
            for w in self.moved:
                notice("dacOutputMoved", w)
            if self.sink._streams.get(self.device.id) is self:
                del self.sink._streams[self.device.id]
            with _HOLDING_LOCK:
                key = (self.sink.applier, self.device.id)
                if _HOLDING.get(key) is self:
                    del _HOLDING[key]

    def _moved(self) -> List[str]:
        return moved_words(self.hal, self.defaults, self.device.name)
