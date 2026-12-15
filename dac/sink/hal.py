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


class HalUnavailable(DacError):
    """The audio layer was asked for and could not be loaded or used: its reason in the words."""


class HalError(DacError):
    """The audio system refused a request (its status code in `status`, its four letters in the words when it has
    them)."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = int(status)


# Core Audio's format flags (CoreAudioBaseTypes.h), read by name here and in the layers
FLAG_FLOAT, FLAG_BIG, FLAG_SIGNED, FLAG_PACKED, FLAG_HIGH, FLAG_NONINTERLEAVED, FLAG_NONMIXABLE = 1, 2, 4, 8, 16, 32, 64


@dataclass(frozen=True)
class PhysFormat:
    """A physical format: `name` ("int24", "float32", ... or "other"), `integer` (its flags say signed integer),
    `width` (bits per sample), `rate` (the rate it is described at, 0 when any), `asbd` (the system's own fields, to set
    it again exactly), `rates` (the (lowest, highest) rate ranges it is offered at; empty: not said)."""
    name: str
    integer: bool
    width: int
    rate: float = 0.0
    asbd: Dict[str, Any] = field(default_factory=dict)
    rates: Tuple[Tuple[float, float], ...] = ()

    def to_json(self) -> Dict[str, Any]:
        return {"name": self.name, "integer": bool(self.integer), "width": int(self.width), "rate": float(self.rate),
                "asbd": dict(self.asbd), "rates": [[float(a), float(b)] for a, b in self.rates]}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "PhysFormat":
        return PhysFormat(name=str(d.get("name", "")), integer=bool(d.get("integer", False)),
                          width=int(d.get("width", 0) or 0), rate=float(d.get("rate", 0.0) or 0.0),
                          asbd=dict(d.get("asbd") or {}),
                          rates=tuple((float(a), float(b)) for a, b in (d.get("rates") or [])))

    @property
    def flags(self) -> int:
        return int(self.asbd.get("mFormatFlags", 0) or 0)

    @property
    def mixable(self) -> bool:
        """Not marked non-mixable: a non-mixable format can turn the callback's own format to integer."""
        return not (self.flags & FLAG_NONMIXABLE)

    def offered_at(self, rate: float) -> bool:
        """Whether this format is offered at `rate` (True when its ranges are not said)."""
        return not self.rates or any(float(a) <= float(rate) <= float(b) for a, b in self.rates)

    def callback_ok(self, rate: float) -> Optional[str]:
        """For a callback (virtual) format: None when it is 32-bit float, native-endian (little), packed, 4 bytes a
        channel, at `rate`; else what is wrong, in words."""
        a = self.asbd
        ch = int(a.get("mChannelsPerFrame", 0) or 0)
        per = int(a.get("mBytesPerFrame", 0) or 0)
        f = self.flags
        if int(a.get("mFormatID", 0) or 0) != 0x6C70636D:
            return "not linear PCM"
        if not f & FLAG_FLOAT or int(a.get("mBitsPerChannel", 0) or 0) != 32:
            return f"{self.name}, not 32-bit float"
        if f & FLAG_BIG:
            return "big-endian, not this computer's own byte order"
        if not f & FLAG_PACKED:
            return "not packed"
        if per != (4 if f & FLAG_NONINTERLEAVED else 4 * ch):
            return f"{per} bytes a frame for {ch} channels, not 4 bytes a channel"
        if self.rate and float(rate) and float(self.rate) != float(rate):
            return f"at {self.rate:g} Hz, not {float(rate):g} Hz"
        return None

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
    source: str = ""                    # the output's data source: "speakers", "headphones", another code as it is, ""
    source_code: str = ""               # ... and the system's own code for it, kept beside the word

    def format_names(self) -> Tuple[str, ...]:
        return tuple(dict.fromkeys(f.name for f in self.formats))

    def to_json(self) -> Dict[str, Any]:
        return {"uid": self.uid, "name": self.name, "transport": self.transport, "channels": int(self.channels),
                "rates": [int(r) for r in self.rates], "formats": [f.to_json() for f in self.formats],
                "runningElsewhere": bool(self.running_elsewhere), "hogPid": int(self.hog_pid),
                "default": bool(self.default), "alive": bool(self.alive), "volume": list(self.volume),
                "mute": list(self.mute), "objectId": int(self.object_id), "source": self.source,
                "sourceCode": self.source_code}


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
