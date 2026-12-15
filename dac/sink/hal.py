"""The interface of the one layer that talks to the computer's audio system, shared by the real layer
(dac.sink.coreaudio, macOS's Core Audio) and its fake (dac.sink.fakehal), so that everything above it (the device sink,
the conditions, the restore record, the players) is tested on the fake. The interface and its words are the program's
own; the properties it reads and sets are Core Audio's (named in dac.sink.coreaudio).

A device is named by its lasting identifier (`uid`: Core Audio's device UID), never by its object number, which the
system hands out again when a device is plugged back in. Every method looks the device up by that identifier and
raises DeviceGone when it is not attached.

The physical format of a device is described as a dict (`PhysFormat.to_json`) the two layers share: its name in the
program's words ("int16", "int24", "int32", "float32"), whether its flags say integer, its width in bits, and the
fields the system needs to set it again exactly (`asbd`)."""
from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from dac.errors import DacError

# The standard rates looked for inside a range a device offers as continuous (the program's choice: the PCM rates
# the program plays).
STANDARD_RATES = (44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000)
# The layers by name: the real one is imported only when asked for by this name.
LAYERS = {"coreaudio": ("dac.sink.coreaudio", "CoreAudioHal"), "fake": ("dac.sink.fakehal", "FakeHal")}


class DeviceGone(DacError):
    """The device with this identifier is not attached (unplugged, or never there)."""


class HalError(DacError):
    """The audio system refused a request (its status code in `status`, its four letters in the words when it has
    them)."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = int(status)


@dataclass(frozen=True)
class PhysFormat:
    """A physical format: `name` ("int24", "float32", ... or "other"), `integer` (its flags say signed integer),
    `width` (bits per sample), `rate` (the rate it is described at, 0 when any), `asbd` (the system's own fields, to set
    it again exactly)."""
    name: str
    integer: bool
    width: int
    rate: float = 0.0
    asbd: Dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> Dict[str, Any]:
        return {"name": self.name, "integer": bool(self.integer), "width": int(self.width), "rate": float(self.rate),
                "asbd": dict(self.asbd)}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "PhysFormat":
        return PhysFormat(name=str(d.get("name", "")), integer=bool(d.get("integer", False)),
                          width=int(d.get("width", 0) or 0), rate=float(d.get("rate", 0.0) or 0.0),
                          asbd=dict(d.get("asbd") or {}))

    def same(self, other: "PhysFormat") -> bool:
        """The same format, the rate it is described at aside (a device describes its formats at any rate)."""
        a = {k: v for k, v in self.asbd.items() if k != "rate"}
        b = {k: v for k, v in other.asbd.items() if k != "rate"}
        return (self.name, self.integer, self.width) == (other.name, other.integer, other.width) and (
            not a or not b or a == b)


@dataclass(frozen=True)
class HalDevice:
    """An output device as the audio system lists it. `transport` in the program's words ("built-in", "usb",
    "bluetooth", "aggregate", "virtual", "unknown", ...); `channels` its output channels; `rates` the whole rates it
    offers; `formats` the physical formats its first output stream offers; `running_elsewhere` it is running for some
    program; `hog_pid` the process holding sole use (-1 none); `default` it is the computer's default output; `volume`
    and `mute` the controls it has that can be set, by key ("master", "1", "2", ...)."""
    uid: str
    name: str
    transport: str
    channels: int
    rates: Tuple[int, ...]
    formats: Tuple[PhysFormat, ...]
    running_elsewhere: bool
    hog_pid: int
    default: bool
    alive: bool = True
    volume: Tuple[str, ...] = ()
    mute: Tuple[str, ...] = ()
    object_id: int = 0

    def format_names(self) -> Tuple[str, ...]:
        return tuple(dict.fromkeys(f.name for f in self.formats))

    def to_json(self) -> Dict[str, Any]:
        return {"uid": self.uid, "name": self.name, "transport": self.transport, "channels": int(self.channels),
                "rates": [int(r) for r in self.rates], "formats": [f.to_json() for f in self.formats],
                "runningElsewhere": bool(self.running_elsewhere), "hogPid": int(self.hog_pid),
                "default": bool(self.default), "alive": bool(self.alive), "volume": list(self.volume),
                "mute": list(self.mute), "objectId": int(self.object_id)}


def rates_in(ranges: List[Tuple[float, float]]) -> Tuple[int, ...]:
    """The whole rates a list of (lowest, highest) ranges offers: a range of one rate gives that rate; a wider one
    the standard rates inside it."""
    out = set()
    for lo, hi in ranges:
        lo, hi = float(lo), float(hi)
        if lo == hi:
            if lo > 0 and lo == int(lo):
                out.add(int(lo))
        else:
            out.update(r for r in STANDARD_RATES if lo <= r <= hi)
    return tuple(sorted(out))


def layer(name: str, **kw: Any) -> Any:
    """The layer of this name ("coreaudio" or "fake"), made with `kw`. The real one is imported here and nowhere else
    in the program's start-up, so nothing loads Core Audio unless it is asked for by name."""
    if name not in LAYERS:
        raise ValueError(f"the audio layer is one of {sorted(LAYERS)}, not {name!r}")
    mod, cls = LAYERS[name]
    return getattr(importlib.import_module(mod), cls)(**kw)
