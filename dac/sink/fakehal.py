"""The fake of the audio layer (dac.sink.hal's interface, as dac.sink.coreaudio has it), in Python, for the suite: every
device it lists is made up, nothing reaches the computer's audio system. The fake and its faults are the program's own.

Each device's state lives in one JSON file (`state_file`), so that a guard in another process can put a device back
through the same fake. Its callback drains the native ring (dac.native.Ring.pull, the very code the real callback
runs) in a thread of its own at the device's rate, or step by step (`clock="manual"`: `tick`), and keeps what it took
(`played`), so a test sees the samples the device would have been handed.

Faults are planted with `plant(uid, ...)`: a device unplugged (`unplug`), sole use held by another program
(`hog_pid`), the device running for another program (`running_elsewhere`), a rate refused (`refuse_rates`), a rate
that reads back as another (`rate_reads`), settings the device will not change (`stuck`: "rate", "format", "volume",
"mute", "sole_use"), a set that raises (`raises`: "rate", "format", "volume", "mute", "give", "take"), a control that
can be read and not set (`readonly`), a format that reads back as another (`format_reads`), a callback format other
than float32 (`virtual`), a physical format whose choice turns the callback's format to another (`virtual_for`
{physical name: callback format name}), formats offered only at some rates (device_state's `format_rates`), a change
that lands late (`late_s`: rate and format read as before for that long), a volume control's range (`volume_range`),
the output's data source (`source`), the default and alert-sound outputs (`default`, `system_default`), a callback
handed another buffer layout (`layout`), an overload listener that can't be added (`no_listener`), a callback that
won't stop (`stop_fails`), a rate changed by someone else (`change`), overloads (`overload`) and a callback that
stalls (`stall`)."""
from __future__ import annotations

import fcntl
import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

import numpy as np

from dac.sink import restore
from dac.sink.hal import DeviceGone, HalDevice, HalError, PhysFormat

# The pid the fake says another program holds sole use with (always running: the system's first process).
OTHER_PID = 1
BUFFER_FRAMES = 512
SETTLE_S = 0.5
POLL_S = 0.002
STUCK_NAMES = ("rate", "format", "volume", "mute", "sole_use")


def phys(name: str, channels: int = 2) -> PhysFormat:
    """A physical format by its name ("int16", "int24", "int32", "float32"), packed, interleaved."""
    width = int("".join(c for c in name if c.isdigit()) or 0)
    integer = name.startswith("int")
    nbytes = 4 if width > 16 else 2
    flags = (1 if not integer else 4) | 8
    asbd = {"mFormatID": 0x6C70636D, "mFormatFlags": flags, "mBytesPerPacket": nbytes * channels,
            "mFramesPerPacket": 1, "mBytesPerFrame": nbytes * channels, "mChannelsPerFrame": channels,
            "mBitsPerChannel": width}
    return PhysFormat(name=name, integer=integer, width=width, rate=0.0, asbd=asbd)


def device_state(uid: str, name: str, *, transport: str = "usb", channels: int = 2,
                 rates=(44100, 48000, 88200, 96000, 176400, 192000), formats=("int16", "int24", "int32"),
                 rate: int = 48000, physical: str = "int24", volume: Optional[Dict[str, float]] = None,
                 mute: Optional[Dict[str, bool]] = None, default: bool = False,
                 format_rates: Optional[Dict[str, Any]] = None, source: str = "") -> Dict[str, Any]:
    """A device as the fake first finds it. format_rates: {format name: [(lowest, highest), ...]} where a format is
    offered at some rates only."""
    fr = format_rates or {}
    return {"uid": uid, "name": name, "transport": transport, "channels": int(channels), "rates": list(rates),
            "formats": [dict(phys(f, channels).to_json(), rates=[list(x) for x in fr.get(f, [])]) for f in formats],
            "rate": float(rate), "source": source, "systemDefault": bool(default), "raises": [], "readonly": [],
            "virtualFor": {}, "lateS": 0.0, "pending": {}, "volumeRange": {}, "layout": None, "noListener": False,
            "stopFails": False,
            "physical": dict(phys(physical, channels).to_json(), rate=float(rate)), "virtual": "float32",
            "volumeDb": dict(volume or {}), "muted": dict(mute or {}), "hog": -1, "runningElsewhere": False,
            "alive": True, "default": bool(default), "refuseRates": [], "rateReads": {}, "formatReads": {},
            "stuck": [], "writes": 0, "listed": True}


def dict_rate(f: PhysFormat, rate: float) -> PhysFormat:
    return PhysFormat(f.name, f.integer, f.width, float(rate), dict(f.asbd, rate=float(rate)), f.rates)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_states(path: Path) -> Dict[str, Dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return {}
    d = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(d, dict):
        raise ValueError(f"{p} is not the fake devices' state file")
    return d


@contextmanager
def _updating(path: Path) -> Iterator[Dict[str, Dict[str, Any]]]:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p.with_name(f".{p.name}.lock"), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        states = read_states(p)
        yield states
        restore.atomic_write_json(p, states)
    finally:
        os.close(fd)


class FakeHal:
    """The fake audio layer over a state file. `devices`: device_state dicts to add when the file doesn't hold them
    yet. `clock`: "real" (the callback drains the ring at the device's rate in a thread) or "manual" (tick)."""

    kind = "fake"

    def __init__(self, state_file: Any = None, devices: Optional[List[Dict[str, Any]]] = None, clock: str = "real",
                 pid: Optional[int] = None, **_: Any):
        if state_file is None:
            raise ValueError("the fake audio layer needs its state file")
        self.state_file = Path(state_file)
        self.clock = clock
        self.pid = int(os.getpid() if pid is None else pid)
        self.played: Dict[str, List[np.ndarray]] = {}
        self.calls: List[tuple] = []                  # every change asked for, in order: (what, uid, value)
        self._runs: Dict[str, Dict[str, Any]] = {}
        with _updating(self.state_file) as st:
            for d in devices or []:
                st.setdefault(d["uid"], json.loads(json.dumps(d)))

    # -- state
    def _due(self) -> None:
        """Changes that land late (late_s) land once their time has come."""
        st = read_states(self.state_file)
        if not any(d.get("pending") for d in st.values()):
            return
        now = time.time()
        with _updating(self.state_file) as st:
            for d in st.values():
                for k, (v, at) in list((d.get("pending") or {}).items()):
                    if now >= at:
                        d[k] = v
                        if k == "rate":
                            d["physical"]["rate"] = v
                        del d["pending"][k]

    def _state(self, uid: str) -> Dict[str, Any]:
        self._due()
        d = read_states(self.state_file).get(uid)
        if d is None or not d.get("alive", True) or not d.get("listed", True):
            raise DeviceGone(f"no audio device with the identifier {uid!r} is attached")
        return d

    def _hog_of(self, d: Dict[str, Any]) -> int:
        h = int(d.get("hog", -1))
        return h if h == -1 or _pid_alive(h) else -1          # the system frees sole use when its holder dies

    def plant(self, uid: str, **kw: Any) -> None:
        """Set a device's state directly, as the user, another program or the system would: any state key
        (rate, physical (a name), hog_pid, running_elsewhere, refuse_rates, rate_reads {asked: read}, format_reads
        {asked name: read name}, stuck, virtual, volume_db, muted, default, alive)."""
        keys = {"hog_pid": "hog", "running_elsewhere": "runningElsewhere", "refuse_rates": "refuseRates",
                "rate_reads": "rateReads", "format_reads": "formatReads", "volume_db": "volumeDb",
                "virtual_for": "virtualFor", "late_s": "lateS", "volume_range": "volumeRange",
                "system_default": "systemDefault", "no_listener": "noListener", "stop_fails": "stopFails",
                "start_fails": "startFails", "format_on_rate": "formatOnRate", "late_controls": "lateControls"}
        with _updating(self.state_file) as st:
            d = st[uid]
            for k, v in kw.items():
                k2 = keys.get(k, k)
                if k2 == "physical":
                    v = dict(phys(v, int(d["channels"])).to_json(), rate=float(d["rate"]))
                if k2 == "rateReads":
                    v = {str(int(a)): b for a, b in dict(v).items()}
                d[k2] = v

    def change(self, uid: str, **kw: Any) -> None:
        """A change made by someone else while the device may be held (the rate, the format, the volume)."""
        self.plant(uid, **kw)

    def unplug(self, uid: str) -> None:
        with _updating(self.state_file) as st:
            st[uid]["alive"] = False
            st[uid]["listed"] = False

    def plug(self, uid: str) -> None:
        with _updating(self.state_file) as st:
            st[uid]["alive"] = True
            st[uid]["listed"] = True

    def state(self, uid: str) -> Dict[str, Any]:
        """A device's whole state as the file holds it (for tests), unplugged or not."""
        return dict(read_states(self.state_file).get(uid) or {})

    # -- the interface: listing and reading
    def _describe(self, d: Dict[str, Any]) -> HalDevice:
        chans = int(d["channels"])
        return HalDevice(uid=d["uid"], name=d["name"], transport=d["transport"], channels=chans,
                         rates=tuple(int(r) for r in d["rates"]),
                         formats=tuple(PhysFormat.from_json(f) for f in d["formats"]),
                         running_elsewhere=bool(d.get("runningElsewhere")), hog_pid=self._hog_of(d),
                         default=bool(d.get("default")), alive=bool(d.get("alive", True)),
                         volume=tuple(k for k in d.get("volumeDb", {}) if k not in d.get("readonly", [])),
                         mute=tuple(k for k in d.get("muted", {}) if k not in d.get("readonly", [])),
                         source=str(d.get("source") or ""))

    def list(self) -> List[HalDevice]:
        return [self._describe(d) for d in read_states(self.state_file).values()
                if d.get("listed", True) and d.get("alive", True)]

    def device(self, uid: str) -> HalDevice:
        return self._describe(self._state(uid))

    def default_output_uid(self) -> str:
        return next((d["uid"] for d in read_states(self.state_file).values() if d.get("default")), "")

    def default_outputs(self) -> Dict[str, str]:
        st = read_states(self.state_file).values()
        return {"default": next((d["uid"] for d in st if d.get("default")), ""),
                "system": next((d["uid"] for d in st if d.get("systemDefault")), "")}

    def data_source(self, uid: str) -> str:
        return str(self._state(uid).get("source") or "")

    def layout(self, uid: str) -> List[int]:
        d = self._state(uid)
        return [int(d["channels"])]

    def virtuals(self, uid: str) -> List[PhysFormat]:
        return [self.virtual(uid)]

    def volume_range(self, uid: str, key: str):
        r = (self._state(uid).get("volumeRange") or {}).get(key)
        return (float(r[0]), float(r[1])) if r else (-96.0, 0.0)

    def alive(self, uid: str) -> bool:
        try:
            self._state(uid)
        except DeviceGone:
            return False
        return True

    def running_elsewhere(self, uid: str) -> bool:
        return bool(self._state(uid).get("runningElsewhere"))

    def rate(self, uid: str) -> float:
        return float(self._state(uid)["rate"])

    def physical(self, uid: str) -> PhysFormat:
        return PhysFormat.from_json(self._state(uid)["physical"])

    def virtual(self, uid: str) -> PhysFormat:
        d = self._state(uid)
        name = (d.get("virtualFor") or {}).get(d["physical"]["name"]) or d.get("virtual", "float32")
        return dict_rate(phys(name, int(d["channels"])), float(d["rate"]))

    def hog_pid(self, uid: str) -> int:
        return self._hog_of(self._state(uid))

    def volume_db(self, uid: str) -> Dict[str, Optional[float]]:
        return {k: (None if v is None else float(v)) for k, v in self._state(uid).get("volumeDb", {}).items()}

    def unity_db(self, uid: str) -> Dict[str, Optional[float]]:
        return {k: 0.0 for k in self._state(uid).get("volumeDb", {})}

    def muted(self, uid: str) -> Dict[str, Optional[bool]]:
        return {k: (None if v is None else bool(v)) for k, v in self._state(uid).get("muted", {}).items()}

    def buffer_frames(self, uid: str) -> int:
        self._state(uid)
        return BUFFER_FRAMES

    # -- the interface: changes
    def _changing(self, uid: str, what: str, fn: Callable[[Dict[str, Any]], None]) -> None:
        with _updating(self.state_file) as st:
            d = st.get(uid)
            if d is None or not d.get("alive", True) or not d.get("listed", True):
                raise DeviceGone(f"no audio device with the identifier {uid!r} is attached")
            h = self._hog_of(d)
            if h not in (-1, self.pid):
                raise HalError(f"the device is held by process {h}: '{what}' could not be set", 0x21686F67)  # '!hog'
            if what in d.get("raises", []):
                raise HalError(f"the device refused to set '{what}'", 0x6E6F7065)
            d["writes"] = int(d.get("writes", 0)) + 1
            if what in d.get("stuck", []):
                return
            fn(d)

    def set_rate(self, uid: str, hz: float) -> None:
        self.calls.append(("rate", uid, float(hz)))
        if int(hz) in [int(r) for r in self._state(uid).get("refuseRates", [])]:
            raise HalError(f"the device refused the rate {hz} Hz", 0x6E6F7065)                       # 'nope'

        def go(d):
            v = float(d.get("rateReads", {}).get(str(int(hz)), hz))
            if float(d.get("lateS") or 0) > 0:
                d.setdefault("pending", {})["rate"] = (v, time.time() + float(d["lateS"]))
                return
            d["rate"] = v
            d["physical"]["rate"] = d["rate"]
            if d.get("formatOnRate"):                  # a rate change that resets the physical format
                d["physical"] = dict(phys(d["formatOnRate"], int(d["channels"])).to_json(), rate=v)
        self._changing(uid, "rate", go)

    def set_physical(self, uid: str, fmt: PhysFormat, rate: Optional[float] = None) -> None:
        self.calls.append(("format", uid, fmt.name))

        def go(d):
            name = d.get("formatReads", {}).get(fmt.name, fmt.name)
            new = dict(phys(name, int(d["channels"])).to_json(), rate=float(d["rate"]))
            if float(d.get("lateS") or 0) > 0:
                d.setdefault("pending", {})["physical"] = (new, time.time() + float(d["lateS"]))
                return
            d["physical"] = new
        self._changing(uid, "format", go)

    def _settable(self, uid: str, key: str) -> None:
        if key in self._state(uid).get("readonly", []):
            raise HalError(f"the control '{key}' can be read and not set", 0x21737474)

    def set_volume_db(self, uid: str, key: str, db: float) -> None:
        self.calls.append(("volume", uid, (key, float(db))))
        self._settable(uid, key)
        def go(d):
            if float(d.get("lateS") or 0) > 0 and d.get("lateControls"):
                new = dict(d["volumeDb"], **{key: float(db)})
                d.setdefault("pending", {})["volumeDb"] = (new, time.time() + float(d["lateS"]))
                return
            d["volumeDb"][key] = float(db)
        self._changing(uid, "volume", go)

    def set_mute(self, uid: str, key: str, on: bool) -> None:
        self.calls.append(("mute", uid, (key, bool(on))))
        self._settable(uid, key)
        self._changing(uid, "mute", lambda d: d["muted"].__setitem__(key, bool(on)))

    def take_sole_use(self, uid: str) -> int:
        self.calls.append(("take", uid, self.pid))
        with _updating(self.state_file) as st:
            d = st.get(uid)
            if d is None or not d.get("alive", True):
                raise DeviceGone(f"no audio device with the identifier {uid!r} is attached")
            if "take" in d.get("raises", []):
                raise HalError("the device refused sole use", 0x6E6F7065)
            h = self._hog_of(d)
            if h == -1 and "sole_use" not in d.get("stuck", []):
                d["hog"] = self.pid
            return self._hog_of(d)

    def give_sole_use(self, uid: str) -> int:
        self.calls.append(("give", uid, self.pid))
        with _updating(self.state_file) as st:
            d = st.get(uid)
            if d is None or not d.get("alive", True):
                raise DeviceGone(f"no audio device with the identifier {uid!r} is attached")
            if "give" in d.get("raises", []):
                raise HalError("the device refused to give sole use up", 0x6E6F7065)
            if self._hog_of(d) == self.pid:
                d["hog"] = -1
            return self._hog_of(d)

    # -- the callback
    def start(self, uid: str, ring: Any) -> Any:
        d = self._state(uid)
        if d.get("virtual", "float32") != "float32":
            raise HalError("the fake callback hands float32 only")
        run = {"uid": uid, "ring": ring, "stop": threading.Event(), "chans": int(d["channels"]),
               "rate": float(d["rate"]), "stall": 0.0, "thread": None, "started": time.monotonic(),
               "layout": list(d.get("layout") or [int(d["channels"])]), "stopFails": bool(d.get("stopFails"))}
        ring.set_listening(not d.get("noListener"))
        if d.get("startFails") is not None:            # a start that fails, and what its taking apart could not do
            err = HalError("the device could not be started (planted)", 0x73746F70)
            err.failed = list(d.get("startFails") or [])
            raise err
        self.played.setdefault(uid, [])
        self._runs[uid] = run
        if self.clock == "real":
            t = threading.Thread(target=self._drain, args=(run,), name="fake-audio-callback", daemon=True)
            run["thread"] = t
            t.start()
        return run

    def _drain(self, run: Dict[str, Any]) -> None:
        period = BUFFER_FRAMES / run["rate"]
        nxt = time.monotonic()
        while not run["stop"].is_set():
            if not self.alive(run["uid"]):
                return                                    # unplugged: the system calls the callback no more
            if run["stall"] > 0:
                s, run["stall"] = run["stall"], 0.0
                time.sleep(s)
                nxt = time.monotonic()
            self._pull(run, BUFFER_FRAMES)
            nxt += period
            time.sleep(max(0.0, nxt - time.monotonic()))

    def _pull(self, run: Dict[str, Any], frames: int) -> None:
        # through the native callback itself, handed buffers as the device's layout has them
        lay = run["layout"]
        bufs = run["ring"].callback(lay, [int(frames) * c * 4 for c in lay])
        if len(lay) == 1:
            out = bufs[0].reshape(int(frames), lay[0])
        else:
            out = np.concatenate([b.reshape(int(frames), c) for b, c in zip(bufs, lay)], axis=1)
        self.played[run["uid"]].append(out)

    def tick(self, uid: str, frames: int = BUFFER_FRAMES, calls: int = 1) -> None:
        """(clock "manual") Run the callback `calls` times for `frames` frames each."""
        run = self._runs[uid]
        for _ in range(int(calls)):
            self._pull(run, frames)

    def stall(self, uid: str, seconds: float) -> None:
        """The callback held up once for this long (the ring runs dry behind it: underruns)."""
        self._runs[uid]["stall"] = float(seconds)

    def overload(self, uid: str, n: int = 1) -> None:
        for _ in range(int(n)):
            self._runs[uid]["ring"].overload()

    def stop(self, handle: Any) -> List[str]:
        if not handle or handle.get("stopped"):
            return list(handle.get("failed") or []) if handle else []
        if handle.get("stopFails"):
            return ["the device's callback did not stop (planted)"]
        handle["stop"].set()
        t = handle.get("thread")
        if t is not None:
            t.join(2.0)
        handle["stopped"] = True
        handle["failed"] = []
        if self._runs.get(handle["uid"]) is handle:
            del self._runs[handle["uid"]]
        return []

    def output(self, uid: str) -> np.ndarray:
        """Every frame the callback took, in order, as float32 [n, channels]."""
        parts = self.played.get(uid) or []
        return np.concatenate(parts) if parts else np.zeros((0, 2), dtype=np.float32)

    def wait(self, read, want, timeout: float = SETTLE_S) -> Any:
        end = time.monotonic() + float(timeout)
        v = read()
        while not want(v) and time.monotonic() < end:
            time.sleep(POLL_S)
            v = read()
        return v
