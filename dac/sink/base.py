"""The sink interface [design 4.1] and the conditions a device must meet before anything is played to it
[design 6.1]. Both are the program's own; DoP's word layout and rates come from the DoP standard [DoP 1.1 §2, §3].

A sink gets integer codes to a DAC: the computer's audio output (that backend waits for the bench trial with a real DAC
[design 4.2]), test files, or the simulator. It knows nothing about measurements. Codes are integers throughout; no
float audio crosses this interface. A stream is fed from a Feed: anything with `bits`, `channels`, `length` (None:
endless) and `frames(start, n)` giving int codes [n, channels] in units of `bits`.

`conditions(device, req, rb)` is the one judge of [design 6.1]. Every backend reads its device back after setting it and
asks this function; `open` refuses (OpenRefused, through `refuse_unless`) when anything comes back failed, naming it.

`Feeder` fills a preallocated ring buffer from a Feed in a thread of its own, ahead of whoever plays it, so that
playback never waits on the measuring code ([design 4.1], last item): it allocates nothing per chunk when the feed can
write into a buffer it is given (`frames_into`), as `array_feed`'s can."""
from __future__ import annotations

import importlib
import math
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Tuple, runtime_checkable

import numpy as np

from dac import text as _text
from dac import thresholds as _T
from dac.errors import NotBuilt, OpenRefused

# [design 6.1]: the transports a signal may leave by. Every other is refused, among them Bluetooth, AirPlay, aggregate
# and virtual devices: a virtual device can hand the signal on changed, and a wireless one re-codes it.
TRANSPORTS_ALLOWED = ("usb", "built-in", "hdmi", "displayport", "thunderbolt", "firewire", "pci")
# The physical formats a device may name. A format counts as integer by its kind (its flags), never by its bit
# count: float32 is 32 bits and still refused [design 4.2, 6.1].
FORMATS = ("int16", "int24", "int32", "float32")
# [design 4.4, 4.5]: how the codes travel, and the kind each says a request's rate is: "dop", DSD in PCM frames; "dsd-file",
# a DSD stream's own bits, written to a test file and taken by no device. "dsd-native" is defined and reserved [design 4.5].
CARRIERS = ("pcm", "dop", "dsd-file")
CARRIERS_RESERVED = ("dsd-native",)
KIND_OF_CARRIER = {"pcm": "pcm", "dop": "dsd", "dsd-file": "dsd"}
# [design 6.1, 4.4]: DoP needs the 24-bit path whole (the marker in the top byte, sixteen DSD bits under it
# [DoP 1.1 §2]).
DOP_WIDTH_BITS = _T.DOP_WORD_BITS
# The highest PCM rate DoP is sent at: DSD512's, 1.4112 and 1.536 MHz. DSD1024 would need 2.8224 or 3.072 MHz.
DOP_CARRIER_MAX_HZ = 1536000
DOP_TOO_FAST_WORDS = ("{name} can't be sent over DoP: DoP would need a PCM rate of {needs}, and this program sends DoP at up "
                      "to {most}. Choose DSD512 or lower, or choose File playback under Signal source, which writes "
                      "{name} files.")
# [design 6.1]: a volume read back within this of unity counts as unity. Not a starting value of [design 15.2]: it only
# absorbs the rounding of a device's decibel read-out (a single-precision float), far under any gain a path could hide.
VOLUME_UNITY_TOL_DB = 0.001
# The order the conditions are judged and reported in: the table of [design 6.1], top to bottom (also OpenRefused's
# codes).
CONDITIONS = ("rate", "format", "volume", "sole_use", "transport")

_TRANSPORT_WORDS = {"usb": "USB", "built-in": "built-in", "hdmi": "HDMI", "displayport": "DisplayPort",
                    "thunderbolt": "Thunderbolt", "firewire": "FireWire", "pci": "PCI", "bluetooth": "Bluetooth",
                    "bluetooth-le": "Bluetooth LE", "airplay": "AirPlay", "aggregate": "an aggregate device",
                    "virtual": "a virtual device", "network": "a network device"}


def _transport_key(t: Any) -> str:
    return str(t or "").strip().lower()


def _transport_words(t: Any) -> str:
    k = _transport_key(t)
    return _TRANSPORT_WORDS.get(k, f"'{k}'" if k else "not stated")


def format_width(physical: str) -> Optional[int]:
    """The bit count in a format's name ("int24" -> 24, "float32" -> 32), or None when it names none."""
    digits = "".join(ch for ch in str(physical) if ch.isdigit())
    return int(digits) if digits else None


def format_is_integer(physical: str) -> bool:
    """Whether a format's name is of the integer kind ("int16", "int24", "int32"; never "float32")."""
    p = str(physical).strip().lower()
    return p.startswith("int") or p.startswith("sint") or p.startswith("uint")


def _rate_value(rate: Any) -> Any:
    """A rate as read back, kept as it came: whole as an int, anything else as a float (a device's nominal rate is a
    float, and 48000.7 Hz must not be cut to 48000)."""
    r = float(rate)
    return int(r) if math.isfinite(r) and r == int(r) else r


def _rate_words(rate: Any) -> str:
    """A read-back rate in words: whole hertz printed whole, anything else with its fraction (never rounded to the
    rate it was compared with)."""
    try:
        r = float(rate)
    except (TypeError, ValueError):
        return f"{rate!r} Hz"
    if not math.isfinite(r):
        return "a rate that could not be read as a number"
    if r == int(r):
        return f"{int(r)} Hz"
    return f"{r:.6f}".rstrip("0").rstrip(".") + " Hz"


def _finite(v: Any) -> Optional[float]:
    """The value as a finite float, or None when it is not a finite number (NaN, an infinity, a string)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _check_rate(rate: Any, what: str) -> int:
    if isinstance(rate, bool) or int(rate) != rate or int(rate) <= 0:
        raise ValueError(f"{what} must be a whole number of hertz above 0, not {rate!r}")
    return int(rate)


# ---------------------------------------------------------------------------------------------------------------------
# The plain values of the interface

@dataclass(frozen=True)
class Device:
    """A device as a sink lists it [design 4.1]. `id` is the system's identifier, never the name: two DACs of one model
    share a name [design 4.2]. `volume` and `mute` say whether it exposes those controls."""
    id: str
    name: str
    transport: str
    channels: int
    rates: Tuple[int, ...]
    formats: Tuple[str, ...]
    volume: bool
    mute: bool
    dop: bool = False
    about: str = ""

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id:
            raise ValueError("a device needs its identifier")
        if int(self.channels) != self.channels or int(self.channels) < 1:
            raise ValueError(f"a device has one channel or more, not {self.channels!r}")
        object.__setattr__(self, "rates", tuple(_check_rate(r, "a device's rate") for r in self.rates))
        object.__setattr__(self, "formats", tuple(str(f) for f in self.formats))
        object.__setattr__(self, "transport", _transport_key(self.transport))

    @property
    def transport_allowed(self) -> bool:
        return self.transport in TRANSPORTS_ALLOWED

    def offers(self, rate: int, physical: Optional[str] = None) -> bool:
        """Whether the device lists this rate (and this physical format, when one is given)."""
        return int(rate) in self.rates and (physical is None or physical in self.formats)

    def to_json(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "transport": self.transport, "channels": int(self.channels),
                "rates": [int(r) for r in self.rates], "formats": list(self.formats), "volume": bool(self.volume),
                "mute": bool(self.mute), "dop": bool(self.dop), "about": self.about,
                "transportAllowed": self.transport_allowed}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "Device":
        return Device(id=d["id"], name=d.get("name", ""), transport=d.get("transport", ""),
                      channels=int(d.get("channels", 2)), rates=tuple(d.get("rates", ())),
                      formats=tuple(d.get("formats", ())), volume=bool(d.get("volume", False)),
                      mute=bool(d.get("mute", False)), dop=bool(d.get("dop", False)), about=d.get("about", ""))


def check_dop_rate(dsd_rate: int) -> None:
    """OpenRefused "not_offered" for a DSD rate whose DoP carrier rate is above DOP_CARRIER_MAX_HZ, with the cause."""
    dop = importlib.import_module("dac.files.dop")
    needs = dop.carrier_rate(int(dsd_rate))
    if needs > DOP_CARRIER_MAX_HZ:
        base = 44100 if int(dsd_rate) % 44100 == 0 else 48000
        raise OpenRefused("not_offered", DOP_TOO_FAST_WORDS.format(
            name=f"DSD{int(dsd_rate) // base}", needs=_text.num(needs / 1e6, "MHz", n=5),
            most=_text.num(DOP_CARRIER_MAX_HZ / 1e6, "MHz", n=5)))


def dop_carrier_rate(dsd_rate: int) -> int:
    """The PCM rate at which DoP carries a DSD rate here: what everything that makes or takes DoP words goes by.
    ValueError for a rate that is none of the program's DSD rates; OpenRefused for one too high for DoP."""
    if int(dsd_rate) not in _T.DSD_RATES:
        raise ValueError(f"DoP carries a DSD rate ({', '.join(str(r) for r in _T.DSD_RATES)} Hz), not {dsd_rate!r} Hz")
    check_dop_rate(dsd_rate)
    return importlib.import_module("dac.files.dop").carrier_rate(int(dsd_rate))


@dataclass(frozen=True)
class OpenRequest:
    """What a stream is opened for [design 4.1]. `rate` is always the signal's own, and `carrier` says its kind (`kind`):
    a PCM rate, or the bit rate of a DSD stream, never the rate of the frames that carry it (`device_rate`, worked out
    here and nowhere else; a carrier rate that comes from outside goes through dac.files.dop.dsd_rate_of_carrier).
    `bits` is the signal's word length (1 for DSD; DoP always needs 24). A DSD rate too high for DoP is refused
    (check_dop_rate)."""
    device_id: str
    rate: int
    bits: int
    channels: int = 2
    sole_use: bool = True
    carrier: str = "pcm"

    def __post_init__(self):
        if self.carrier in CARRIERS_RESERVED:
            raise NotBuilt("Native DSD (4.5) is defined and not built: DSD reaches a DAC by DoP for now.")
        if self.carrier not in CARRIERS:
            raise ValueError(f"the carrier is one of {CARRIERS}, not {self.carrier!r}")
        _check_rate(self.rate, "the rate asked for")
        if int(self.bits) != self.bits or not 1 <= int(self.bits) <= 32:
            raise ValueError(f"the word length must be 1 to 32 bits, not {self.bits!r}")
        if int(self.channels) != self.channels or int(self.channels) < 1:
            raise ValueError(f"a stream has one channel or more, not {self.channels!r}")
        # [design 4.4; DoP 1.1 §2, §3]: a DSD request names a DSD rate, nothing else, or a carrier rate would pass as one.
        if self.kind == "dsd" and int(self.rate) not in _T.DSD_RATES:
            raise ValueError(f"DSD is asked for by its own DSD rate ({', '.join(str(r) for r in _T.DSD_RATES)} Hz), not "
                             f"{self.rate!r} Hz")
        if self.carrier == "dop":
            check_dop_rate(self.rate)

    @property
    def kind(self) -> str:
        """What `rate` is the rate of: "pcm" or "dsd"."""
        return KIND_OF_CARRIER[self.carrier]

    @property
    def samples_per_frame(self) -> int:
        """How many of the signal's samples (a channel) one frame of the stream carries: 16 for DoP [DoP 1.1 §2], else
        1."""
        return importlib.import_module("dac.files.dop").BITS_PER_WORD if self.carrier == "dop" else 1

    @property
    def device_rate(self) -> int:
        """The rate the device must run at: the signal's own for PCM, the carrier rate for DoP
        [design 4.4; DoP 1.1 §2]."""
        return int(self.rate) // self.samples_per_frame

    @property
    def width_needed(self) -> int:
        """The narrowest integer physical format that carries the signal whole: its word length, 24 for DoP."""
        return DOP_WIDTH_BITS if self.carrier == "dop" else int(self.bits)

    def to_json(self) -> Dict[str, Any]:
        return {"deviceId": self.device_id, "rate": int(self.rate), "bits": int(self.bits),
                "channels": int(self.channels), "soleUse": bool(self.sole_use), "carrier": self.carrier,
                "deviceRate": self.device_rate, "widthNeeded": self.width_needed}


@dataclass
class Readback:
    """What a device says of itself after it was set [design 6.1]: its nominal rate; its physical format by name,
    whether its flags call it integer, and its width in bits; the volume of each control that exposes one (keys "L",
    "R", "master", or channel numbers; None where a control is absent) with the setting that control calls 0 dB
    (`unity_db`; None taken as 0 dB of its own scale); mute per control likewise; sole use; the transport. The rate is
    kept as read (a device's nominal rate is a float), never cut to a whole number. A device that exposes volume or mute
    (Device.volume, Device.mute) must read them back: nothing at all, or one channel without the other, is refused by
    `conditions`."""
    rate: Any
    physical: str
    integer: bool
    width: int
    volume_db: Dict[str, Optional[float]] = field(default_factory=dict)
    unity_db: Dict[str, Optional[float]] = field(default_factory=dict)
    muted: Dict[str, Optional[bool]] = field(default_factory=dict)
    sole_use: bool = False
    transport: str = ""

    def to_json(self) -> Dict[str, Any]:
        return {"rate": _rate_value(self.rate), "physical": self.physical, "integer": bool(self.integer),
                "width": int(self.width), "volumeDb": {k: (None if v is None else float(v))
                                                       for k, v in self.volume_db.items()},
                "unityDb": {k: (None if v is None else float(v)) for k, v in self.unity_db.items()},
                "muted": {k: (None if v is None else bool(v)) for k, v in self.muted.items()},
                "soleUse": bool(self.sole_use), "transport": _transport_key(self.transport)}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "Readback":
        return Readback(rate=_rate_value(d["rate"]), physical=d.get("physical", ""), integer=bool(d.get("integer", False)),
                        width=int(d.get("width", 0)), volume_db=dict(d.get("volumeDb", {})),
                        unity_db=dict(d.get("unityDb", {})), muted=dict(d.get("muted", {})),
                        sole_use=bool(d.get("soleUse", False)), transport=d.get("transport", ""))


@dataclass
class StreamStatus:
    """How a stream is doing [design 4.1]: frames played, the stream's underrun and overload counts, any change of the
    device's state since it was opened (in words), and whether it is playing."""
    frames_played: int = 0
    underruns: int = 0
    overloads: int = 0
    changes: List[str] = field(default_factory=list)
    playing: bool = False

    def to_json(self) -> Dict[str, Any]:
        out = {"framesPlayed": int(self.frames_played), "underruns": int(self.underruns),
               "overloads": int(self.overloads), "changes": list(self.changes), "playing": bool(self.playing)}
        # (a device stream's own, where it has them: layout faults, a feed that failed, overloads not counted)
        if getattr(self, "faults", 0):
            out["faults"] = int(self.faults)
        if getattr(self, "error", None) is not None:
            out["error"] = str(self.error)
        if getattr(self, "overloads_counted", True) is False:
            out["overloadsCounted"] = False
        if getattr(self, "stop_failed", None):
            out["stopFailed"] = str(self.stop_failed)     # (N1) a stop that could not be confirmed
        return out


# ---------------------------------------------------------------------------------------------------------------------
# The conditions of [design 6.1]

def _control_words(key: str) -> str:
    k = str(key)
    low = k.lower()
    if low in ("l", "left"):
        return "the left channel"
    if low in ("r", "right"):
        return "the right channel"
    if low in ("master", "main", "0"):
        return "the master"
    return f"channel {k}"


_MASTER_KEYS = ("master", "main", "0")


def _channel_keys(i: int) -> Tuple[str, ...]:
    # The keys a backend may use for channel i (counted from 1): its number, and left/right for the first two.
    return (str(i),) + {1: ("l", "left"), 2: ("r", "right")}.get(i, ())


def control_key(key: Any) -> str:
    """One spelling per control (the program's own): "master" for the master's ("master", "main", "0"), the channel's
    number for left and right ("l", "left" are "1"; "r", "right" are "2"), any other key as written, in lower case."""
    low = str(key).strip().lower()
    if low in _MASTER_KEYS:
        return "master"
    if low in ("l", "left"):
        return "1"
    if low in ("r", "right"):
        return "2"
    return low


def unity_of(key: Any, unity_db: Dict[Any, Any]) -> Any:
    """The setting the device calls 0 dB for this control [design 6.1], under whichever spelling of the control the
    device gave it (its own spelling first); None when it names none."""
    if unity_db.get(key) is not None:
        return unity_db.get(key)
    want = control_key(key)
    return next((u for k, u in unity_db.items() if u is not None and control_key(k) == want), None)


def _channel_words(i: int, channels: int) -> str:
    if channels == 2 and i in (1, 2):
        return "the left channel" if i == 1 else "the right channel"
    return f"channel {i}"


def _unread_controls(readings: Dict[Any, Any], channels: int, known: Optional[Dict[Any, Any]] = None) -> List[str]:
    """For a device that exposes a control (volume or mute): the controls whose reading is missing, in words. Some
    reading must come back, and once any channel reports one, every channel the signal reaches must: a channel left
    out could hide a balance setting. A device that reports the master alone has nothing missing. Beyond that, every
    control in `known` with a setting (for volume, each control that names its unity setting) is one the device has,
    and its reading must come back too: an unread master could sit at -6 dB [design 6.1]."""
    got = {str(k).strip().lower() for k, v in readings.items() if v is not None}
    if not got:
        return [""]
    out = [] if not (got - set(_MASTER_KEYS)) else [
        _channel_words(i, channels) for i in range(1, channels + 1) if not any(k in got for k in _channel_keys(i))]
    for key, setting in (known or {}).items():
        if setting is None:
            continue
        low = str(key).strip().lower()
        chan = next((i for i in range(1, channels + 1) if low in _channel_keys(i)), None)
        if low in _MASTER_KEYS:
            w = "" if got & set(_MASTER_KEYS) else "the master"
        elif chan is not None:
            w = "" if any(k in got for k in _channel_keys(chan)) else _channel_words(chan, channels)
        else:
            w = "" if low in got else _control_words(key)
        if w and w not in out:
            out.append(w)
    return out


def _unread_words(what: str, unread: List[str]) -> List[str]:
    # "" stands for "nothing at all came back" (see _unread_controls).
    return [f"the {what} of {w} could not be read back" if w else
            f"the device exposes {what} but no {what} setting could be read back" for w in unread]


def conditions(device: Device, req: OpenRequest, rb: Readback) -> List[Tuple[str, str]]:
    """Every condition of [design 6.1] that the read-back fails, as (condition, words), in that table's order; [] when
    all hold.
    The condition is one of CONDITIONS (OpenRefused's codes); the words are one plain sentence naming it."""
    failed: List[Tuple[str, str]] = []

    # 1. Rate: the device's equals the signal's (the carrier rate for DoP). Rates are printed whole, not rounded.
    #    Compared exactly as read: a device at 48000.7 Hz is not at 48 kHz, and is printed as it reads.
    want = req.device_rate
    rate = _finite(rb.rate)
    if rate is None or rate != want:
        got = _rate_words(rb.rate)
        if req.carrier == "dop":
            words = (f"The device runs at {got}, not {want} Hz, the DoP carrier rate of {int(req.rate)} Hz DSD: "
                     "the system would convert the rate and the DAC would never see DSD.")
        else:
            words = f"The device runs at {got}, not the signal's {want} Hz: the system would convert the rate."
        failed.append(("rate", words))

    # 2. Format: integer by its kind (its flags and its name, never its bit count), at least as wide as the signal.
    #    A width read back that disagrees with the format's own name is a read-back that can't be trusted.
    need = req.width_needed
    for_what = "the 24 bits DoP needs" if req.carrier == "dop" else f"the signal's {need} bits"
    named = format_width(rb.physical)
    if not rb.integer or not format_is_integer(rb.physical):
        failed.append(("format", f"The device's physical format is {rb.physical or 'not stated'}, not an integer "
                                 "format: the system would convert the codes."))
    elif named is not None and named != int(rb.width):
        failed.append(("format", f"The device's physical format reads back as {rb.physical} but {int(rb.width)} "
                                 "bits wide: the read-back disagrees with itself, so the width is not known."))
    elif int(rb.width) < need:
        failed.append(("format", f"The device's physical format is {int(rb.width)}-bit integer, narrower than "
                                 f"{for_what}: the system would shorten the words."))

    # 3. Volume at unity and nothing muted, on every channel and the master where the device exposes them. Unity is
    #    the setting the device calls 0 dB, which is not always the maximum [design 6.1]. A control the device exposes
    #    must be read back (each condition is read back after it is set), and a reading that is not a number is not
    #    unity.
    bad: List[str] = []
    chans = int(req.channels)
    if device.volume:
        bad += _unread_words("volume", _unread_controls(rb.volume_db, chans, rb.unity_db))
    for key, vol in rb.volume_db.items():
        if vol is None:
            continue
        where = _control_words(key)
        u = unity_of(key, rb.unity_db)
        v, unity = _finite(vol), (0.0 if u is None else _finite(u))
        if v is None:
            bad.append(f"the volume of {where} could not be read as a number ({vol!r})")
        elif unity is None:
            bad.append(f"the setting {where} calls 0 dB could not be read as a number ({u!r})")
        elif abs(v - unity) > VOLUME_UNITY_TOL_DB:
            if unity == 0.0:
                bad.append(f"the volume of {where} is {_text.db(v, signed=True)}, not unity (0 dB)")
            else:
                bad.append(f"the volume of {where} is set to {_text.db(v, signed=True)} where unity is "
                           f"{_text.db(unity, signed=True)}")
    if device.mute:
        bad += _unread_words("mute", _unread_controls(rb.muted, chans))
    for key, m in rb.muted.items():
        if m:
            bad.append(f"{_control_words(key)} is muted")
    if bad:
        words = "; ".join(bad)
        failed.append(("volume", words[0].upper() + words[1:] + ": the level would not be the signal's."))

    # 4. Sole use held: nothing else can be mixed in.
    if not rb.sole_use:
        asked = "" if req.sole_use else " (it was not asked for)"
        failed.append(("sole_use", f"Sole use of the device is not held{asked}: other sounds could be mixed in."))

    # 5. Transport in the allow-list, both as listed and as read back.
    seen = []
    for t in (device.transport, rb.transport):
        k = _transport_key(t)
        if k not in TRANSPORTS_ALLOWED and k not in seen:
            seen.append(k)
    if seen:
        names = " and ".join(_transport_words(k) for k in seen)
        failed.append(("transport", f"The device's transport is {names}, which is refused: a virtual or wireless "
                                    "device can change the signal it hands on."))
    return failed


def for_a_device(req: OpenRequest) -> None:
    """ValueError for a request no device takes: a test file's bits."""
    if req.carrier == "dsd-file":
        raise ValueError("a DSD stream's own bits go to a test file, not to a device")


def refuse_unless(device: Device, req: OpenRequest, rb: Readback) -> None:
    """Raise OpenRefused naming the first failed condition of [design 6.1] (its code and words), with every failure in
    `details["failed"]` as a list of {"code", "words"} (JSON-safe) and the same joined into one line in
    `details["failedWords"]` for display; return quietly when all hold."""
    failed = conditions(device, req, rb)
    if failed:
        code, words = failed[0]
        more = len(failed) - 1
        if more:
            words = words + f" ({more} more condition{'s' if more > 1 else ''} also failed.)"
        raise OpenRefused(code, words, failed=[{"code": c, "words": w} for c, w in failed],
                          failedWords="; ".join(f"{c}: {w}" for c, w in failed), device=device.id)


# ---------------------------------------------------------------------------------------------------------------------
# Feeds

@runtime_checkable
class Feed(Protocol):
    """What a stream plays: int codes in units of `bits`, `channels` wide; `length` frames, or None for endless."""
    bits: int
    channels: int
    length: Optional[int]

    def frames(self, start: int, n: int) -> np.ndarray: ...


def _check_codes(codes: np.ndarray, bits: int) -> np.ndarray:
    a = np.asarray(codes)
    if a.ndim == 1:
        a = a[:, None]
    if a.ndim != 2 or a.shape[1] < 1:
        raise ValueError(f"codes are an array [frames, channels], not of shape {np.shape(codes)}")
    if a.dtype.kind not in "iu":
        raise ValueError(f"codes are integers, not {a.dtype}: no float audio crosses the sink")
    if not 1 <= int(bits) <= 32:
        raise ValueError(f"the word length must be 1 to 32 bits, not {bits!r}")
    lo, hi = -(1 << (int(bits) - 1)), (1 << (int(bits) - 1)) - 1
    if a.size and (int(a.min()) < lo or int(a.max()) > hi):
        raise ValueError(f"codes run outside the {int(bits)}-bit range {lo} to {hi}")
    return a


class ArrayFeed:
    """A Feed over an array of codes: played once (`length` its frames) or looped (`length` None, endless)."""

    def __init__(self, codes: np.ndarray, bits: int, loop: bool = False):
        a = _check_codes(codes, bits)
        if a.shape[0] == 0:
            raise ValueError("a feed needs at least one frame")
        self.codes = np.ascontiguousarray(a, dtype=np.int32)
        self.bits = int(bits)
        self.channels = int(a.shape[1])
        self.period = int(a.shape[0])
        self.loop = bool(loop)
        self.length: Optional[int] = None if loop else self.period
        self.signal = None
        self.carrier = "pcm"

    def frames_into(self, start: int, out: np.ndarray) -> None:
        """Write frames start .. start + len(out) into `out` (int [n, channels]) without allocating."""
        start, n = int(start), int(out.shape[0])
        if start < 0:
            raise ValueError("frames start at 0 and count up")
        if not self.loop and start + n > self.period:
            raise ValueError(f"frames {start} to {start + n} run past the feed's {self.period}")
        pos, done = start % self.period, 0
        while done < n:
            take = min(self.period - pos, n - done)
            out[done:done + take] = self.codes[pos:pos + take]
            done += take
            pos = 0
        return None

    def frames(self, start: int, n: int) -> np.ndarray:
        out = np.empty((int(n), self.channels), dtype=np.int32)
        self.frames_into(start, out)
        return out


class SignalFeed:
    """A Feed over a PcmSignal: its endless play through PcmSignal.frames() (fresh dither every pass). The signal
    rides along as `signal`, so a sink that wants its ideal lines (the simulator) finds them."""

    def __init__(self, sig: Any):
        self.signal = sig
        self.bits = int(sig.spec.bits)
        self.channels = 2
        self.length: Optional[int] = None
        self.carrier = "pcm"

    def frames(self, start: int, n: int) -> np.ndarray:
        return self.signal.frames(start, n)


def array_feed(codes: np.ndarray, bits: int, loop: bool = False) -> ArrayFeed:
    """A Feed of these codes, in units of `bits`: once through, or looped without end."""
    return ArrayFeed(codes, bits, loop)


def signal_feed(sig: Any) -> Feed:
    """The Feed of a signal as sent: a PcmSignal's frames(), or a DsdStream's DoP words through
    dac.dsd.render.dop_feed (imported when first needed)."""
    model = importlib.import_module("dac.model")
    if isinstance(sig, model.PcmSignal):
        return SignalFeed(sig)
    if isinstance(sig, model.DsdStream):
        try:
            render = importlib.import_module("dac.dsd.render")
        except ModuleNotFoundError as e:
            if e.name != "dac.dsd.render":
                raise
            raise NotBuilt("DoP feeds of DSD streams are not built yet (dac.dsd.render).") from None
        return render.dop_feed(sig)
    raise ValueError(f"a signal feed is made from a PcmSignal or a DsdStream, not {type(sig).__name__}")


def to_stream(codes: np.ndarray, bits: int, stream_bits: int) -> np.ndarray:
    """Codes of word length `bits` as codes of a wider stream: shifted left by stream_bits - bits, the low bits zero
    (a 16-bit code c is c * 256 in a 24-bit stream). int32 out; ValueError for a narrower stream or codes out of
    range."""
    bits, stream_bits = int(bits), int(stream_bits)
    if not 1 <= stream_bits <= 32:
        raise ValueError(f"a stream's word length is 1 to 32 bits, not {stream_bits!r}")
    if stream_bits < bits:
        raise ValueError(f"a {stream_bits}-bit stream can't carry {bits}-bit codes without shortening them")
    a = _check_codes(codes, bits)
    out = np.left_shift(a.astype(np.int64), stream_bits - bits).astype(np.int32)
    return out.reshape(np.shape(codes)) if np.ndim(codes) == 1 else out


# ---------------------------------------------------------------------------------------------------------------------
# Feeder: a thread that keeps a ring buffer full ahead of whoever plays it

class Feeder:
    """Fills a preallocated ring buffer of int32 codes [capacity, channels] from a Feed, in a thread of its own
    [design 4.1], ahead of a consumer that takes frames with read_into(). Per chunk it allocates nothing of its own: it
    writes straight into the ring when the feed offers `frames_into`, and otherwise copies what `frames` returns.

    loop=True plays a finite feed round and round; an endless feed (length None) never ends. A non-blocking read that
    finds fewer frames than it asked for before the end fills the rest with zeros and counts an underrun. An error
    in the feed stops the thread and is kept in `error`; a blocking read raises it."""

    def __init__(self, feed: Feed, *, capacity: int = 1 << 16, chunk: int = 4096, loop: bool = False,
                 start: int = 0):
        if int(capacity) < 1 or int(chunk) < 1 or int(chunk) > int(capacity):
            raise ValueError("a feeder needs a capacity of at least one chunk, and a chunk of at least one frame")
        self.feed = feed
        self.capacity = int(capacity)
        self.chunk = int(chunk)
        self.loop = bool(loop)
        self.channels = int(feed.channels)
        self.ring = np.zeros((self.capacity, self.channels), dtype=np.int32)
        length = feed.length
        self._period = None if length is None else int(length)
        self._start = int(start)
        if self._period is None or self.loop:
            self._total: Optional[int] = None
        else:
            self._total = max(0, self._period - self._start)
        self._fill = getattr(feed, "frames_into", None)
        self._w = 0          # frames written into the ring since the start
        self._r = 0          # frames read out of it
        self._cond = threading.Condition()
        self._stop = False
        self._ended = False
        self.error: Optional[BaseException] = None
        self.underruns = 0
        self._thread: Optional[threading.Thread] = None

    # -- the producer
    def start(self) -> "Feeder":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="dac-feeder", daemon=True)
            self._thread.start()
        return self

    def _feed_pos(self, k: int) -> int:
        p = self._start + k
        if self.loop and self._period:
            p %= self._period
        return p

    def _write(self, dst: np.ndarray, k: int) -> None:
        # dst: a view of the ring; k: frames since the start. A looped finite feed may wrap inside one chunk.
        n, done = dst.shape[0], 0
        while done < n:
            p = self._feed_pos(k + done)
            take = n - done
            if self.loop and self._period:
                take = min(take, self._period - p)
            part = dst[done:done + take]
            if self._fill is not None:
                self._fill(p, part)
            else:
                part[...] = self.feed.frames(p, take)
            done += take

    def _run(self) -> None:
        try:
            while True:
                with self._cond:
                    # Any room is filled, not only a whole chunk's: a reader waiting for a full ring's worth after
                    # taking a few frames would otherwise wait on this thread, and this thread on it.
                    while not self._stop and self.capacity - (self._w - self._r) < 1:
                        self._cond.wait(0.1)
                    if self._stop:
                        return
                    w, free = self._w, self.capacity - (self._w - self._r)
                remaining = None if self._total is None else self._total - w
                k = min(self.chunk, free) if remaining is None else min(self.chunk, free, remaining)
                if k <= 0:
                    with self._cond:
                        self._ended = True
                        self._cond.notify_all()
                    return
                a = w % self.capacity
                first = min(k, self.capacity - a)
                self._write(self.ring[a:a + first], w)
                if first < k:
                    self._write(self.ring[0:k - first], w + first)
                with self._cond:
                    self._w = w + k
                    if self._total is not None and self._w >= self._total:
                        self._ended = True
                    self._cond.notify_all()
                if self._ended:
                    return
        except BaseException as e:      # kept for the consumer: the player must not die of a feed's fault
            with self._cond:
                self.error = e
                self._ended = True
                self._cond.notify_all()

    # -- the consumer
    @property
    def available(self) -> int:
        with self._cond:
            return self._w - self._r

    def state(self) -> Tuple[Optional[BaseException], bool]:
        """(the feed's error, whether every frame of the feed has been taken out), read together under the feeder's
        lock: a failure is never taken for a clean end."""
        with self._cond:
            return self.error, (self._ended and self._w == self._r and self.error is None)

    @property
    def ended(self) -> bool:
        """True when the feed has been read to its end and every frame has been taken out."""
        with self._cond:
            return self._ended and self._w == self._r

    @property
    def frames_read(self) -> int:
        return self._r

    def wait_ready(self, frames: int, timeout: Optional[float] = None) -> bool:
        """Wait until `frames` frames are ready (or the feed ended); True when they are."""
        with self._cond:
            self._cond.wait_for(lambda: self._w - self._r >= frames or self._ended or self._stop, timeout)
            return self._w - self._r >= frames or self._ended

    def read_into(self, out: np.ndarray, *, block: bool = False, timeout: Optional[float] = None) -> int:
        """Copy the next frames into `out` (int [n, channels]) and return how many came from the feed. A short read
        before the end fills the rest with zeros and counts an underrun; block=True waits for them first."""
        n = int(out.shape[0])
        with self._cond:
            if block:
                self._cond.wait_for(lambda: self._w - self._r >= n or self._ended or self._stop, timeout)
                if self.error is not None:
                    raise self.error
            r, k = self._r, min(n, self._w - self._r)
            short = k < n and not self._ended
        a = r % self.capacity
        first = min(k, self.capacity - a)
        out[:first] = self.ring[a:a + first]
        if first < k:
            out[first:k] = self.ring[0:k - first]
        if k < n:
            out[k:] = 0
        with self._cond:
            self._r = r + k
            if short:
                self.underruns += 1
            self._cond.notify_all()
        return k

    def stop(self, timeout: float = 2.0) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify_all()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout)


# ---------------------------------------------------------------------------------------------------------------------
# The abstract sink and stream

class Stream(ABC):
    """An open stream to one device [design 4.1]. close() puts the device's settings back as they were found, releases
    sole use, removes the restore record and tells the guard nothing is left to do."""

    @abstractmethod
    def readback(self) -> Readback: ...

    @abstractmethod
    def play(self, feed: Feed, loop: bool = False) -> None:
        """Start playing the feed (looped when asked); returns at once."""

    @abstractmethod
    def status(self) -> StreamStatus: ...

    @abstractmethod
    def stop(self) -> None: ...

    @abstractmethod
    def close(self) -> None: ...

    def __enter__(self) -> "Stream":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


class Sink(ABC):
    """One way of getting codes to a DAC: "simulated", "files" or "device" (the last waits for the bench trial with a
    real DAC [design 4.2])."""
    kind: str = ""

    @abstractmethod
    def list_devices(self) -> List[Device]: ...

    @abstractmethod
    def open(self, req: OpenRequest) -> Stream:
        """Open a stream as asked, or raise OpenRefused naming the condition of [design 6.1] that failed."""

    def device(self, device_id: str) -> Device:
        """The listed device with this identifier, or OpenRefused "gone" when none is listed."""
        for d in self.list_devices():
            if d.id == device_id:
                return d
        raise OpenRefused("gone", f"No device with the identifier {device_id!r} is attached.", device=device_id)
