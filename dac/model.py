"""The shared data model of the DAC measurements: signals as sent, captures, the clock fit and the grid, parts, readings,
path checks and results.

Plain dataclasses. Every one has to_json() giving a dict with camelCase keys, numbers as plain floats (ints where a
count), nothing that is not finite (it becomes None). NumPy arrays are NOT serialised by to_json: they are left out
(their lengths are given where useful), because a capture is megabytes and the app keeps arrays its own way. Series
carries lists, not arrays, and is serialised whole. SignalSpec, Line, LevelFigures, ClockFit, Standing, Reading,
PathCheck, Series and Result also have from_json.

Units: PCM codes in units of the signal's own word length; amplitudes as fractions of full scale (PCM, the peak over
2**(bits-1), see dac.levels.full_scale) or of full modulation (DSD, [SA-CD Part 2 D.2]); capture arrays in volts at the
device; time on the DAC's nominal clock in seconds. The model is the program's own [design 3]."""
from __future__ import annotations

import dataclasses
import hashlib
import importlib
import json
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import text as _text
from dac.errors import Refused

# The four words every path check ends in [design 6]. Nothing says "passed" [design 0, rule 2].
WORDS = ("confirmed", "not shown", "cannot tell", "failed")
# A figure's standing against what limits it [design 7.2 item 4, 11.2, 5.5]; the three-times rule behind them is
# [AES17 5.2.11] (see dac.standing).
STANDINGS = ("verified", "interval", "bound", "limited by the analyzer", "limited by the test signal", "not judged")
PATH_CHECKS = ("readback", "rate", "level", "word length (toggle)", "word length (sub-LSB tone)",
               "word length (dither)", "continuity", "channels", "dop", "de-emphasis", "bit for bit")
# Every PCM kind of [design 5.3] (the library's own table, with the module that makes each, is dac.signals.KINDS).
KINDS_PCM = ("sine", "zero", "pair", "polarity-burst", "polarity-two-tone", "sigmod", "ratecheck", "lowlevel-dithered",
             "known-distortion", "pilot",
             "jtest", "jtest-control", "toggle", "sublsb", "lowbits", "lowlevel-undithered", "staircase", "offset-tone",
             "slow-sweep", "peaks-between", "headroom-square", "headroom-mls", "impulse", "square", "noise", "multitone",
             "three-tone", "response")

FORMATS = ("pcm", "dsd")
DITHERS = ("tpdf", "off")
ZEROS = ("dither", "codes")
CHANNELS = ("L", "R", "LR")
BOUNDS = ("<", ">")
# PcmSignal.rounding in words, and the quantiser's rule of the same name (dac.dither.RULES) [design 5.2, Appendix B].
ROUNDING_RULES = {"floor": "floor", "nearest, ties upward": "nearest-up", "nearest, ties to even": "nearest-even",
                  "nearest, ties away from zero": "nearest-away", "toward zero": "toward-zero"}


# ---------------------------------------------------------------------------------------------------------------------
# Plain values
# ---------------------------------------------------------------------------------------------------------------------

def _plain(x: Any) -> Any:
    """x as JSON-able plain Python: numpy scalars as Python numbers, tuples as lists, non-finite floats as None,
    objects with to_json through it. Arrays are not serialised: callers leave them out before this."""
    if x is None or isinstance(x, (bool, str)):
        return x
    if isinstance(x, np.generic):
        x = x.item()
    if isinstance(x, bool):
        return x
    if isinstance(x, int):
        return int(x)
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, np.ndarray):
        raise TypeError("arrays are not serialised by to_json")
    if hasattr(x, "to_json"):
        return x.to_json()
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items() if not isinstance(v, np.ndarray)}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x if not isinstance(v, np.ndarray)]
    raise TypeError(f"not JSON-able: {type(x).__name__}")


def _f(x: Optional[float]) -> Optional[float]:
    if x is None:
        return None
    x = float(x)
    return x if math.isfinite(x) else None


class FrozenDict(dict):
    """A dict param of a SignalSpec, read-only and hashable, so the spec stays immutable and can key a cache. It is a
    dict, so it serialises as a JSON object."""
    __slots__ = ()

    def _read_only(self, *a: Any, **k: Any) -> Any:
        raise TypeError("a signal's params are read-only: make a new spec with with_(params=...)")

    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = __ior__ = _read_only

    def __hash__(self) -> int:  # type: ignore[override]
        return hash(tuple(sorted(self.items())))

    def __reduce__(self):
        return (FrozenDict, (dict(self),))


# Whole numbers up to this are written as ints in a spec, so 4 and 4.0 (JavaScript writes 4.0 as 4) are one spec.
_WHOLE_MAX = 2.0 ** 53


def _frozen_value(v: Any) -> Any:
    """A param's value made immutable and canonical: lists as tuples (so a spec read back from JSON equals the one
    written), dicts as FrozenDict, numpy scalars as Python numbers, a float of a whole value as an int (so the spec's
    key does not depend on how a number was typed). Bools stay bools; a number that is not finite is refused."""
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, np.ndarray):
        return tuple(_frozen_value(e) for e in v.tolist())
    if isinstance(v, (list, tuple)):
        return tuple(_frozen_value(e) for e in v)
    if isinstance(v, dict):
        return FrozenDict((str(k), _frozen_value(e)) for k, e in v.items())
    if isinstance(v, float):
        if not math.isfinite(v):
            raise ValueError(f"a param must be finite, not {v!r}")
        if v == int(v) and abs(v) < _WHOLE_MAX:
            return int(v)
    return v


def _params(p: Any) -> Tuple[Tuple[str, Any], ...]:
    if p is None:
        return ()
    items = list(p.items()) if isinstance(p, dict) else [tuple(e) for e in p]
    names = [str(k) for k, _ in items]
    if len(set(names)) != len(names):
        raise ValueError(f"a param is given twice: {names}")
    return tuple(sorted(((str(k), _frozen_value(v)) for k, v in items), key=lambda kv: kv[0]))


# ---------------------------------------------------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SignalSpec:
    """A signal's description [design 5.1]: the same description always makes the same codes or bits.

    `params` are kind-specific, held as (name, value) pairs sorted by name whatever order they were given in; a dict
    may be given instead. List values are held as tuples, so p() returns a tuple for them; dict values as FrozenDict;
    a float of a whole value as an int.

    Two specs are equal exactly when their keys are (and hash by it), so equality, caches and digests agree: True and
    1 are different specs, as they are in JSON."""
    kind: str
    rate: int
    bits: int = 24
    channels: str = "LR"
    level: Optional[float] = None
    freq: Optional[float] = None
    params: Tuple[Tuple[str, Any], ...] = ()
    dither: str = "tpdf"
    zero: str = "dither"
    seed: int = 1
    fmt: str = "pcm"
    profile: Optional[str] = None

    def __post_init__(self):
        if not isinstance(self.kind, str) or not self.kind:
            raise ValueError("a signal needs its kind")
        rate = int(self.rate)
        if rate != self.rate or rate <= 0:
            raise ValueError(f"the rate must be a whole number of hertz above 0, not {self.rate!r}")
        bits = int(self.bits)
        if bits != self.bits or not 1 <= bits <= 32:
            raise ValueError(f"the word length must be 1 to 32 bits, not {self.bits!r}")
        if self.channels not in CHANNELS:
            raise ValueError(f"channels is one of {CHANNELS}, not {self.channels!r}")
        if self.dither not in DITHERS:
            raise ValueError(f"dither is one of {DITHERS}, not {self.dither!r}")
        if self.zero not in ZEROS:
            raise ValueError(f"zero is one of {ZEROS}, not {self.zero!r}")
        if self.fmt not in FORMATS:
            raise ValueError(f"fmt is one of {FORMATS}, not {self.fmt!r}")
        seed = int(self.seed)
        if seed != self.seed:
            raise ValueError(f"the seed must be a whole number, not {self.seed!r}")
        for name in ("level", "freq"):
            v = getattr(self, name)
            if v is not None:
                v = float(v)
                if not math.isfinite(v):
                    raise ValueError(f"{name} must be finite")
            object.__setattr__(self, name, v)
        object.__setattr__(self, "rate", rate)
        object.__setattr__(self, "bits", bits)
        object.__setattr__(self, "seed", seed)
        object.__setattr__(self, "params", _params(self.params))
        object.__setattr__(self, "_key", None)

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, SignalSpec):
            return NotImplemented
        return self.key() == other.key()

    def __hash__(self) -> int:
        return hash(self.key())

    def p(self, name: str, default: Any = None) -> Any:
        """A param by name, or the default."""
        for k, v in self.params:
            if k == name:
                return v
        return default

    def with_(self, **changes: Any) -> "SignalSpec":
        """A copy with fields changed (dataclasses.replace); params may be given as a dict, and replace the params
        whole."""
        return dataclasses.replace(self, **changes)

    def key(self) -> str:
        """Canonical JSON with sorted keys: the spec's identity for digests and caches (worked out once)."""
        k = self.__dict__.get("_key")
        if k is None:
            k = json.dumps(self.to_json(), sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
            object.__setattr__(self, "_key", k)
        return k

    def to_json(self) -> Dict[str, Any]:
        return {"kind": self.kind, "rate": self.rate, "bits": self.bits, "channels": self.channels,
                "level": self.level, "freq": self.freq, "params": {k: _plain(v) for k, v in self.params},
                "dither": self.dither, "zero": self.zero, "seed": self.seed, "fmt": self.fmt, "profile": self.profile}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "SignalSpec":
        return SignalSpec(kind=d["kind"], rate=d["rate"], bits=d.get("bits", 24), channels=d.get("channels", "LR"),
                          level=d.get("level"), freq=d.get("freq"), params=d.get("params") or (),
                          dither=d.get("dither", "tpdf"), zero=d.get("zero", "dither"), seed=d.get("seed", 1),
                          fmt=d.get("fmt", "pcm"), profile=d.get("profile"))


def spec(kind: str, rate: int, **kw: Any) -> SignalSpec:
    """A SignalSpec with params given as a keyword dict: spec("pair", 48000, params={"name": "hf"})."""
    return SignalSpec(kind=kind, rate=rate, **kw)


@dataclass(frozen=True)
class Line:
    """One spectral line of a signal: where it is, how big, which channel, and what it is."""
    freq: float
    cycles: int
    amp: float
    phase: float
    channel: str
    role: str = "tone"
    order: int = 1

    def to_json(self) -> Dict[str, Any]:
        return {"freq": _f(self.freq), "cycles": int(self.cycles), "amp": _f(self.amp), "phase": _f(self.phase),
                "channel": self.channel, "role": self.role, "order": int(self.order)}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "Line":
        return Line(freq=float(d["freq"]), cycles=int(d["cycles"]), amp=float(d["amp"]), phase=float(d["phase"]),
                    channel=d["channel"], role=d.get("role", "tone"), order=int(d.get("order", 1)))


def _db20(x: float) -> Optional[float]:
    x = float(x)
    return 20.0 * math.log10(x) if x > 0 and math.isfinite(x) else None


@dataclass(frozen=True)
class LevelFigures:
    """The four level figures of [design 5.1], each named: the peak by formula, the largest sample and the true peak,
    each a fraction of full scale; and the RMS level against a full-scale sine, the only figure called dBFS
    [AES17 3.12.3]."""
    peak_formula: float
    largest_sample: float
    true_peak: float
    rms_dbfs: float

    def db(self) -> Dict[str, Optional[float]]:
        """The four in decibels: the peaks in dB FS peak, the RMS in dBFS. A zero peak gives None (a dash)."""
        return {"peakFormulaDb": _db20(self.peak_formula), "largestSampleDb": _db20(self.largest_sample),
                "truePeakDb": _db20(self.true_peak), "rmsDbfs": _f(self.rms_dbfs)}

    def to_json(self) -> Dict[str, Any]:
        d = {"peakFormula": _f(self.peak_formula), "largestSample": _f(self.largest_sample),
             "truePeak": _f(self.true_peak), "rmsDbfs": _f(self.rms_dbfs)}
        d["db"] = self.db()
        return d

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "LevelFigures":
        # to_json writes a figure that is not finite as None: for the RMS of silence that was -inf dBFS
        rms = d.get("rmsDbfs")
        return LevelFigures(float(d["peakFormula"]), float(d["largestSample"]), float(d["truePeak"]),
                            float("-inf") if rms is None else float(rms))


def _dither_module():
    # Imported when first needed: dac.dither is another part of the package, and importlib (not "from dac import")
    # honours a stand-in placed in sys.modules.
    return importlib.import_module("dac.dither")


@dataclass
class PcmSignal:
    """A PCM signal as sent: `period` frames that loop, `ideal` (the signal in LSBs before quantising), `codes` (pass 0
    as played), its lines and level figures. `looped` is True when nothing is added per pass (dither off), so the
    codes repeat exactly; otherwise every pass of the period gets fresh dither (frames()), so that the dither does
    not repeat within a reading [AES17 5.1.3; design 5.2]."""
    spec: SignalSpec
    period: int
    ideal: np.ndarray
    codes: np.ndarray
    lines: Tuple[Line, ...]
    figures: LevelFigures
    looped: bool
    notes: Tuple[str, ...] = ()
    rounding: str = "nearest, ties to even"
    digest: str = ""
    _passes: Dict[int, np.ndarray] = field(default_factory=dict, init=False, repr=False, compare=False)

    _KEEP_PASSES = 3      # passes kept for a feeder that reads a period in several pieces

    def _rule(self) -> str:
        return ROUNDING_RULES.get(self.rounding, self.rounding)

    def _dithered_channels(self) -> List[int]:
        # An undriven channel carrying all-zero codes (zero="codes") gets no dither in any pass; every other channel
        # does when dither is on.
        out = []
        for c, name in enumerate("LR"):
            if self.spec.zero == "codes" and name not in self.spec.channels:
                continue
            out.append(c)
        return out

    def _pass_codes(self, pass_no: int) -> np.ndarray:
        if pass_no == 0:
            return self.codes
        got = self._passes.get(pass_no)
        if got is not None:
            return got
        D = _dither_module()
        d = np.asarray(D.pass_dither(self.spec.seed, pass_no, self.period, 2), dtype=np.float64)
        q = np.asarray(D.clip_codes(D.quantise(self.ideal + d, self._rule()), self.spec.bits))
        out = np.array(self.codes, dtype=np.int32, copy=True)
        for c in self._dithered_channels():
            out[:, c] = q[:, c]
        while len(self._passes) >= self._KEEP_PASSES:
            self._passes.pop(next(iter(self._passes)))
        self._passes[pass_no] = out
        return out

    def frames(self, start: int, n: int) -> np.ndarray:
        """int32 [n, 2]: frames start .. start + n of the endless play. Looped: the codes tiled. Dithered: pass p of the
        period is quantise(ideal + dac.dither.pass_dither(seed, p, period)), fresh for every pass, pass 0 being
        `codes`. Deterministic: the same call always gives the same frames."""
        start, n = int(start), int(n)
        if start < 0 or n < 0:
            raise ValueError("frames start at 0 and count up")
        if self.period <= 0:
            raise ValueError("a signal with no period has no frames")
        out = np.empty((n, 2), dtype=np.int32)
        if n == 0:
            return out
        if self.looped:
            idx = np.arange(start, start + n, dtype=np.int64) % self.period
            out[:] = np.asarray(self.codes)[idx]
            return out
        pos, filled = start, 0
        while filled < n:
            p, off = divmod(pos, self.period)
            take = min(self.period - off, n - filled)
            out[filled:filled + take] = self._pass_codes(p)[off:off + take]
            filled += take
            pos += take
        return out

    def to_json(self) -> Dict[str, Any]:
        return {"spec": self.spec.to_json(), "period": int(self.period), "lines": [l.to_json() for l in self.lines],
                "figures": self.figures.to_json(), "looped": bool(self.looped), "notes": list(self.notes),
                "rounding": self.rounding, "digest": self.digest}


@dataclass
class DsdStream:
    """A DSD stream as sent: bits (uint8 [n, 2] of 0/1, oldest first, 1 a rising output), the lead and tail of silence
    pattern and fades, the lines after the signal-transfer correction, the modulator's counts and the stream's own
    figures [design 5.5]. A one is +1, a rising output [SA-CD Part 2 E.4]."""
    spec: SignalSpec
    profile: str
    rate: int
    bits: np.ndarray
    lead: int
    tail: int
    period: int
    lines: Tuple[Line, ...]
    counts: Dict[str, Any]
    figures: Dict[str, Any]
    digest: str = ""

    def to_json(self) -> Dict[str, Any]:
        return {"spec": self.spec.to_json(), "profile": self.profile, "rate": int(self.rate),
                "samples": int(np.shape(self.bits)[0]) if self.bits is not None else 0, "lead": int(self.lead),
                "tail": int(self.tail), "period": int(self.period), "lines": [l.to_json() for l in self.lines],
                "counts": _plain(self.counts), "figures": _plain(self.figures), "digest": self.digest}


def _digest_bytes(spec: SignalSpec, data: np.ndarray) -> np.ndarray:
    # One fixed type per kind of data, so the digest is of the values, not of how they happen to be held (the frames
    # are int32, the quantiser gives int64): DSD bits as unsigned bytes, PCM codes as little-endian int32 (every word
    # length up to 32 bits fits), anything else as little-endian float64.
    a = np.asarray(data)
    if a.dtype.kind in "biu":
        dtype = np.dtype("<u1") if spec.fmt == "dsd" else np.dtype("<i4")
        info = np.iinfo(dtype)
        if a.size and (int(a.min()) < info.min or int(a.max()) > info.max):
            raise ValueError(f"{spec.fmt} data holds values outside {dtype.name}")
    else:
        dtype = np.dtype("<f8")
    # the bytes themselves, not a copy of them: a DSD1024 stream is 98 MB a second
    return np.ascontiguousarray(a, dtype=dtype).reshape(-1).view(np.uint8)


def digest(spec: SignalSpec, data: np.ndarray) -> str:
    """"sha256:" and the hex of sha256(spec.key() + NUL + the data's bytes, C order): goes with every result
    [design 5.1]. The layout of what is hashed is the program's own.
    The bytes are of a fixed type (PCM codes int32, DSD bits uint8, little-endian), so the same codes give the same
    digest whatever integer type holds them."""
    h = hashlib.sha256()
    h.update(spec.key().encode("utf-8"))
    h.update(b"\0")
    h.update(_digest_bytes(spec, data))
    return "sha256:" + h.hexdigest()


# ---------------------------------------------------------------------------------------------------------------------
# Captures, the clock fit and the grid [design 8]
# ---------------------------------------------------------------------------------------------------------------------

@dataclass
class Capture:
    """A continuous capture on the analyzer's clock: volts at the device, the range it was read on, and what was sent."""
    fs: int
    left: np.ndarray
    right: np.ndarray
    input_range: int
    overloaded: bool
    spec: SignalSpec
    digest: str
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> Dict[str, Any]:
        return {"fs": int(self.fs), "frames": int(len(self.left)), "inputRange": int(self.input_range),
                "overloaded": bool(self.overloaded), "spec": self.spec.to_json(), "digest": self.digest,
                "meta": _plain(self.meta)}


@dataclass(frozen=True)
class ClockFit:
    """The DAC's time (seconds of its nominal clock) at capture frame k [design 8.1], the program's own two-clock model:
    t(k) = a0 + a1 (k/fs) + a2 (k/fs)^2, with a1 = 1 + ppm 1e-6 and a2 = drift_ppm_per_s 1e-6 / 2."""
    fs_capture: int
    rate: int
    a: Tuple[float, float, float]
    sigma_s: float = 0.0
    source: str = ""

    def __post_init__(self):
        a = tuple(float(x) for x in self.a)
        if len(a) != 3:
            raise ValueError("a clock fit has three coefficients")
        if not a[1] > 0:
            raise ValueError("a clock fit's rate ratio must be above 0")
        object.__setattr__(self, "a", a)

    @staticmethod
    def of(fs_capture: int, rate: int, ppm: float = 0.0, drift_ppm_per_s: float = 0.0, a0: float = 0.0,
           sigma_s: float = 0.0, source: str = "") -> "ClockFit":
        """A fit from its offset and drift."""
        return ClockFit(fs_capture, rate, (a0, 1.0 + ppm * 1e-6, drift_ppm_per_s * 1e-6 / 2.0), sigma_s, source)

    @property
    def ppm(self) -> float:
        return (self.a[1] - 1.0) * 1e6

    @property
    def drift_ppm_per_s(self) -> float:
        return self.a[2] * 2.0 * 1e6

    def dac_time(self, k) -> np.ndarray:
        """Seconds on the DAC's nominal clock at capture frame(s) k (fractional frames allowed)."""
        s = np.asarray(k, dtype=np.float64) / float(self.fs_capture)
        a0, a1, a2 = self.a
        return a0 + s * (a1 + a2 * s)

    def capture_frame(self, t) -> np.ndarray:
        """The inverse of dac_time: the fractional capture frame(s) at DAC time t, by Newton's method from the linear
        guess (the quadratic term is a few parts in a million at most, so three steps reach double precision)."""
        t = np.asarray(t, dtype=np.float64)
        a0, a1, a2 = self.a
        c = t - a0
        s = c / a1
        for _ in range(6):
            f = s * (a1 + a2 * s) - c
            fp = a1 + 2.0 * a2 * s
            step = f / fp
            s = s - step
            if np.all(np.abs(step) <= 1e-16 * np.maximum(1.0, np.abs(s))):
                break
        return s * float(self.fs_capture)

    def to_json(self) -> Dict[str, Any]:
        return {"fsCapture": int(self.fs_capture), "rate": int(self.rate), "a": [float(x) for x in self.a],
                "ppm": _f(self.ppm), "driftPpmPerS": _f(self.drift_ppm_per_s), "sigmaS": _f(self.sigma_s),
                "source": self.source}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "ClockFit":
        # sigmaS null is a dash (the fit had too few blocks to give a residual, dac.clock.fit): it reads back as NaN,
        # never as 0.0, which would be a perfect clock. A key left out takes the field's default.
        s = d.get("sigmaS", 0.0)
        return ClockFit(int(d["fsCapture"]), int(d["rate"]), tuple(d["a"]), math.nan if s is None else float(s),
                        d.get("source", ""))


@dataclass
class GridRecord:
    """A capture brought onto the DAC's grid: a whole number of the signal's periods [design 8.2]."""
    fs: int
    left: np.ndarray
    right: np.ndarray
    period: int
    periods: int
    fit: ClockFit
    start_t: float

    def to_json(self) -> Dict[str, Any]:
        return {"fs": int(self.fs), "frames": int(len(self.left)), "period": int(self.period),
                "periods": int(self.periods), "fit": self.fit.to_json(), "startT": _f(self.start_t)}


@dataclass
class LineFit:
    """A line looked for on the grid and what was found: peak volts and phase at grid sample 0."""
    line: Line
    amp_v: float
    phase: float
    may_include_mains: bool = False

    def to_json(self) -> Dict[str, Any]:
        return {"line": self.line.to_json(), "ampV": _f(self.amp_v), "phase": _f(self.phase),
                "mayIncludeMains": bool(self.may_include_mains)}


@dataclass
class Split:
    """The coherent part and the remainder [design 8.3], by channel."""
    method: str
    lines: Dict[str, List[LineFit]]
    coherent: Dict[str, np.ndarray]
    remainder: Dict[str, np.ndarray]

    def to_json(self) -> Dict[str, Any]:
        return {"method": self.method, "lines": {ch: [lf.to_json() for lf in lfs] for ch, lfs in self.lines.items()}}


@dataclass
class Part:
    """One signal played and captured, analysed onto the grid; `up` the same one range up, `again` the first range read
    again after it [design 7.2 items 2, 3]."""
    name: str
    spec: SignalSpec
    sent: Any
    capture: Capture
    grid: Optional[GridRecord] = None
    split: Optional[Split] = None
    blocks: Optional[Dict[str, Any]] = None
    up: Optional["Part"] = None
    again: Optional["Part"] = None

    def to_json(self) -> Dict[str, Any]:
        return {"name": self.name, "spec": self.spec.to_json(),
                "sent": self.sent.to_json() if hasattr(self.sent, "to_json") else None,
                "capture": self.capture.to_json(), "grid": self.grid.to_json() if self.grid else None,
                "split": self.split.to_json() if self.split else None,
                "blocks": _plain(self.blocks) if self.blocks is not None else None,
                "up": self.up.to_json() if self.up else None, "again": self.again.to_json() if self.again else None}


# ---------------------------------------------------------------------------------------------------------------------
# Results [design 11]
# ---------------------------------------------------------------------------------------------------------------------

@dataclass
class Standing:
    """A figure's standing against what limits it [design 11.2]: one of STANDINGS, with the margin, the limit's own
    figure and one plain sentence."""
    word: str
    margin_db: Optional[float] = None
    own_db: Optional[float] = None
    text: str = ""

    def __post_init__(self):
        if self.word not in STANDINGS:
            raise ValueError(f"a standing is one of {STANDINGS}, not {self.word!r}")

    def to_json(self) -> Dict[str, Any]:
        return {"word": self.word, "marginDb": _f(self.margin_db), "ownDb": _f(self.own_db), "text": self.text}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "Standing":
        return Standing(d["word"], d.get("marginDb"), d.get("ownDb"), d.get("text", ""))


@dataclass
class Reading:
    """One reading: a number, a bound ("<" or ">") or a dash (value None) with its reason [design 0, rule 2]."""
    key: str
    label: str
    value: Optional[float]
    unit: str
    channel: str = ""
    bound: Optional[str] = None
    reason: Optional[str] = None
    standing: Optional[Standing] = None
    interval: Optional[Tuple[float, float]] = None
    named: str = ""
    departures: Tuple[str, ...] = ()
    notes: Tuple[str, ...] = ()
    # what was played for it (dac.names.stimulus: the part, its public name, its level and frequency), set where the
    # procedure's result is made (dac.meas.run); None where no one part is its stimulus. Beside the figures: never read
    # by the analysis, and left out of the JSON while None, so a record kept before it reads as it was.
    stimulus: Optional[Dict[str, Any]] = field(default=None, compare=False)
    # a verified harmonic less than VECTOR_RANGE_DB over the analyzer's own (dac.standing.judged): (lo, hi), the range
    # the DAC's own harmonic lies in, the analyzer's adding to it as a vector at a phase nobody knows. A field of its
    # own, never `interval`: the standing stays "verified", and no reader takes it for an interval or a bound. Left out
    # of the JSON while None ("vectorRange"), so a record kept before it reads as it was.
    vector_range: Optional[Tuple[float, float]] = None

    def __post_init__(self):
        if self.bound is not None and self.bound not in BOUNDS:
            raise ValueError(f"a bound is '<' or '>', not {self.bound!r}")
        if self.channel not in ("", "L", "R"):
            raise ValueError(f"a reading's channel is 'L', 'R' or '', not {self.channel!r}")
        if self.value is not None:
            self.value = float(self.value)
        # [design 0, rule 2]: a dash carries its reason. Refused here, where the reading is made, not later when it is
        # printed.
        if (self.value is None or not math.isfinite(self.value)) and (not self.reason or not str(self.reason).strip()):
            raise ValueError(f"reading {self.key!r} is a dash without a reason")
        self.departures = tuple(self.departures)
        self.notes = tuple(self.notes)
        if self.interval is not None:
            self.interval = (float(self.interval[0]), float(self.interval[1]))
        if self.vector_range is not None:
            self.vector_range = (float(self.vector_range[0]), float(self.vector_range[1]))

    @property
    def is_dash(self) -> bool:
        return self.value is None or not math.isfinite(self.value)

    def words(self) -> str:
        """The reading as printed: "−104 dB", "< −120 dBc", or "— (reason)". A dash without its reason is an error."""
        if self.is_dash:
            if not self.reason or not str(self.reason).strip():
                raise ValueError(f"reading {self.key!r} is a dash without a reason")
            return _text.dash(self.reason)
        if self.bound:
            return _text.bound(self.bound, self.value, self.unit)
        return _text.num(self.value, self.unit)

    def to_json(self) -> Dict[str, Any]:
        out = {"key": self.key, "label": self.label, "value": _f(self.value), "unit": self.unit,
               "channel": self.channel, "bound": self.bound, "reason": self.reason,
               "standing": self.standing.to_json() if self.standing else None,
               "interval": [_f(self.interval[0]), _f(self.interval[1])] if self.interval else None,
               "named": self.named, "departures": list(self.departures), "notes": list(self.notes)}
        if self.stimulus is not None:
            out["stimulus"] = _plain(self.stimulus)
        if self.vector_range is not None:
            out["vectorRange"] = [_f(self.vector_range[0]), _f(self.vector_range[1])]
        return out

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "Reading":
        iv, vr = d.get("interval"), d.get("vectorRange")
        return Reading(key=d["key"], label=d.get("label", ""), value=d.get("value"), unit=d.get("unit", ""),
                       channel=d.get("channel", ""), bound=d.get("bound"), reason=d.get("reason"),
                       standing=Standing.from_json(d["standing"]) if d.get("standing") else None,
                       interval=(float("-inf") if iv[0] is None else iv[0], iv[1]) if iv else None,
                       named=d.get("named", ""), departures=tuple(d.get("departures") or ()),
                       notes=tuple(d.get("notes") or ()), stimulus=d.get("stimulus"),
                       vector_range=(float("-inf") if vr[0] is None else vr[0], vr[1]) if vr else None)


@dataclass
class PathCheck:
    """A path check [design 6], or a check on the measurement [design 10.4], ending in one of the four WORDS."""
    name: str
    word: str
    detail: str
    figures: Dict[str, Any] = field(default_factory=dict)
    # what it was made from, for a person to read (dac.names.stamp: its family and plain name, the part and its
    # stimulus, the channels, its evidence as rows); beside its figures, never read by the analysis, left out of the
    # JSON while None
    evidence: Optional[Dict[str, Any]] = field(default=None, compare=False)
    # why the word is not "confirmed", as a short stable code (dac.names.REASONS says what each means for a person),
    # and each member's own (a tone, a channel, a reading and channel: "L", "k1H3:t1|R"); beside the word, never
    # read by the analysis or by the verdict, left out of the JSON while None (a run kept before them has none)
    reason: Optional[str] = field(default=None, compare=False)
    reasons: Optional[Dict[str, str]] = field(default=None, compare=False)

    def __post_init__(self):
        if self.word not in WORDS:
            raise ValueError(f"a check ends in one of {WORDS}, not {self.word!r}")

    def to_json(self) -> Dict[str, Any]:
        out = {"name": self.name, "word": self.word, "detail": self.detail, "figures": _plain(self.figures)}
        if self.evidence is not None:
            out["evidence"] = _plain(self.evidence)
        if self.reason is not None:
            out["reason"] = self.reason
        if self.reasons:
            out["reasons"] = dict(self.reasons)
        return out

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "PathCheck":
        return PathCheck(d["name"], d["word"], d.get("detail", ""), dict(d.get("figures") or {}), evidence=d.get("evidence"),
                         reason=d.get("reason"), reasons=dict(d["reasons"]) if isinstance(d.get("reasons"), dict) else None)

    def why(self, reason: Optional[str], reasons: Optional[Dict[str, str]] = None) -> "PathCheck":
        """The same check with its reason and its members' reasons set (a confirmed check keeps none); returns it."""
        if self.word != "confirmed":
            self.reason = reason
            self.reasons = dict(reasons) if reasons else None
        return self


_WORST_FIRST = ("failed", "cannot tell", "not shown", "confirmed")


def check_why(word: str, members: Sequence[Tuple[str, str, Optional[str]]]) -> Tuple[Optional[str], Dict[str, Any]]:
    """A check's reason and its members' from what each member found: members are (member, word, reason code). Each
    member keeps every reason it was given (one code, or a list of them in the order given); the check's reason is the
    one code every member of the check's word shares, else "several". Nothing for a confirmed member."""
    each: Dict[str, List[str]] = {}
    for m, w, code in members:
        if code is None or w == "confirmed" or w not in _WORST_FIRST:
            continue
        got = each.setdefault(m, [])
        if code not in got:
            got.append(code)
    # the check's own: shared by every member whose word is the check's (a failed check: what failed)
    own = [c for m, w, c in members if c is not None and w == word] or [c for v in each.values() for c in v]
    codes = set(own)
    reason = None if not codes else next(iter(codes)) if len(codes) == 1 else "several"
    return reason, {m: v[0] if len(v) == 1 else v for m, v in each.items()}


@dataclass
class Series:
    """A trace for a graph, in lists (serialised whole)."""
    key: str
    label: str
    view: str
    x: List[float]
    y: List[Optional[float]]
    x_unit: str
    y_unit: str
    channel: str = ""
    kind: str = "line"
    log_x: bool = False
    role: str = "measured"
    # the key of the reading each point draws, None for a point that is no reading; set where the series is built
    # (dac.meas.aes17.linked) and read by the analysis to set each point from its own reading [design 8.4]. Not
    # serialised. The program's own link.
    reading_keys: Optional[List[Optional[str]]] = field(default=None, compare=False, repr=False)
    # what was played for it, as a reading's (dac.names.stimulus); None where no one part is
    stimulus: Optional[Dict[str, Any]] = field(default=None, compare=False)

    def to_json(self) -> Dict[str, Any]:
        out = {"key": self.key, "label": self.label, "view": self.view, "x": [_f(v) for v in self.x],
               "y": [_f(v) for v in self.y], "xUnit": self.x_unit, "yUnit": self.y_unit, "channel": self.channel,
               "kind": self.kind, "logX": bool(self.log_x), "role": self.role}
        if self.stimulus is not None:
            out["stimulus"] = _plain(self.stimulus)
        return out

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "Series":
        return Series(d["key"], d.get("label", ""), d.get("view", ""), list(d.get("x") or []), list(d.get("y") or []),
                      d.get("xUnit", ""), d.get("yUnit", ""), d.get("channel", ""), d.get("kind", "line"),
                      bool(d.get("logX", False)), d.get("role", "measured"), stimulus=d.get("stimulus"))


@dataclass
class Result:
    """What one procedure gives: readings, traces, checks, its additions to the record of [design 11.1] and one plain
    line."""
    procedure: str
    readings: List[Reading] = field(default_factory=list)
    series: List[Series] = field(default_factory=list)
    checks: List[PathCheck] = field(default_factory=list)
    record: Dict[str, Any] = field(default_factory=dict)
    summary: str = ""

    def reading(self, key: str, channel: str = "") -> Optional[Reading]:
        """The reading of that key on that channel. With channel "" and no reading of the key without a channel, the
        first reading of the key on any channel."""
        first = None
        for r in self.readings:
            if r.key == key:
                if r.channel == channel:
                    return r
                if first is None:
                    first = r
        return first if channel == "" else None

    def to_json(self) -> Dict[str, Any]:
        return {"procedure": self.procedure, "readings": [r.to_json() for r in self.readings],
                "series": [s.to_json() for s in self.series], "checks": [c.to_json() for c in self.checks],
                "record": _plain(self.record), "summary": self.summary}

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "Result":
        return Result(d["procedure"], [Reading.from_json(r) for r in d.get("readings") or []],
                      [Series.from_json(s) for s in d.get("series") or []],
                      [PathCheck.from_json(c) for c in d.get("checks") or []], dict(d.get("record") or {}),
                      d.get("summary", ""))


# ---------------------------------------------------------------------------------------------------------------------
# The measurement input
# ---------------------------------------------------------------------------------------------------------------------

NOT_MEASURED = "not measured in this run"


@dataclass
class MeasInput:
    """What a procedure reads: the parts by name, the settings, the analyzer's characterisation [design 7.6], L1 and
    L2 [design 9.1; AES17 6.2.1, 6.2.6], and the record of [design 11.1] so far."""
    parts: Dict[str, Part]
    settings: Dict[str, Any]
    analyzer: Optional[Dict[str, Any]] = None
    l1_dbfs: Optional[float] = None
    l2_v: Optional[float] = None
    record: Dict[str, Any] = field(default_factory=dict)

    def part(self, name: str) -> Part:
        """The part of that name; refuses (code "part_missing") when it was not measured in this run."""
        got = self.parts.get(name)
        if got is None:
            raise Refused("part_missing", f"{name}: {NOT_MEASURED}", part=name)
        return got

    def has(self, name: str) -> bool:
        return name in self.parts

    def parts_like(self, prefix: str) -> Dict[str, Part]:
        """Every part whose name starts with prefix (the vocabulary's families: "f:", "lvl:", "xt:", ...), in order."""
        return {k: v for k, v in self.parts.items() if k.startswith(prefix)}


def dash(key: str, label: str, unit: str, reason: str, channel: str = "", **kw: Any) -> Reading:
    """A dash reading with its reason [design 0, rule 2]."""
    if not reason or not str(reason).strip():
        raise ValueError("a dash needs its reason")
    return Reading(key=key, label=label, value=None, unit=unit, channel=channel, reason=reason, **kw)


def readings_words(readings: Sequence[Reading]) -> List[str]:
    """Every reading as printed, in order (raises on a dash without its reason)."""
    return [r.words() for r in readings]
