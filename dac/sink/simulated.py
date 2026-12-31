"""The simulated sink [design 4.1, 12.9, 13.1]: codes go to a simulated DAC (dac.sim.dac), and the devices honour
every condition of [design 6.1], so each refusal can be tested [design T17]. The simulated devices and their behaviour
are the program's own.

Each device's state (its rate, physical format, per-channel volume and the setting each control calls 0 dB, mute, who
holds sole use, its transport) lives in one JSON file, `state_dir/sim-devices.json`, so that a guard in another process
can put it back [design 4.1]. Opening follows [design 4.2]'s order as far as a simulation has one: the settings as found
go into a restore record and the guard starts (dac.sink.restore); sole use is taken; the rate is set; the physical
format; the volume to unity and every mute off; then everything is read back and judged by dac.sink.base.conditions, and
any failure is a refusal that names the condition, with the device put back as it was found. Closing puts the settings
back, removes the record and tells the guard "clean". Importing this module registers the "sim" applier for restore
records ("sim:<state file>").

A device can be made to fail any condition with `set_state`: a setting it will not change (`stuck`: "rate",
"format", "volume", "mute", "sole_use"), sole use held by another program (`sole_use`: any owner), a transport
outside the allow-list, a physical format of the float kind, writes it ignores for a while (`refuse_writes`: a device
still held by a dying process).

Path faults (dac.sim.faults) can be put between the feed and the DAC: given as Fault objects, or as (Fault,
{"silent": True}) for a dropout or a repeat the stream's own flags miss. A dropout the stream sees counts as an
underrun in status(), a repeated block as an overload (a late cycle replayed); a silent one counts as neither, while
its codes are still delivered as the fault makes them [design T13].

Nothing here opens, lists or plays to the computer's audio devices."""
from __future__ import annotations

import copy
import fcntl
import json
import math
import os
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

import numpy as np

from dac import model as _M
from dac import text as _text
from dac.errors import OpenRefused
from dac.sim.dac import SimulatedDac, lines_of
from dac.sim.faults import Fault, FaultyFeed
from dac.sink import restore
from dac.sink.base import (Device, Feed, OpenRequest, Readback, Sink, Stream, StreamStatus, conditions,
                           dop_carrier_rate, for_a_device, format_is_integer, format_width, refuse_unless, unity_of)

STATE_FILE = restore.STATE_FILES["sim"]           # "sim-devices.json": the one file a "sim" record may name
APPLIER_KIND = "sim"
# What a restore record keeps and puts back: the settings opening changes.
RESTORED = ("rate", "physical", "volumeDb", "muted", "soleUse")
# The names `stuck` takes, by the setting each holds still.
STUCK_NAMES = {"rate": "rate", "physical": "format", "volumeDb": "volume", "muted": "mute", "soleUse": "sole_use"}
# set_state's keys: the state file's own (camelCase) and their snake_case spellings.
STATE_KEYS = {"rate": "rate", "physical": "physical", "integer": "integer", "width": "width",
              "volume_db": "volumeDb", "volumeDb": "volumeDb", "unity_db": "unityDb", "unityDb": "unityDb",
              "muted": "muted", "sole_use": "soleUse", "soleUse": "soleUse", "transport": "transport",
              "stuck": "stuck", "refuse_writes": "refuseWrites", "refuseWrites": "refuseWrites"}
# A device that exposes volume is found at this level (the program's choice), a listening level under unity, so that
# opening (to unity) and closing (back) both show in its state.
FOUND_VOLUME_DB = -12.0
# A play starts this long after the moment it is asked for on the analyzer's time base (the program's choice): a
# device's output latency,
# short against the analyzer's lead-in (43 ms at 48 kHz), so a record taken next starts on the signal.
PLAY_DELAY_S = 0.01
# The sink's flags a fault may carry beside it (Fault refuses unknown params, so they cannot ride in it), and the
# faults the stream's flags see: a dropout is an underrun, a repeated block an overload.
FAULT_OPTIONS = ("silent",)
FLAGGED = {"dropout": "underruns", "repeat": "overloads"}
# A device's mute as the simulated DAC plays it: this far under the volume's level, so the signal is gone (a digital
# mute; the DAC's own noise, added after the volume, stays). Finite because the DAC's volume must be.
MUTED_DB = -300.0


# ---------------------------------------------------------------------------------------------------------------------
# The state file

def default_state(device: Device) -> Dict[str, Any]:
    """A device's state as the sink first finds it: 44.1 kHz where offered (else its first rate), int24 where offered
    (else its first format), volume at FOUND_VOLUME_DB under unity on each channel where it exposes volume, the
    master unmuted where it exposes mute, nobody holding sole use, its listed transport."""
    vol = {"L": FOUND_VOLUME_DB, "R": FOUND_VOLUME_DB} if device.volume else {}
    return {"rate": 44100 if 44100 in device.rates else int(device.rates[0]) if device.rates else 0,
            "physical": "int24" if "int24" in device.formats else (device.formats[0] if device.formats else ""),
            "integer": None, "width": None,
            "volumeDb": vol, "unityDb": {k: 0.0 for k in vol}, "muted": {"master": False} if device.mute else {},
            "soleUse": None, "transport": device.transport, "stuck": [], "refuseWrites": 0}


def _lock_path(path: Path) -> Path:
    return path.with_name(f".{path.name}.lock")


def read_states(path: Path) -> Dict[str, Dict[str, Any]]:
    """Every device's state in a state file ({} when there is none yet)."""
    p = Path(path)
    if not p.exists():
        return {}
    d = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(d, dict):
        raise ValueError(f"{p} is not a simulated devices' state file (a JSON object of devices)")
    return d


@contextmanager
def _updating(path: Path) -> Iterator[Dict[str, Dict[str, Any]]]:
    """Read, change and write the state file under an exclusive lock: the guard in another process may be writing."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(_lock_path(p), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        states = read_states(p)
        yield states
        restore.atomic_write_json(p, states)
    finally:
        os.close(fd)                     # lets the lock go


def _norm(v: Any) -> Any:
    return json.loads(json.dumps(v))     # compare as JSON does: tuples as lists, 1 and 1.0 alike


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _owner_pid(owner: Any) -> Optional[int]:
    """The process of an owner token "pid:<n>:<session>"; None for another program (any other owner)."""
    parts = str(owner).split(":")
    if len(parts) >= 2 and parts[0] == "pid" and parts[1].isdigit():
        return int(parts[1])
    return None


def _writer_gone(state_dir: Path, device_id: str, pid: int) -> bool:
    """Whether the device's restore record was written by process `pid` and that writer is gone, proved by its lock
    (restore.writer_running): the system lets the lock go the moment the writer dies, before anyone reaps it, while
    a killed process not yet reaped (a zombie) still answers to its pid."""
    path = restore.record_path(state_dir, device_id)
    try:
        rec = restore.read_record(path)
    except (OSError, ValueError):
        return False
    return int(rec.pid) == int(pid) and not restore.writer_running(path)


def _held_elsewhere(owner: Any, state_dir: Optional[Path] = None, device_id: Optional[str] = None) -> bool:
    """Whether sole use is held by a live holder other than this process: another program, or another process that
    still runs. The system gives sole use up when its holder dies, so a dead holder's token holds nothing; with the
    state folder and the device, a holder whose restore record's lock is free counts as dead even before it is
    reaped."""
    if owner is None:
        return False
    pid = _owner_pid(owner)
    if pid is None:
        return True
    if pid == os.getpid():
        return False
    if state_dir is not None and device_id is not None and _writer_gone(Path(state_dir), device_id, pid):
        return False
    return _pid_alive(pid)


def _written_here(path: Path) -> bool:
    """Whether this process wrote the record at `path` and still holds its writer's lock: its own session's record
    (an open stream, or one whose close could not put the settings back), never one left by a session that died.
    restore.writer_running counts such a record as not held, as it is meant to be read only at the program's start."""
    return restore.held_here(path)


def _write(dev: Dict[str, Any], key: str, value: Any) -> None:
    # A setting the device holds still (stuck) is not changed: its read-back shows that.
    if STUCK_NAMES.get(key) in dev.get("stuck", []):
        return
    dev[key] = _norm(value)


def _sim_applier(rec: restore.RestoreRecord) -> bool:
    """One attempt to put a record's settings back on a simulated device: refused while a live process other than
    this one holds sole use (the dying process may hold it for a moment), and ignored while the device refuses
    writes; then read back and compared."""
    path = Path(rec.applier_arg)
    with _updating(path) as states:
        dev = states.get(rec.device_id)
        if dev is None:
            return False
        if _held_elsewhere(dev.get("soleUse"), path.parent, rec.device_id):
            return False
        refuse = int(dev.get("refuseWrites", 0) or 0)
        if refuse > 0:
            dev["refuseWrites"] = refuse - 1
        else:
            for k, v in rec.settings.items():
                _write(dev, k, v)
    back = read_states(path).get(rec.device_id, {})
    return all(_norm(back.get(k)) == _norm(v) for k, v in rec.settings.items())


restore.APPLIERS[APPLIER_KIND] = _sim_applier


# ---------------------------------------------------------------------------------------------------------------------
# Faults with the sink's own flags

def _faults(faults: Sequence[Any]) -> List[Tuple[Fault, Dict[str, Any]]]:
    out = []
    for item in faults or ():
        if isinstance(item, Fault):
            f, opts = item, {}
        elif isinstance(item, (tuple, list)) and len(item) == 2 and isinstance(item[0], Fault):
            f, opts = item[0], dict(item[1] or {})
        else:
            raise ValueError("a fault is a dac.sim.faults.Fault, or (Fault, {'silent': True})")
        unknown = set(opts) - set(FAULT_OPTIONS)
        if unknown:
            raise ValueError(f"a fault's sink options are {FAULT_OPTIONS}, not {sorted(unknown)}")
        if opts.get("silent") and f.kind not in FLAGGED:
            raise ValueError(f"only a {' or a '.join(FLAGGED)} can be silent: the stream flags nothing else")
        out.append((f, {"silent": bool(opts.get("silent", False))}))
    return out


def _refuse(device: Device, failed: List[Tuple[str, str]]) -> None:
    """Raise OpenRefused as dac.sink.base.refuse_unless does, for failures found before anything was changed."""
    code, words = failed[0]
    more = len(failed) - 1
    if more:
        words = words + f" ({more} more condition{'s' if more > 1 else ''} also failed.)"
    raise OpenRefused(code, words, failed=[{"code": c, "words": w} for c, w in failed],
                      failedWords="; ".join(f"{c}: {w}" for c, w in failed), device=device.id)


def _choose_format(device: Device, need: int) -> Optional[str]:
    """The physical format to set [design 4.2, 6.1]: 24-bit integer when it carries the signal, else the widest integer
    format the device offers; None when it offers no integer format."""
    ints = [f for f in device.formats if format_is_integer(f) and format_width(f)]
    if not ints:
        return None
    if need <= 24 and "int24" in ints:
        return "int24"
    return max(ints, key=lambda f: format_width(f) or 0)


# ---------------------------------------------------------------------------------------------------------------------
# The sink

class SimulatedSink(Sink):
    """Simulated devices, each with its SimulatedDac. `devices`: (Device, SimulatedDac) pairs. `state_dir` holds the
    state file and the restore records. `faults`: path faults between every feed and its DAC. `now`: a callable
    giving the present moment on the analyzer's time base in seconds (a FakeAnalyzer's source_time_s); None takes
    the DAC's own now_s (the end of the last span it rendered). `guard`: start a guard process on each open (False
    for unit tests that need none). Records left by a session that died are applied when the sink is made, for the
    devices it has (listed in `restored`)."""

    kind = "simulated"

    def __init__(self, devices: Sequence[Tuple[Device, SimulatedDac]], state_dir: Path, *, faults: Sequence[Any] = (),
                 now: Optional[Callable[[], float]] = None, guard: bool = True):
        self._devices: List[Tuple[Device, SimulatedDac]] = []
        seen = set()
        for dev, dac in devices:
            if not isinstance(dev, Device) or not isinstance(dac, SimulatedDac):
                raise ValueError("devices are (Device, SimulatedDac) pairs")
            if dev.id in seen:
                raise ValueError(f"two devices share the identifier {dev.id!r}")
            seen.add(dev.id)
            self._devices.append((dev, dac))
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.state_dir / STATE_FILE
        self.faults = _faults(faults)
        self.now = now
        self.guard = bool(guard)
        self.on_open: Optional[Callable[[Device, SimulatedDac], None]] = None   # told of each device opened
        self.on_close: Optional[Callable[[Device, SimulatedDac], None]] = None  # told of each stream closed
        self._streams: Dict[str, "SimulatedStream"] = {}                        # the open stream of each device
        with _updating(self.state_file) as states:
            for dev, _ in self._devices:
                states.setdefault(dev.id, default_state(dev))
        # [design 4.1]: a record left behind is applied at the next start when its device is attached and its writer
        # gone. A record this process holds is its own session's (a stream still open here), never one left behind, so a
        # second sink made in the same process leaves it, and the device under that stream, alone.
        self.restored: List[restore.RestoreRecord] = []
        # records refused because their applier would write outside the program's DAC folder: kept, never applied
        self.refused: List[Tuple[Path, str]] = []
        now_recs, _ = restore.pending(self.state_dir, [d.id for d, _ in self._devices])
        for p, rec in now_recs:
            if rec.applier_kind != APPLIER_KIND or _written_here(p):
                continue
            try:
                if restore.apply_file(p):
                    self.restored.append(rec)
            except restore.OutsideFolder as e:
                self.refused.append((p, str(e)))

    # -- devices and their state
    def list_devices(self) -> List[Device]:
        return [d for d, _ in self._devices]

    def dac(self, device_id: str) -> SimulatedDac:
        """The SimulatedDac behind a device."""
        for d, dac in self._devices:
            if d.id == device_id:
                return dac
        raise OpenRefused("gone", f"No device with the identifier {device_id!r} is attached.", device=device_id)

    def state(self, device_id: str) -> Dict[str, Any]:
        """A device's state as the file holds it now."""
        self.device(device_id)
        return dict(read_states(self.state_file).get(device_id) or {})

    def set_state(self, device_id: str, **state: Any) -> None:
        """Change a device's state directly, as the user or the system would (and to plant a failing condition):
        rate, physical, integer, width (None: from the format's name), volume_db, unity_db, muted, sole_use (an owner;
        any name but this sink's own token is another program), transport, stuck (settings the device will not
        change: "rate", "format", "volume", "mute", "sole_use"), refuse_writes (writes it ignores first)."""
        self.device(device_id)
        unknown = set(state) - set(STATE_KEYS)
        if unknown:
            raise ValueError(f"unknown device state {sorted(unknown)}; one of {sorted(set(STATE_KEYS.values()))}")
        stuck = state.get("stuck")
        if stuck is not None and set(stuck) - set(STUCK_NAMES.values()):
            raise ValueError(f"stuck names settings among {sorted(STUCK_NAMES.values())}")
        with _updating(self.state_file) as states:
            dev = states.setdefault(device_id, default_state(self.device(device_id)))
            for k, v in state.items():
                dev[STATE_KEYS[k]] = _norm(list(v) if k == "stuck" else v)
        st = self._streams.get(device_id)
        if st is not None:
            st._sync_dac()                   # a volume or mute changed while open reaches the output at once

    def readback(self, device_id: str, token: Optional[str] = None) -> Readback:
        """What the device says of itself now [design 6.1]; sole use counts as held when `token` holds it."""
        st = self.state(device_id)
        physical = str(st.get("physical", ""))
        integer = st.get("integer")
        width = st.get("width")
        return Readback(rate=st.get("rate"), physical=physical,
                        integer=format_is_integer(physical) if integer is None else bool(integer),
                        width=int((format_width(physical) or 0) if width is None else width),
                        volume_db=dict(st.get("volumeDb") or {}), unity_db=dict(st.get("unityDb") or {}),
                        muted=dict(st.get("muted") or {}),
                        sole_use=token is not None and st.get("soleUse") == token,
                        transport=str(st.get("transport", "")))

    def _now(self, dac: SimulatedDac) -> float:
        return float(self.now()) if self.now is not None else float(dac.now_s)

    def _change(self, device_id: str, **settings: Any) -> None:
        with _updating(self.state_file) as states:
            dev = states[device_id]
            for k, v in settings.items():
                _write(dev, k, v)

    # -- opening
    def open(self, req: OpenRequest) -> "SimulatedStream":
        for_a_device(req)
        dev = self.device(req.device_id)
        dac = self.dac(dev.id)
        if int(req.channels) > int(dev.channels):
            raise OpenRefused("not_offered", f"The device has {dev.channels} channels, not the {req.channels} asked "
                                             "for.", device=dev.id)
        st = self.state(dev.id)
        # What setting cannot mend is refused before anything is changed [design 6.1]: a transport outside the
        # allow-list, and
        # sole use held by another program (nothing could be set to unity safely without it).
        early = [(c, w) for c, w in conditions(dev, req, self.readback(dev.id)) if c == "transport"]
        if _held_elsewhere(st.get("soleUse"), self.state_dir, dev.id):
            early.insert(0, ("sole_use", "Sole use of the device is held by another program: other sounds could "
                                         "be mixed in."))
        if early:
            _refuse(dev, early)
        # [design 4.2]'s order of opening. (1) the settings as found into a restore record, and the guard started,
        # before anything changes [design 4.1]
        rec = restore.RestoreRecord(dev.id, dev.name, {k: st.get(k) for k in RESTORED},
                                    f"{APPLIER_KIND}:{self.state_file}")
        try:
            path = restore.write_record(self.state_dir, rec)
        except FileExistsError:
            raise OpenRefused("busy", "Another session has this device open, or its settings from an earlier "
                                      "session are still waiting to be put back.", device=dev.id) from None
        guard = None
        try:
            if self.guard:
                guard = restore.Guard.start(path)
        except BaseException:
            restore.remove(path)
            raise
        token = f"pid:{os.getpid()}:{uuid.uuid4().hex[:12]}"
        try:
            self._change(dev.id, soleUse=token)                        # (2) sole use
            if req.device_rate in dev.rates:                           # (3) the rate, where the device offers it
                self._change(dev.id, rate=int(req.device_rate))
            fmt = _choose_format(dev, req.width_needed)                # (4) the physical format
            if fmt is not None:
                self._change(dev.id, physical=fmt)
            now = self.state(dev.id)                                   # (5) unity and nothing muted
            unity = now.get("unityDb") or {}
            self._change(dev.id, volumeDb={k: (unity_of(k, unity) if unity_of(k, unity) is not None else 0.0)
                                           for k in (now.get("volumeDb") or {})},
                         muted={k: False for k in (now.get("muted") or {})})
            refuse_unless(dev, req, self.readback(dev.id, token))      # (8) read back [design 6.1]
        except BaseException:
            ok = restore.apply(rec, within=restore.dac_folder_of(self.state_dir))
            if ok:
                restore.remove(path)
            if guard is not None:
                if not ok:
                    restore.hand_over(path)            # the guard owns the record now [design 4.1]
                guard.clean() if ok else guard.release()
            raise
        stream = SimulatedStream(self, dev, dac, req, rec, path, guard, token)
        self._streams[dev.id] = stream
        if self.on_open is not None:
            self.on_open(dev, dac)
        return stream


# ---------------------------------------------------------------------------------------------------------------------
# The stream

class SimulatedStream(Stream):
    """An open stream to a simulated device. Made by SimulatedSink.open."""

    def __init__(self, sink: SimulatedSink, device: Device, dac: SimulatedDac, req: OpenRequest,
                 rec: restore.RestoreRecord, record_path: Path, guard: Optional[restore.Guard], token: str):
        self.sink, self.device, self.dac, self.req = sink, device, dac, req
        self.record, self.record_path, self.guard, self.token = rec, Path(record_path), guard, token
        self.opened = {k: sink.state(device.id).get(k) for k in RESTORED}   # as set by open, for status().changes
        self.closed = False
        self.restored_ok: Optional[bool] = None
        self._play: Optional[Dict[str, Any]] = None
        self._delivered: Optional[Callable[[int, int], np.ndarray]] = None

    def readback(self) -> Readback:
        rb = self.sink.readback(self.device.id, self.token)
        self._sync_dac(rb)
        return rb

    def _sync_dac(self, rb: Optional[Readback] = None) -> None:
        """Make the DAC's output follow the device's volume and mute as its state holds them now ([design 6.2]: a level
        changed mid-run must show in what is measured, not only in the read-back). A mute is a digital one: the
        signal goes, the DAC's analogue noise stays."""
        if self.closed or not (self.device.volume or self.device.mute):
            return
        rb = self.sink.readback(self.device.id, self.token) if rb is None else rb
        db = _volume_offset(rb) if self.device.volume else 0.0
        if self.device.mute and any(bool(v) for v in rb.muted.values()):
            db += MUTED_DB
        if db != self.dac.volume_db:
            self.dac.volume_db = db

    def play(self, feed: Feed, loop: bool = False) -> None:
        """Hand the feed's frames (through the sink's faults) to the device's SimulatedDac, with the ideal lines of the
        feed's signal when it carries one, starting PLAY_DELAY_S after now on the analyzer's time base; returns at
        once. A play replaces the one before."""
        if self.closed:
            raise ValueError("the stream is closed")
        carrier = str(getattr(feed, "carrier", "pcm"))
        if carrier != self.req.carrier:
            raise ValueError(f"a {carrier} feed on a stream opened for {self.req.carrier}")
        if carrier == "dop":
            _check_dop_feed(feed, self.req)
        bits = int(feed.bits)
        if bits > self.req.width_needed:
            raise ValueError(f"a {bits}-bit feed on a stream opened for {self.req.width_needed} bits")
        channels = int(getattr(feed, "channels", 2))
        if channels not in (1, 2):
            raise ValueError("the simulated DAC plays one or two channels")
        length = None if (loop or feed.length is None) else int(feed.length)
        sig = getattr(feed, "signal", None)
        lines = lines_of(sig) if sig is not None else []
        if carrier == "dop" and isinstance(sig, _M.DsdStream):
            # the DAC remembers its last plays (dac.sim.dac.KEEP_SEGMENTS): the words, not the stream they were made
            # from, whose bits take four times as much
            feed = copy.copy(feed)
            feed.signal = None
        get = _frames_of(feed, channels, None if feed.length is None or not loop else int(feed.length))
        rate = int(self.req.device_rate)
        if self.sink.faults:
            ff = FaultyFeed(get, [f for f, _ in self.sink.faults], bits=bits, rate=rate, channels=2, length=length)
            get, rate, length = ff.frames, int(ff.rate), ff.length
            lines = ff.lines(lines)
            ff.record(self.dac)
        self._delivered = get
        self._sync_dac()
        start = self.sink._now(self.dac) + PLAY_DELAY_S
        self.dac.play(rate=rate, bits=bits, frames=get, lines=lines, start_s=start, length=length, carrier=carrier)
        self._play = {"start_s": start, "rate": rate, "length": length, "stopped_at": None}

    def delivered(self, start: int, n: int) -> np.ndarray:
        """Frames start..start+n as the path delivers them to the DAC (the faults applied): int [n, 2]."""
        if self._delivered is None:
            raise ValueError("nothing has been played")
        return np.asarray(self._delivered(int(start), int(n)))

    def _frames_played(self) -> int:
        p = self._play
        if p is None:
            return 0
        t = p["stopped_at"] if p["stopped_at"] is not None else self.sink._now(self.dac)
        played = (float(self.dac.dac_time(t)) - float(self.dac.dac_time(p["start_s"]))) * p["rate"]
        k = max(0, int(math.floor(played + 1e-9)))
        return k if p["length"] is None else min(k, int(p["length"]))

    def status(self) -> StreamStatus:
        """Frames played by now on the DAC's clock; underruns and overloads the stream's flags show (planted
        dropouts and repeats it has reached that are not silent); any change of the device's state since open."""
        self._sync_dac()
        frames = self._frames_played()
        counts = {"underruns": 0, "overloads": 0}
        if self._play is not None:
            for f, opts in self.sink.faults:
                if f.kind in FLAGGED and not opts["silent"] and int(f.p("at")) < frames:
                    counts[FLAGGED[f.kind]] += 1
        p = self._play
        playing = (p is not None and p["stopped_at"] is None and not self.closed
                   and (p["length"] is None or frames < p["length"]))
        return StreamStatus(frames_played=frames, underruns=counts["underruns"], overloads=counts["overloads"],
                            changes=self._changes(), playing=playing)

    def _changes(self) -> List[str]:
        if self.closed:
            return []
        now = self.sink.state(self.device.id)
        words = []
        for k, what, unit in (("rate", "rate", "Hz"), ("physical", "physical format", ""), ("volumeDb", "volume", "dB"),
                              ("muted", "mute", ""), ("soleUse", "sole use", "")):
            if _norm(now.get(k)) != _norm(self.opened.get(k)):
                if k == "soleUse":
                    words.append("Sole use of the device was lost.")
                else:
                    words.append(f"The device's {what} changed from {_say(self.opened.get(k), unit)} to "
                                 f"{_say(now.get(k), unit)}.")
        return words

    def stop(self) -> None:
        p = self._play
        if p is not None and p["stopped_at"] is None:
            t = self.sink._now(self.dac)
            self.dac.stop(t)
            p["stopped_at"] = t

    def close(self) -> None:
        """Stop, put the device's settings back as found (releasing sole use) [design 4.1], remove the record and tell
        the guard "clean". When the settings will not go back the record is kept and the guard is left to try (and keep
        it for the next start). Then the sink's on_close is told (the demo detaches the DAC from the analyzer)."""
        if self.closed:
            return
        self.stop()
        ok = False
        try:
            ok = restore.apply(self.record, within=restore.dac_folder_of(self.sink.state_dir))
            if ok:
                restore.remove(self.record_path)
            if self.guard is not None:
                if not ok:
                    restore.hand_over(self.record_path)    # the guard owns the record now [design 4.1]
                self.guard.clean() if ok else self.guard.release()
        finally:
            self.closed = True
            self.restored_ok = ok
            if self.sink._streams.get(self.device.id) is self:
                del self.sink._streams[self.device.id]
            if self.sink.on_close is not None:
                self.sink.on_close(self.device, self.dac)


def _check_dop_feed(feed: Feed, req: OpenRequest) -> None:
    """ValueError for DoP words made for another carrier rate than the stream runs at, by the rate the feed names or by
    its DSD stream's: they would play at the wrong speed."""
    named, sig = getattr(feed, "carrier_rate", None), getattr(feed, "signal", None)
    for hz in (named, dop_carrier_rate(int(sig.rate)) if isinstance(sig, _M.DsdStream) else None):
        if hz is not None and int(hz) != req.device_rate:
            raise ValueError(f"DoP words for a carrier of {int(hz)} Hz on a stream opened at {req.device_rate} Hz")


def _frames_of(feed: Feed, channels: int, wrap: Optional[int]) -> Callable[[int, int], np.ndarray]:
    """frames(start, n) of a feed as [n, 2]: a one-channel feed on the left; a finite feed looped by wrapping."""
    def get(start: int, n: int) -> np.ndarray:
        if wrap is None:
            x = np.asarray(feed.frames(start, n))
        else:
            parts, pos, left = [], start % wrap, n
            while left > 0:
                take = min(wrap - pos, left)
                parts.append(np.asarray(feed.frames(pos, take)))
                left -= take
                pos = 0
            x = np.concatenate(parts) if parts else np.zeros((0, channels), dtype=np.int64)
        x = x[:, None] if x.ndim == 1 else x
        if x.shape[1] == 2:
            return x
        out = np.zeros((x.shape[0], 2), dtype=x.dtype)
        out[:, 0] = x[:, 0]
        return out
    return get


def _volume_offset(rb: Readback) -> float:
    """The level a device's volume controls give, dB from unity: the master's offset plus the channels' mean (a
    mismatch between channels is refused at open, so the mean is the level)."""
    def off(k):
        v, u = rb.volume_db.get(k), unity_of(k, rb.unity_db)
        return None if v is None else float(v) - (0.0 if u is None else float(u))
    master = [off(k) for k in rb.volume_db if str(k).lower() in ("master", "main", "0")]
    chans = [off(k) for k in rb.volume_db if str(k).lower() not in ("master", "main", "0")]
    chans = [c for c in chans if c is not None]
    total = sum(m for m in master if m is not None) + (sum(chans) / len(chans) if chans else 0.0)
    return total if math.isfinite(total) else 0.0


def _say(v: Any, unit: str = "") -> str:
    """A setting in words: figures through dac.text, a mute as on or off."""
    if isinstance(v, dict):
        return ", ".join(f"{k} {_say(x, unit)}" for k, x in v.items()) or "none"
    if isinstance(v, bool):
        return "on" if v else "off"
    if v is None:
        return "none"
    if isinstance(v, (int, float)):
        return _text.num(float(v), unit, n=6)
    return str(v)
