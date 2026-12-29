"""Checks on the measurement itself [design 10.4, K1 to K5 and K8; design 11.2; design 7.2 items 2 to 8].

Every procedure is `name(inp: MeasInput) -> Result` and reads only the parts it names; a part not measured gives a
dash saying so, and a part that never reached the DAC's grid gives a dash saying why (dac.meas.grid_why). Each
procedure ends in readings (a number, a "<" bound or a dash with its reason, [design 0, rule 2]) and in checks
(dac.model.PathCheck, one of the four words of [design 6]: "confirmed", "not shown", "cannot tell", "failed"; never
"passed").

- k1_analyzer (K1, [design 11.2]): the analyzer's own figure beside every headline figure of the tone parts (t0, t1,
  t6, t20, t60, t90 and the known-distortion parts), the dynamic range (t60) and the idle noise (zero): its noise from
  the shorted-input characterisation on the range and capture rate in use [design 7.6], its harmonics from the
  analyzer in loopback at the same distance under the range [design 7.2 item 4], and the three-times verdict of
  [AES17 5.2.11] through dac.standing (near the analyzer's own a harmonic is an interval, [design 11.2]). Without a
  characterisation every figure is "not judged".
- k2_ranges (K2, [design 7.2] items 2 to 8): for each harmonic of each part read on two ranges, the difference between
  ranges as a vector in dBc with its noise (dac.capture.range_difference), never called the analyzer's share;
  "limited by the analyzer" when the harmonic stands less than the three-times margin (9.54 dB [AES17 5.2.11], the
  margin that verifies it) over the larger of the difference and the analyzer in loopback; the first range read again
  (dac.capture.moved); the weaker check into an attenuator range and what the two readings can't see
  (dac.capture.second_range); below 200 Hz the reading one range up given more weight in the words. The program's own method [design 7.2]; no publication describes it.
- k3_lowpass (K3): two results of one measurement, with and without a passive low-pass ahead of the input, compared
  once the filter's own response is taken off. The low-pass between the device and the analyzer is [TI SLAA114 p. 5]'s
  remedy for out-of-band energy, and [AP 2700 pp. 34-35] describes filtering ahead of the analyzer's own circuits;
  the comparison with and without it is the program's own [design 10.4 K3]. Arithmetic only: describing the filter
  and measuring its response wait for a fixture, so both results and the response come in the record (see
  k3_lowpass).
- k4_known (K4): the known-distortion parts known:<deg>, the injected harmonic's phase stepped through a turn. A tone
  plus a harmonic of set level is the calibration signal for a distortion analyzer of [AP 2700 p. 105]; stepping the
  harmonic's phase and fitting a circle, whose centre is the combined harmonic of DAC and analyzer and whose radius
  the injected one, is the program's own [design 10.4 K4]. The tone that is no harmonic (other_hz) is the cleaner
  known answer [design 5.3].
- k5_chain (K5): THD+N, noise and dynamic range again from a chain in the time domain that shares no code with
  dac.spectra or dac.clock.coherent (time_chain): a windowed-sinc FIR band limit designed here, the second-order notch
  as a biquad matched to f0 and Q, the weighting as an FIR from its curve, RMS in time. Every figure by two procedures
  is [TI SLAA114 p. 6]'s advice (an analogue notch and meter against an FFT); the chain itself is the program's own
  [design 10.4 K5; design T9]. "confirmed" within CHAIN_AGREE_DB of the band sums, the difference printed.
- k5_split (K5, [design 8.3]): the coherent-and-remainder band sums against a Hann power average of the raw capture
  before resampling, over the same stretch of the capture; "confirmed" within SPLIT_AGREE_DB. The program's own check
  on its two-clock split.
- k8_averages (K8): each harmonic's level from a power average, less the noise in its band, against its level from
  the vector average (the period average): power and synchronous averaging as [Dunn AN-5 p. 80] describes them. A
  line only one of them shows is flagged as not what it seems; the comparison is the program's own [design 10.4 K8].

Pages of [Dunn AN-5] and [AP 2700] are the printed page numbers.
"""
from __future__ import annotations

import dataclasses
import functools
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import capture as _CP
from dac import filters as _F
from dac import model as _M
from dac import spectra as _S
from dac import standing as _ST
from dac import text as _W
from dac import thresholds as _T
from dac.capture import Characterisation
from dac.clock import coherent as _C
from dac.meas import aes17 as _A17
from dac.meas import grid_why
from dac.model import NOT_MEASURED, MeasInput, PathCheck, Reading, Result, Series

# ---------------------------------------------------------------------------------------------------------------------
# Constants of this module, each with its section of the design and its source where it has one. Shared thresholds
# live in dac.thresholds; those of aes17 are bound to its own objects (never copied).
# ---------------------------------------------------------------------------------------------------------------------

CHANNELS = ("L", "R")
LOW_HZ = _A17.LOW_HZ                         # [design 10.1; AES17 5.2.5]: every band sum here starts at 20 Hz, as
                                             # aes17's
HARMONICS_MAX = _A17.HARMONICS_MAX           # [design 8.3]: harmonics 2 to 10, as the split lists them
WEIGHTING = _A17.WEIGHTING                   # [AES17 5.2.7; design Decision 13]: the weighting of [AES17 6.4.1] and
                                             # [AES17 6.4.2]
CHAR_BAND = _A17.CHAR_BAND                   # [design 7.6]: the band the characterisation's noise figures are read in
SEEN_OVER_NOISE_DB = _A17.LINE_SEEN_OVER_NOISE_DB   # [design 11.2]: a line is seen this far over the noise in its own
                                             # bin(s); a judgement of the build, held in dac.meas.aes17
NOISE_SIDE_HZ = _A17.LINE_NOISE_SIDE_HZ      # [design 11.2]: the noise beside a line is read this far either side
NOT_ON_GRID = _A17.NOT_ON_GRID
NO_SPLIT = "the capture was not split into its coherent part and remainder"

TONE_PART = re.compile(r"^t\d+$")            # [design 7.6]: the 997 Hz parts t0, t1, t6, t20, t60, t90 (dB under
                                             # L1, [design 9.1; AES17 6.2.1])
KNOWN_PREFIX = "known:"                      # [design 7.6; design 5.3]: known:<deg>, the known-distortion signal with
                                             # its harmonic's phase
DR_PART = "t60"                              # [AES17 6.4.1]: the dynamic range is read on the -60 dB tone
IDLE_PART = "zero"                           # [AES17 6.4.2]: idle noise, digital zero ([design 5.3]: dither alone)

# K2 [design 7.2 item 2]: a difference between ranges is "seen" when it stands this many times over its own noise, as
# vectors (dac.capture's, the one figure the record uses too).
DIFF_SEEN_TIMES_NOISE = _CP.DIFF_SEEN_TIMES_NOISE
LOW_FREQ_BELOW_HZ = _CP.LOW_FREQ_BELOW_HZ    # [design 7.2 item 8]: below this the reading one range up matters more
LOW_FREQ_WORDS = ("Below 200 Hz the lower range's own second harmonic rises (2.2), so the reading one range up "
                  "carries more weight here than the first range's (7.2 item 8).")

# K3: the two results agree, once the filter's response is taken off, within this. [design 15.2] gives no value: a
# starting value of the build, the same as [design 8.6]'s tolerance between two methods (METHODS_TOL_DB), until a
# fixture is measured at the bench.
LOWPASS_AGREE_DB = 0.5

# K4: the circle needs this many phases at least (three points fix a circle); its radius agrees with the injected
# harmonic within this. [design 15.2] gives no value: a starting value of the build, [design T3]'s tolerance for a
# harmonic across clock offsets.
KNOWN_MIN_PHASES = 3
KNOWN_AGREE_DB = 0.5

# K5 [design 10.4; design T9]: the time-domain chain and the band sums agree within this; and the band sums against
# the raw capture's Hann average ([design 8.3]'s standing check). [design 15.2] gives no value: a starting value of
# the build, [design T3]'s tolerance for noise.
CHAIN_AGREE_DB = 0.1
SPLIT_AGREE_DB = 0.1
# The chain's band limit: a Kaiser-windowed sinc, this far down outside the band. On a record long enough its lower
# transition lies wholly under 20 Hz, this wide (10 to 20 Hz), so a line at 20 Hz is read whole, as the band sums read
# it. That filter takes over half a second to settle: where it, the weighting's and the notch's would leave less than
# this share of the record, the chain keeps a filter a quarter as long, its transitions CHAIN_TRANSITION_HZ wide (0 to
# 40 Hz at the bottom, so it is half-way down at 20 Hz), and what lies under 40 Hz can set the two methods apart. (Less
# record left, the two would differ by the noise alone.) The values are the program's own choice; the design method is
# Kaiser's window design (see _chain_kaiser_beta).
CHAIN_STOP_DB = 80.0
CHAIN_TRANSITION_HZ = 2.0 * LOW_HZ
CHAIN_LOW_TRANSITION_HZ = 0.5 * LOW_HZ
CHAIN_LONG_SHARE = 0.75
# said of the shorter filter, after its length
CHAIN_FLAT_FROM = (", flat only from {flat} up (the recording is too short for a filter that is flat from {lo}, so a line "
                   "under {flat} can make the two methods differ)")
CHAIN_LOW_LINES = 3        # lines under the chain's flat part taken off, at most, to see whether they alone set the two
                           # methods apart. The program's own choice
# The weighting's FIR: its curve sampled every CHAIN_WEIGHT_RES_HZ and windowed (Kaiser, this beta), so the curve is
# followed to well under a hundredth of a decibel across the band where weighted noise lies. Frequency sampling and
# both values are the program's own choice; the curve is [AES17 5.2.7]'s, through dac.filters.weighting.
CHAIN_WEIGHT_RES_HZ = 12.0
CHAIN_WEIGHT_BETA = 8.0
# The notch's impulse response is run until it has decayed under this share of its first sample (double precision).
# The program's own numerical limit.
CHAIN_NOTCH_DECAY = 1e-18
# The chain reads RMS over what is left once every filter has settled; under this share of the record it says so.
# A judgement of the build.
CHAIN_MIN_SHARE = 0.25

# K5 split: the Hann window's power beyond d bins of a line falls as d^-5 (its sidelobes fall as f^-3, 18 dB an
# octave, and its noise bandwidth is 1.5000 bins [Heinzel 2002, C.4]); HANN_TAIL bounds that share
# (2 / (5 pi^2 NBW)), the program's own integration of that fall. The band away from the tone starts where the tone's
# leakage is LEAK_UNDER_NOISE (30 dB) under the noise there, so leakage moves the comparison by under 0.005 dB: a
# judgement of the build.
HANN_TAIL = 2.0 / (5.0 * math.pi ** 2 * 1.5)
LEAK_UNDER_NOISE = 1e-3

# K8: a power average and a vector average of one harmonic agree within this (both seen); a starting value of the
# build ([design 15.2] gives none), wide enough for a line 10 dB over the noise in its lobe read from a few averages.
AVERAGES_AGREE_DB = 1.0


class _Dash(Exception):
    """A reading that can't be made, with its reason [design 0, rule 2]."""

    def __init__(self, reason: str, code: str = "unreadable"):
        super().__init__(reason)
        self.reason = reason
        self.code = code            # why, as a check records it (dac.names.REASONS)


# ---------------------------------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------------------------------

def _db10(p: float) -> float:
    return 10.0 * math.log10(p) if p > 0 else -math.inf


def _db20(a: float) -> float:
    return 20.0 * math.log10(a) if a > 0 else -math.inf


def _hz(v: float) -> str:
    return _W.num(v, "Hz", n=4)


def _db(v: Optional[float], unit: str = "dB", signed: bool = False) -> str:
    return _W.db(v, unit, signed=signed)


def _sentence(*bits: str) -> str:
    return _W.minus(" ".join(b.strip() for b in bits if b and b.strip()))


def _char(inp: MeasInput) -> Optional[Characterisation]:
    return _CP.own_figures(inp.analyzer, inp.settings)


def _dac_settings(inp: MeasInput) -> Dict[str, Any]:
    return dict((inp.settings or {}).get("dac") or {})


def _q(inp: MeasInput) -> float:
    return float(_dac_settings(inp).get("notchQ", _T.AES17_NOTCH_Q) or _T.AES17_NOTCH_Q)


def _ready(part: _M.Part) -> None:
    if part.capture.overloaded:
        raise _Dash("the analyzer's input was overloaded on this capture", "overloaded")
    if part.grid is None:
        why = grid_why(part)
        raise _Dash(f"{NOT_ON_GRID}: {why}" if why else NOT_ON_GRID, "not-on-grid")
    if part.split is None:
        why = grid_why(part)
        raise _Dash(f"{NO_SPLIT}: {why}" if why else NO_SPLIT, "no-split")


def _edge(inp: MeasInput, part: _M.Part) -> float:
    """The band's top as aes17 reads it: dac.bandEdge [AES17 4.3], within the capture's reach (0.45 of the capture
    rate, [design 2.3]) and the grid."""
    edge = float(_dac_settings(inp).get("bandEdge", _T.UPPER_BAND_EDGE_HZ) or _T.UPPER_BAND_EDGE_HZ)
    reach = _F.highpass_top(part.capture.fs)
    if part.grid is not None:
        reach = min(reach, 0.5 * part.grid.fs)
    return float(min(edge, reach))


def _tone(part: _M.Part, ch: str) -> _M.LineFit:
    """The fitted line of the strongest tone sent on channel ch."""
    _ready(part)
    fits = [lf for lf in part.split.lines.get(ch, []) if lf.line.role == "tone" and lf.line.amp > 0
            and lf.line.channel == ch]
    if not fits:
        raise _Dash(f"no tone was sent on the {ch} channel", "no-tone-sent")
    lf = max(fits, key=lambda x: x.line.amp)
    if not lf.amp_v > 0:
        raise _Dash("the tone was not found in the capture", "no-tone-found")
    return lf


def _line_at(part: _M.Part, ch: str, f: float) -> Optional[_M.LineFit]:
    for lf in part.split.lines.get(ch, []):
        if abs(lf.line.freq - f) < 1e-6 * max(1.0, f):
            return lf
    return None


def _harmonics(part: _M.Part, ch: str, f0: float, edge: float) -> Dict[int, _M.LineFit]:
    """Harmonics 2 to HARMONICS_MAX of the tone at f0 within the band, as the split fitted them."""
    out: Dict[int, _M.LineFit] = {}
    for h in range(2, HARMONICS_MAX + 1):
        if h * f0 > edge:
            break
        lf = _line_at(part, ch, h * f0)
        if lf is not None:
            out[h] = lf
    return out


def _vector(lf: _M.LineFit) -> complex:
    return complex(lf.amp_v * math.cos(lf.phase), lf.amp_v * math.sin(lf.phase))


def _bsum(part: _M.Part, ch: str, lo: float, hi: float, weight: str = "none",
          notch: Optional[_F.Notch] = None, lowpass: bool = False) -> float:
    """The band sum from lo to hi; lowpass True where the band is AES17's standard low-pass from 20 Hz to the
    band-edge, flat through both ends [AES17 5.2.5] (dac.clock.coherent.band_sum's lowpass)."""
    if hi <= lo:
        return 0.0
    return float(_C.band_sum(part.split, ch, lo, hi, fs=int(part.grid.fs), weight=weight, notch=notch,
                             lowpass=lowpass))


def _note_lowpass_block(blocks: Dict[str, Dict[str, List[int]]], name: str, part: _M.Part, ch: str) -> None:
    """Keep the block a low-pass band sum from LOW_HZ read this part's remainder with, where it is not band_sum's
    default (dac.clock.coherent.lowpass_block), for the record's "remainderBlocks" {part: {channel: [blocks]}}, so
    the run's record states the averages the reading rests on [design F4/F5 5; design 7.3]."""
    if part.split is None or part.grid is None or ch not in (part.split.remainder or {}):
        return
    nb = _C.lowpass_block(len(part.split.remainder[ch]), int(part.grid.fs), LOW_HZ)
    if nb is not None:
        got = blocks.setdefault(name, {}).setdefault(ch, [])
        if nb not in got:
            got.append(nb)


def _bin_noise_v(part: _M.Part, ch: str, f: float) -> float:
    """The noise in one record bin at f, as a peak (LineFit.amp_v's terms): the remainder's power within
    NOISE_SIDE_HZ either side, per hertz, times one bin. The program's own reading of [design 11.2]'s "noise in its
    bin"."""
    lo, hi = max(LOW_HZ, f - NOISE_SIDE_HZ), min(f + NOISE_SIDE_HZ, 0.5 * part.grid.fs)
    if hi <= lo:
        return 0.0
    _, rem = _C.band_parts(part.split, ch, lo, hi, fs=int(part.grid.fs))
    bin_hz = part.grid.fs / float(len(part.split.remainder[ch]))
    return math.sqrt(2.0 * max(rem, 0.0) / (hi - lo) * bin_hz)


def _white_hz(lo: float, hi: float, weight: str = "none", notch: Optional[_F.Notch] = None) -> float:
    """The width in Hz white noise of unit density keeps in [lo, hi] through the weighting and the notch."""
    if hi <= lo:
        return 0.0
    f = np.linspace(lo, hi, 4001)
    g = np.ones_like(f)
    if weight and weight != "none":
        g = g * _F.weighting(weight, f)
    if notch is not None:
        g = g * _F.notch_response(notch, f)
    return float(np.sum(0.5 * (g[1:] + g[:-1]) * np.diff(f)))


def _absent(key: str, label: str, unit: str, reason: str = NOT_MEASURED, channel: str = "") -> Reading:
    return _M.dash(key, label, unit, reason, channel=channel)


def _tone_parts(inp: MeasInput) -> List[Tuple[str, _M.Part]]:
    """The tone parts in the order [design 7.6] names them: t<n> by n, then known:<deg> by the degrees."""
    ts = sorted(((n, p) for n, p in inp.parts.items() if TONE_PART.match(n)), key=lambda x: int(x[0][1:]))
    return ts + _known_parts(inp)


def _known_parts(inp: MeasInput) -> List[Tuple[str, _M.Part]]:
    out = []
    for n, p in inp.parts_like(KNOWN_PREFIX).items():
        try:
            deg = float(n[len(KNOWN_PREFIX):])
        except ValueError:
            deg = float(p.spec.p("phase_deg", 0.0) or 0.0)
        out.append((deg, n, p))
    return [(n, p) for _, n, p in sorted(out, key=lambda x: x[0])]


def _worst(words: Sequence[str]) -> str:
    """The word of several: "failed" over "cannot tell" over "not shown" over "confirmed"."""
    for w in ("failed", "cannot tell", "not shown", "confirmed"):
        if w in words:
            return w
    return "cannot tell"


def recounted(res: Result, before: Sequence[PathCheck]) -> str:
    """res's summary once checks of it were given another word: where it was the count of its checks' words (_summary),
    counted again."""
    what = res.summary.split(": ")[0]
    was = dataclasses.replace(res, checks=list(before))
    return _summary(what, res) if res.summary == _summary(what, was) else res.summary


def _summary(what: str, res: Result) -> str:
    if not res.checks:
        dashes = [r for r in res.readings if r.is_dash]
        if dashes and len(dashes) == len(res.readings):
            return _sentence(f"{what}: {dashes[0].reason}.")
        return f"{what}."
    counts: Dict[str, int] = {}
    for c in res.checks:
        counts[c.word] = counts.get(c.word, 0) + 1
    parts = [f"{n} {w}" for w, n in sorted(counts.items(), key=lambda x: ("failed", "cannot tell", "not shown",
                                                                         "confirmed").index(x[0]))]
    return f"{what}: " + ", ".join(parts) + "."


# ---------------------------------------------------------------------------------------------------------------------
# The band-sum figures (THD+N, noise, dynamic range) as aes17 reads them, for K1 and K5
# ---------------------------------------------------------------------------------------------------------------------

def _thdn_bands(inp: MeasInput, part: _M.Part, ch: str) -> Dict[str, Any]:
    """THD+N's powers in V^2 from the band sums [AES17 6.3.1]: the total through the low-pass from 20 Hz to the
    band-edge [AES17 5.2.5] and the residual through the second-order notch of Q dac.notchQ [AES17 5.2.8]."""
    tone = _tone(part, ch)
    f0 = float(tone.line.freq)
    edge = _edge(inp, part)
    notch = _F.Notch(f0, _q(inp))
    total = _bsum(part, ch, LOW_HZ, edge, lowpass=True)
    if not total > 0:
        raise _Dash("nothing was read in the band", "empty-band")
    res = _bsum(part, ch, LOW_HZ, edge, notch=notch, lowpass=True)
    if not res > 0:
        raise _Dash("the residual is empty", "empty-band")
    return {"tone": tone, "f0": f0, "edge": edge, "notch": notch, "total": total, "res": res,
            "toneDbv": _db20(tone.amp_v / math.sqrt(2.0)), "fund": 0.5 * tone.amp_v ** 2}


def _l2(inp: MeasInput, part: _M.Part, ch: str) -> Tuple[float, str]:
    """L2 in volts RMS as aes17.dynamic_range takes it [design 9.1; AES17 6.2.6]: the channel's own (record
    l2VByChannel), the run's (l2_v), each put on the basis of the tone's range [design 7.2 item 7], else the tone scaled
    up by its level under L1 (the program's own fallback, said so in the words)."""
    by = (inp.record or {}).get("l2VByChannel") or {}
    try:
        own = float(by.get(ch)) if isinstance(by, dict) and by.get(ch) is not None else None
    except (TypeError, ValueError):
        own = None
    if own is not None and own > 0:
        return _A17.l2_on_range(inp, _char(inp), part, ch, own, f"L2 of the {ch} channel itself")
    if inp.l2_v is not None and inp.l2_v > 0:
        return _A17.l2_on_range(inp, _char(inp), part, "", float(inp.l2_v), "L2 of the run")
    tone = _tone(part, ch)
    lvl = part.spec.level
    down = (float(lvl) - float(inp.l1_dbfs or 0.0)) if lvl is not None else -_T.DR_DOWN_DB
    return tone.amp_v / math.sqrt(2.0) * 10.0 ** (-down / 20.0), \
        _sentence(f"L2 not measured in this run: taken as the tone's level scaled up {_db(-down)}")


# ---------------------------------------------------------------------------------------------------------------------
# K1: the analyzer's own figure beside every headline figure
# ---------------------------------------------------------------------------------------------------------------------

def _own_noise_v2(char: Optional[Characterisation], part: _M.Part, ch: str, lo: float, hi: float,
                  weight: str = "none", notch: Optional[_F.Notch] = None) -> Optional[float]:
    """The analyzer's own noise in [lo, hi] in V^2, through the weighting and notch, taken as white from its
    shorted-input figure (20 Hz to 20 kHz) on this part's range and capture rate [design 7.6]; None when not
    characterised. White, because the input's noise was found so on the unit measured [design 2.2]."""
    if char is None:
        return None
    try:
        n = char.own_noise(part.capture.input_range, part.capture.fs, ch)
    except (ValueError, KeyError):
        return None
    if n is None:
        return None
    return 10.0 ** (n / 10.0) * _white_hz(lo, hi, weight, notch) / (CHAR_BAND[1] - CHAR_BAND[0])


def _loopback(char: Optional[Characterisation], part: _M.Part, ch: str, h: int, tone_dbv: float,
              f0: float) -> Optional[Dict[str, Any]]:
    """The analyzer in loopback for harmonic h at the tone's distance under the range in use
    [design 7.2 item 4; design 7.6]."""
    if char is None:
        return None
    try:
        return char.loopback(part.capture.input_range, _CP.under_range_db(tone_dbv, part.capture.input_range), h,
                             ch, f0)
    except (ValueError, KeyError):
        return None


def _lb_db(lb: Optional[Dict[str, Any]]) -> Optional[float]:
    """The loopback figure where it is a limit on the analyzer's own: None when not known, and when held from a
    quieter tone (context only [design 2.2, 11.2])."""
    return None if lb is None or lb.get("heldNearerTop") else float(lb["dbc"])


def _range_words(part: _M.Part) -> str:
    rng = int(part.capture.input_range)
    return f"range {_W.num(rng, 'dBV', signed=rng > 0)}, captured at {_W.num(part.capture.fs / 1000.0, 'kHz')}"


def _k1_tone(inp: MeasInput, char: Optional[Characterisation], name: str, part: _M.Part,
             ch: str) -> List[Reading]:
    out: List[Reading] = []
    try:
        t = _thdn_bands(inp, part, ch)
    except _Dash as e:
        return [_M.dash(f"k1Thdn:{name}", f"THD+N of {name}", "dB", e.reason, channel=ch)]
    f0, edge, notch = t["f0"], t["edge"], t["notch"]
    band = f"band {_hz(LOW_HZ)} to {_hz(edge)}"
    where = _range_words(part)
    # THD+N: the analyzer's own noise in the band through the notch, and its loopback harmonics, against the total
    n_own = _own_noise_v2(char, part, ch, LOW_HZ, edge, notch=notch)
    # [AES17 5.2.11, Table 2]: every harmonic of the analyzer's own in the band counts, beyond the tenth too
    # ([design 2.2]); one with no loopback figure that limits it (none, or one held from a quieter tone) leaves its own
    # only partly known: never verified, and no bound on the DAC's (harmonics_known; the program's own rule); those
    # above the orders characterised are taken as negligible and said in a note (aes17.own_harm_needed [design 2.2,
    # 7.6])
    own_thdn = own_harm = own_lvl = own_harm_lvl = None
    known = True
    beyond: List[int] = []
    if n_own is not None:
        hp = 0.0
        for h in range(2, int(edge // f0) + 2):
            if h * f0 > edge:
                break
            d = _lb_db(_loopback(char, part, ch, h, t["toneDbv"], f0))
            if d is None:
                if _A17.own_harm_needed(h):
                    known = False
                else:
                    beyond.append(h)
                continue
            hp += t["fund"] * 10.0 ** (d / 10.0) * float(_F.notch_response(notch, np.array([h * f0]))[0])
        own_thdn = _db10((n_own + hp) / t["total"])
        own_lvl = _db10(n_own + hp)
        # [design 11.2]: the analyzer's harmonics add to the DAC's as vectors and may cancel them
        own_harm = _db10(hp / t["total"]) if hp > 0 else None
        own_harm_lvl = _db10(hp) if hp > 0 else None
    r = Reading(key=f"k1Thdn:{name}", label=f"THD+N of {name}", value=_db10(t["res"] / t["total"]), unit="dB",
                channel=ch, notes=(band, "unweighted", "detector RMS", notch.describe(),
                                   "dB re the total signal read through the same low-pass", where,
                                   _own_words("THD+N", own_thdn, "dB"), *_A17.beyond_char_note(beyond)))
    out.append(_ST.judged(r, own_thdn, kind="noise", coherent_db=own_harm, harmonics_known=known))
    # the residual's own level: the same residual, judged against the same (the analyzer's noise and its harmonics in
    # band through the notch) as a level in dBV [AES17 5.2.11; design 11.2]
    rn = Reading(key=f"k1Noise:{name}", label=f"Residual's level of {name}", value=_db10(t["res"]), unit="dBV",
                 channel=ch, notes=(band, "unweighted", "detector RMS", notch.describe(), "dB re 1 V", where,
                                    _own_words("noise and harmonics", own_lvl, "dBV"), *_A17.beyond_char_note(beyond)))
    out.append(_ST.judged(rn, own_lvl, kind="noise", coherent_db=own_harm_lvl, harmonics_known=known))
    # each harmonic against the analyzer in loopback at the same distance under the range, as vectors
    bin_hz = part.grid.fs / float(len(part.split.remainder[ch]))
    for h, lf in _harmonics(part, ch, f0, edge).items():
        key, label = f"k1H{h}:{name}", f"Harmonic {h} of {name}"
        fh = h * f0
        floor_v = _bin_noise_v(part, ch, fh) * 10.0 ** (SEEN_OVER_NOISE_DB / 20.0)
        notes = [f"{_hz(fh)}, the fitted line in its own bin ({_W.num(bin_hz, 'Hz')} wide)", "dBc re the fundamental's "
                 "line", where]
        lb = _loopback(char, part, ch, h, t["toneDbv"], f0)
        if lb is not None:
            lb_note = _sentence(f"analyzer in loopback {_db(lb['dbc'], 'dBc')} ± {_db(lb['tolDb'])} "
                                f"({'the unit' if lb['tolFrom'] == 'unit' else 'starting value'})"
                                + (":" if lb["words"] and lb["heldFromDb"] is None else ""), lb["words"])
        else:
            lb_note = "the analyzer in loopback is not known at this distance under the range"
        # a figure held from a quieter tone is shown, never judged against [design 2.2, 11.2]
        held = lb if lb is not None and lb.get("heldNearerTop") else None
        if lf.amp_v <= floor_v or not floor_v > 0 and not lf.amp_v > 0:
            if not floor_v > 0:
                out.append(_M.dash(key, label, "dBc", "the harmonic was not found in the capture", channel=ch))
                continue
            out.append(_k1_under_noise(key, label, ch, floor_v / t["tone"].amp_v, lb, notes + [lb_note]))
            continue
        val = _db20(lf.amp_v / t["tone"].amp_v)
        notes.append(lb_note)
        if lf.may_include_mains:
            notes.append("may include mains (8.3)")
        rh = _ST.judged(Reading(key=key, label=label, value=val, unit="dBc", channel=ch, notes=tuple(notes)),
                        _lb_db(lb), kind="harmonic", ranged=_CP.measured_at_level(lb))
        rh = _A17.with_held(rh, held)
        if lb is not None and _ST.limited_by_analyzer(val, None, lb["dbc"]):
            rh = dataclasses.replace(rh, notes=rh.notes + ("limited by the analyzer (7.2 item 4)",))
        out.append(rh)
    return out


def _k1_under_noise(key: str, label: str, ch: str, floor: float, lb: Optional[Dict[str, Any]],
                    notes: List[str]) -> Reading:
    """A harmonic no larger than the noise in its bin: the bound at the sum of the floor and the analyzer in loopback
    [design 11.2], the endpoint shared with K2, AES17's harmonics and the DSD harmonics (aes17.under_noise_bound)."""
    return _A17.under_noise_bound(key, label, ch, floor, _lb_db(lb), notes, SEEN_OVER_NOISE_DB,
                                  held=lb if lb is not None and lb.get("heldNearerTop") else None)


def _own_words(what: str, own: Optional[float], unit: str) -> str:
    if own is None:
        return f"the analyzer's own {what} is not known here"
    return _sentence(f"the analyzer's own {what}: {_db(own, unit)}")


def _k1_dr(inp: MeasInput, char: Optional[Characterisation], part: _M.Part, ch: str) -> Reading:
    key, label, unit = "k1DynamicRange", "Dynamic range", "dB CCIR-RMS"
    try:
        tone = _tone(part, ch)
        edge = _edge(inp, part)
        notch = _F.Notch(float(tone.line.freq), _q(inp))
        p = _bsum(part, ch, LOW_HZ, edge, weight=WEIGHTING, notch=notch, lowpass=True)
        if not p > 0:
            raise _Dash("nothing was read under the tone", "empty-band")
        l2, l2_words = _l2(inp, part, ch)
    except _Dash as e:
        return _M.dash(key, label, unit, e.reason, channel=ch)
    own, own_notes = _A17.own_under_tone(_A17._Ctx(inp), part, ch, edge, l2, WEIGHTING, notch)
    r = Reading(key=key, label=label, value=_db20(l2) - _db10(p), unit=unit, channel=ch,
                notes=(f"band {_hz(LOW_HZ)} to {_hz(edge)}", "CCIR-RMS weighting", "detector RMS", notch.describe(),
                       f"dB re L2 ({_W.num(l2, 'V')})", l2_words, _range_words(part),
                       _own_words("dynamic range", own["own_db"], "dB"), *own_notes))
    return _ST.judged(r, **own)


def _k1_idle(inp: MeasInput, char: Optional[Characterisation], part: _M.Part, ch: str) -> Reading:
    key, label, unit = "k1IdleNoise", "Idle channel noise", "dBV CCIR-RMS"
    try:
        _ready(part)
        edge = _edge(inp, part)
        p = _bsum(part, ch, LOW_HZ, edge, weight=WEIGHTING, lowpass=True)
        if not p > 0:
            raise _Dash("nothing was read in the band", "empty-band")
    except _Dash as e:
        return _M.dash(key, label, unit, e.reason, channel=ch)
    own = _own_noise_v2(char, part, ch, LOW_HZ, edge, weight=WEIGHTING)
    own_db = None if own is None else _db10(own)
    r = Reading(key=key, label=label, value=_db10(p), unit=unit, channel=ch,
                notes=(f"band {_hz(LOW_HZ)} to {_hz(edge)}", "CCIR-RMS weighting", "detector RMS", "dB re 1 V",
                       _range_words(part), _own_words("noise", own_db, "dBV")))
    return _ST.judged(r, own_db, kind="noise")


# a figure's standing as the analyzer's own margin counts it, and the reason it gives for it
K1_STANDING_WORDS = {"not judged": "not judged", "limited by the analyzer": "limited by the analyzer",
                     "limited by the test signal": "limited by the test signal", "bound": "a bound",
                     "interval": "between two ends"}
K1_REASON = {"not judged": "no-own-figure", "limited by the analyzer": "analyzer-limited",
             "limited by the test signal": "signal-limited", "bound": "bound", "interval": "near-analyzer"}


def k1_analyzer(inp: MeasInput) -> Result:
    """K1 [design 10.4; design 11.2]: the analyzer's own figure beside every headline figure of the parts, with the
    three-times verdict of [AES17 5.2.11] through dac.standing.

    Read: the tone parts t<n> and known:<deg> (THD+N, [AES17 6.3.1]; the residual's level; each harmonic in band), t60
    (the dynamic range, [AES17 6.4.1]: CCIR-RMS weighted through the notch, re L2) and zero (idle noise,
    [AES17 6.4.2], CCIR-RMS). The analyzer's own: its noise from the shorted-input characterisation on the range and
    capture rate in use [design 7.6] (taken as white across the band and through the same weighting and notch), its
    harmonics from the analyzer in loopback at the same distance under the range [design 7.2 item 4]. A harmonic near
    the analyzer's own is an interval: the truth lies between the difference and the sum of the two [design 11.2]; no
    larger than the analyzer's own, a "<" bound at the sum, never at the analyzer's figure alone. A harmonic under the
    noise in its bin is a "<" bound at the sum of that noise and the analyzer in loopback (the two may cancel),
    standing "bound"; it is never "verified", so the check can't be "confirmed" with one. Without a characterisation
    (MeasInput.analyzer None) every figure is "not judged"."""
    res = Result(procedure="checks.k1_analyzer")
    char = _char(inp)
    tones = _tone_parts(inp)
    found = False
    blocks: Dict[str, Dict[str, List[int]]] = {}

    def read(name: str, part: _M.Part, ch: str, got: List[Reading]) -> None:
        res.readings.extend(got)
        if any(not r.is_dash for r in got):
            _note_lowpass_block(blocks, name, part, ch)

    for name, part in tones:
        found = True
        for ch in CHANNELS:
            if ch not in part.spec.channels:
                continue
            read(name, part, ch, _k1_tone(inp, char, name, part, ch))
    if inp.has(DR_PART):
        found = True
        part = inp.part(DR_PART)
        for ch in CHANNELS:
            if ch in part.spec.channels:
                read(DR_PART, part, ch, [_k1_dr(inp, char, part, ch)])
    if inp.has(IDLE_PART):
        found = True
        part = inp.part(IDLE_PART)
        for ch in CHANNELS:
            read(IDLE_PART, part, ch, [_k1_idle(inp, char, part, ch)])
    if blocks:
        res.record["remainderBlocks"] = blocks
    if not found:
        res.readings = [_absent("k1Thdn", "THD+N beside the analyzer's own", "dB", channel=c) for c in CHANNELS]
        res.summary = f"The analyzer's own figure beside each result: {NOT_MEASURED}."
        return res
    judged = [r for r in res.readings if not r.is_dash and r.standing is not None]
    words = [r.standing.word for r in judged]
    members = []
    if char is None:
        word, detail = "cannot tell", ("The analyzer's own figures are not known (it has not been characterised, "
                                       "7.6), so no figure is judged against them.")
        reason = "no-characterisation"
        members = [(f"{r.key}|{r.channel}", "cannot tell", reason) for r in judged]
    elif not judged:
        word, detail = "cannot tell", "No figure was read to judge against the analyzer's own."
        reason = "no-figure"
    elif all(w == "verified" for w in words):
        word, detail = "confirmed", (f"Every figure stands {_db(_T.THREE_TIMES_DB)} or more clear of the analyzer's "
                                     f"own: verified by the three-times rule (AES17 5.2.11).")
        reason = None
    else:
        # the figures that fall short are the check's rows (its figures' standings): the sentence counts them, by
        # standing, never lists them
        near = [r for r in judged if r.standing.word != "verified"]
        counts: Dict[str, int] = {}
        for r in near:
            counts[r.standing.word] = counts.get(r.standing.word, 0) + 1
        said = ", ".join(f"{n} {K1_STANDING_WORDS.get(w, w)}" for w, n in sorted(counts.items(), key=lambda t: -t[1]))
        word, detail = "cannot tell", _sentence(f"Of {len(judged)} figures beside the analyzer's own, {len(judged) - len(near)} "
                                                f"verified; {said}.")
        members = [(f"{r.key}|{r.channel}", "cannot tell", K1_REASON.get(r.standing.word, "no-own-figure")) for r in near]
        reason = None
    # each figure's standing as its word, and in the words its cell has (a verified harmonic's range included), for
    # the check's evidence
    pc = PathCheck("K1 the analyzer's own figure", word, detail,
                   {"standings": {f"{r.key}|{r.channel}": r.standing.word for r in judged},
                    "standingWords": {f"{r.key}|{r.channel}": _ST.standing_words(r.to_json()) for r in judged}})
    res.checks.append(pc.why(*_M.check_why(word, members)) if members else pc.why(reason))
    res.summary = _summary("The analyzer's own figure beside each result", res)
    return res


# ---------------------------------------------------------------------------------------------------------------------
# K2: two ranges [design 7.2 items 2 to 8]. The program's own method; no publication describes it.
# ---------------------------------------------------------------------------------------------------------------------

def _k2_part(inp: MeasInput, char: Optional[Characterisation], name: str, part: _M.Part,
             res: Result) -> PathCheck:
    """[design 7.2]'s check on one part read on two ranges; readings appended to res, the part's check returned."""
    rng = int(part.capture.input_range)
    second = _CP.second_range(rng, char)
    figures: Dict[str, Any] = {"range": rng, "second": second, "channels": {}}
    words_all: List[str] = []
    members: List[Tuple[str, str, Optional[str]]] = []          # (channel, word, reason) for the check's reasons
    detail: List[str] = []
    if part.up is not None:
        figures["upRange"] = int(part.up.capture.input_range)
    common_notes = [n for n in (second.get("words"), second.get("limit")) if n]
    low_freq = False
    for ch in CHANNELS:
        if ch not in part.spec.channels:
            continue
        row: Dict[str, Any] = {"harmonics": {}}
        figures["channels"][ch] = row
        try:
            tone = _tone(part, ch)
        except _Dash as e:
            res.readings.append(_M.dash(f"k2Diff:{name}", f"Difference between ranges, {name}", "dBc", e.reason,
                                        channel=ch))
            words_all.append("cannot tell")
            members.append((ch, "cannot tell", e.code))
            continue
        f0 = float(tone.line.freq)
        edge = _edge(inp, part)
        tone_dbv = _db20(tone.amp_v / math.sqrt(2.0))
        notes = list(common_notes)
        if f0 < LOW_FREQ_BELOW_HZ:
            notes.append(LOW_FREQ_WORDS)
            low_freq = True
        # [design 7.2 item 3]: the first range read again
        moved = None
        if part.again is not None:
            try:
                moved = _k2_moved(part, part.again, ch, f0, edge)
            except _Dash as e:
                res.readings.append(_M.dash(f"k2Again:{name}", f"First range read again, {name}", "dB", e.reason,
                                            channel=ch))
            if moved is not None:
                row["moved"] = moved
                notes.append(moved["words"])
                res.readings.append(Reading(key=f"k2Again:{name}", label=f"First range read again, {name}",
                                            value=moved["levelDb"], unit="dB", channel=ch,
                                            notes=(moved["words"], f"the tone's level read again less the first, "
                                                   f"tolerance {_db(moved['levelTolDb'])} (7.2 item 3)")))
        if part.up is None:
            res.readings.append(_M.dash(f"k2Diff:{name}", f"Difference between ranges, {name}", "dBc",
                                        "the part was not read one range up", channel=ch))
            words_all.append("cannot tell")
            members.append((ch, "cannot tell", "not-read-up"))
            detail.append(f"{ch}: not read one range up.")
            continue
        try:
            tone_up = _tone(part.up, ch)
        except _Dash as e:
            res.readings.append(_M.dash(f"k2Diff:{name}", f"Difference between ranges, {name}", "dBc",
                                        f"one range up: {e.reason}", channel=ch))
            words_all.append("cannot tell")
            members.append((ch, "cannot tell", e.code))
            continue
        harm = _harmonics(part, ch, f0, edge)
        harm_up = _harmonics(part.up, ch, float(tone_up.line.freq), _edge(inp, part.up))
        seen_any, limited_any, no_lb = False, [], []
        xs, ys = [], []
        for h, lf in harm.items():
            if h not in harm_up:
                continue
            fh = h * f0
            n_lo, n_up = _bin_noise_v(part, ch, fh), _bin_noise_v(part.up, ch, fh)
            d = _CP.range_difference(_vector(lf), _vector(harm_up[h]), n_lo, n_up, _vector(tone), _vector(tone_up), h)
            lb = _loopback(char, part, ch, h, tone_dbv, f0)
            harm_dbc = _db20(lf.amp_v / tone.amp_v)
            printed, seen = _CP.difference_as_printed(d)
            h_seen = lf.amp_v > n_lo * 10.0 ** (SEEN_OVER_NOISE_DB / 20.0)
            entry = {"difference": d, "loopback": lb, "dbc": harm_dbc, "seen": h_seen, "differs": seen}
            row["harmonics"][str(h)] = entry
            dnotes = [f"{_hz(fh)}; as vectors, each capture's harmonic referred to its own fundamental",
                      _sentence(f"its noise {_db(d['noiseDbc'], 'dBc')}; first range {_db(d['lowDbc'], 'dBc')}, "
                                f"one range up {_db(d['upDbc'], 'dBc')}"),
                      "the difference between ranges, not the analyzer's share: near the top of a range the lower "
                      "range's own term can be three to four times it (7.2 item 2)"]
            if lb is not None:
                dnotes.append(_sentence(f"analyzer in loopback {_db(lb['dbc'], 'dBc')} ± {_db(lb['tolDb'])} "
                                        f"({'the unit' if lb['tolFrom'] == 'unit' else 'starting value'})"
                                        + (":" if lb["words"] and lb["heldFromDb"] is None else ""), lb["words"]))
            else:
                dnotes.append("the analyzer in loopback is not known at this distance under the range")
            key, label = f"k2Diff:h{h}:{name}", f"Harmonic {h} of {name}, difference between ranges"
            if seen:
                r = Reading(key=key, label=label, value=d["dbc"], unit="dBc", channel=ch,
                            notes=tuple(dnotes + [f"phase {_W.num(d['phaseDeg'], '°')}"] + notes))
            elif printed is not None:
                r = Reading(key=key, label=label, value=printed, unit="dBc", channel=ch, bound="<",
                            notes=tuple(dnotes + [f"under {_W.num(DIFF_SEEN_TIMES_NOISE)} times its noise: the "
                                                  "same on both ranges within the noise"] + notes))
            else:
                r = _M.dash(key, label, "dBc", "the two readings are identical and carry no noise to bound them by",
                            channel=ch, notes=tuple(dnotes + notes))
            res.readings.append(r)
            xs.append(float(h))
            ys.append(d["dbc"] if math.isfinite(d["dbc"]) else None)
            # [design 7.2 item 4]: limited by the analyzer, against the larger of the difference and the loopback
            hkey, hlabel = f"k2Harmonic:h{h}:{name}", f"Harmonic {h} of {name}, first range"
            if not h_seen:
                # [design 11.2]: the floor and the analyzer in loopback summed as amplitudes, never the floor alone
                floor = n_lo * 10.0 ** (SEEN_OVER_NOISE_DB / 20.0) / tone.amp_v
                res.readings.append(
                    _A17.under_noise_bound(hkey, hlabel, ch, floor, _lb_db(lb), (), SEEN_OVER_NOISE_DB,
                                           held=lb if lb is not None and lb.get("heldNearerTop") else None)
                    if floor > 0 and math.isfinite(floor)
                    else _M.dash(hkey, hlabel, "dBc", "the harmonic was not found in the capture", channel=ch))
                entry["limitedByAnalyzer"] = "not judged"      # not seen over its noise: a bound, never judged
                continue
            seen_any = True
            # [design 7.2 item 4] judges the harmonic against the difference as printed: when the difference is under
            # its noise, only its "<" bound is known, and the raw figure (lost in the noise) proves nothing
            diff_db = printed
            diff_words = ("the difference between ranges" if seen
                          else "the bound on the difference between ranges (under its noise)")
            lb_db = _lb_db(lb)                  # one held from a quieter tone clears nothing [design 2.2, 11.2]
            # a held figure still counts toward "limited": the analyzer's own here is at least it [design 2.2, 11.2]
            lim_db = float(lb["dbc"]) if lb is not None else None
            known = [v for v in (diff_db, lim_db) if v is not None]
            hr = Reading(key=hkey, label=hlabel, value=harm_dbc, unit="dBc", channel=ch, notes=tuple(notes))
            limited = _CP.limited_on_two_ranges(harm_dbc, d, lb)
            entry["limitedByAnalyzer"] = limited                # the run's record takes this answer, and no other
            if limited:
                top = max(known)
                which = (diff_words if diff_db is not None and top == diff_db
                         else f"the analyzer in loopback, {_A17.held_why(lb)}" if lb_db is None
                         else "the analyzer in loopback")
                limited_any.append(h)
                # (the larger of the two only where both are known)
                larger = ", the larger of the difference and the analyzer in loopback" if len(known) == 2 else ""
                held = f"{_db(top, 'dBc')} ({which}{larger})"
                # a harmonic at or under that figure is level with it or below it, never "Only -3 dB over" it
                # (dac.standing._near)
                near, tail = _ST._near(harm_dbc - top, held, "below")
                hr = dataclasses.replace(hr, standing=_M.Standing(
                    "limited by the analyzer", harm_dbc - top, top,
                    _sentence(f"Only {_ST.shown_margin(harm_dbc - top)} over {held}: {tail}." if near.startswith("Only")
                              else f"{near}, {tail}.")))
            elif limited is False:
                hr = dataclasses.replace(hr, notes=hr.notes + (_sentence(
                    f"{_ST.shown_margin(harm_dbc - max(known))} over the larger of {diff_words} and the "
                    f"analyzer in loopback: not limited by the analyzer (7.2 item 4)"),))
            else:
                # [design 7.2 items 2 and 4, 2.2]: the difference between ranges is not the analyzer's share, so
                # without the analyzer in loopback at this level (or with one held from a quieter tone) nothing clears
                no_lb.append(h)
                why = (_A17.held_why(lb) if lb is not None and lb.get("heldNearerTop")
                       else "not known at this distance under the range")
                over = (f"{_db(harm_dbc - diff_db)} over {diff_words}, but the analyzer in loopback is {why}"
                        if diff_db is not None else f"the analyzer in loopback is {why}")
                hr = dataclasses.replace(hr, notes=hr.notes + (_sentence(
                    f"{over}: the difference between ranges is not the analyzer's share, so whether the analyzer "
                    f"limits it is not shown"),))       # [design 7.2 items 2 and 4]
            res.readings.append(hr)
        if xs:
            res.series.append(_A17.linked(Series(key=f"k2Diff:{name}:{ch}", label=f"Difference between ranges, {name}",
                                                 view="checks", x=xs, y=ys, x_unit="harmonic", y_unit="dBc",
                                                 channel=ch, kind="stem"),
                                          [f"k2Diff:h{int(h)}:{name}" for h in xs]))
        if moved is not None and moved["moved"]:
            words_all.append("cannot tell")
            members.append((ch, "cannot tell", "moved"))
            detail.append(_sentence(f"{ch}: {moved['words']}"))
        if limited_any:
            words_all.append("cannot tell")
            members.append((ch, "cannot tell", "analyzer-limited"))
            detail.append(f"{ch}: harmonic {', '.join(str(h) for h in limited_any)} limited by the analyzer.")
        elif no_lb:
            words_all.append("cannot tell")
            members.append((ch, "cannot tell", "no-loopback"))
            detail.append(f"{ch}: the analyzer in loopback is not known at this level for harmonic "
                          f"{', '.join(str(h) for h in no_lb)}, and the difference between ranges alone is not the "
                          f"analyzer's share, so nothing clears it.")     # [design 7.2 items 2 and 4]
        elif seen_any:
            words_all.append("confirmed")
            detail.append(f"{ch}: every harmonic seen stands the three-times margin of {_db(_T.THREE_TIMES_DB)} or "
                          f"more over the difference between ranges (over its bound, where it is under its noise) and "
                          f"the analyzer in loopback.")
        else:
            words_all.append("not shown")
            members.append((ch, "not shown", "under-noise"))
            detail.append(f"{ch}: no harmonic stood over the noise, so nothing was shown either way.")
    if low_freq:
        detail.append(LOW_FREQ_WORDS)
    word = _worst(words_all) if words_all else "cannot tell"
    if second.get("words"):
        detail.append(second["words"])
    if second.get("limit"):
        detail.append(second["limit"])
    pc = PathCheck(f"K2 two ranges ({name})", word, _sentence(" ".join(detail)), figures)
    return pc.why(*_M.check_why(word, members)) if members else pc.why("no-figure")


def _k2_moved(part: _M.Part, again: _M.Part, ch: str, f0: float, edge: float) -> Optional[Dict[str, Any]]:
    """dac.capture.moved for one channel: the tone's level and each harmonic both readings have."""
    a_tone, b_tone = _tone(part, ch), _tone(again, ch)
    ha, hb = _harmonics(part, ch, f0, edge), _harmonics(again, ch, float(b_tone.line.freq), edge)
    common = [h for h in ha if h in hb]
    a = {"level_db": _db20(a_tone.amp_v / math.sqrt(2.0)), "fundamental": _vector(a_tone),
         "harmonics": {h: _vector(ha[h]) for h in common},
         "noise_v": {h: _bin_noise_v(part, ch, h * f0) for h in common}}
    b = {"level_db": _db20(b_tone.amp_v / math.sqrt(2.0)), "fundamental": _vector(b_tone),
         "harmonics": {h: _vector(hb[h]) for h in common},
         "noise_v": {h: _bin_noise_v(again, ch, h * f0) for h in common}}
    return _CP.moved(a, b)


def k2_ranges(inp: MeasInput) -> Result:
    """K2 [design 10.4; design 7.2 items 2 to 8]: is the analyzer making the distortion? For every part read on two
    ranges (a Part with `up`, and `again` when the first range was read again). The program's own method:

    - each harmonic's difference between ranges, as a vector in dBc with its noise (dac.capture.range_difference: each
      capture's harmonic referred to its own fundamental), printed as "difference between ranges" and never as the
      analyzer's share; a difference under DIFF_SEEN_TIMES_NOISE times its noise is a "<" bound, the harmonic the same
      on both ranges within the noise;
    - beside it the analyzer in loopback at the same distance under the range, with its tolerance
      (Characterisation.loopback); a harmonic is "limited by the analyzer" (its standing) when it stands less than
      the three-times margin (THREE_TIMES_DB [AES17 5.2.11], the margin a harmonic is verified by) over the larger of
      the two, the difference taken as printed (its "<" bound when it is under its noise);
    - the first range read again (dac.capture.moved): when it differs, the DAC moved between captures and the
      difference between ranges means less, and the words say so;
    - where the range above is an attenuator range the check is weaker, and what the two readings can't see is printed
      as a limit (dac.capture.second_range);
    - below 200 Hz the reading one range up carries more weight, and the words (each reading's and the check's)
      say so.

    The check per part: "confirmed" when every harmonic seen stands clear of both, "cannot tell" when one is limited by
    the analyzer, when the DAC moved, or when a harmonic seen has no loopback figure that applies at its level (none,
    or one held from a quieter tone): the difference alone is not the analyzer's share [design 7.2 items 2 and 4],
    so it clears nothing; "not shown" when no harmonic stood over the noise."""
    res = Result(procedure="checks.k2_ranges")
    char = _char(inp)
    parts = [(n, p) for n, p in inp.parts.items() if p.up is not None or p.again is not None]
    if not parts:
        res.readings = [_absent("k2Diff", "Difference between ranges", "dBc",
                                "no part was read on two ranges in this run", channel=c) for c in CHANNELS]
        res.summary = "Two ranges: no part was read on two ranges in this run."
        return res
    for name, part in parts:
        res.checks.append(_k2_part(inp, char, name, part, res))
    res.record["twoRanges"] = {c.name: c.figures for c in res.checks}
    res.summary = _summary("Two ranges", res)
    return res


# ---------------------------------------------------------------------------------------------------------------------
# K3: with and without a passive low-pass (the arithmetic). The low-pass is [TI SLAA114 p. 5]'s remedy; the
# comparison and the correction for the filter's response are the program's own [design 10.4 K3].
# ---------------------------------------------------------------------------------------------------------------------

LEVEL_UNITS = ("dBV", "dBu", "dBFS", "dBV CCIR-RMS")
RATIO_UNITS = ("dB", "dBc", "dB CCIR-RMS")


def _response(raw: Any) -> Tuple[np.ndarray, np.ndarray]:
    """The filter's response as (Hz, dB), rising in frequency: a dict {"<Hz>": dB} or a list of [Hz, dB] pairs."""
    pts = raw.items() if isinstance(raw, dict) else raw
    try:
        rows = sorted((float(f), float(g)) for f, g in pts)
    except (TypeError, ValueError):
        raise ValueError("the low-pass's response is pairs of frequency (Hz) and gain (dB)") from None
    rows = [(f, g) for f, g in rows if f > 0 and math.isfinite(g)]
    if len(rows) < 2:
        raise ValueError("the low-pass's response needs two points or more")
    return np.array([r[0] for r in rows]), np.array([r[1] for r in rows])


def _gain_at(resp: Tuple[np.ndarray, np.ndarray], f: float) -> Optional[float]:
    fs, gs = resp
    if not (fs[0] * (1 - 1e-9) <= f <= fs[-1] * (1 + 1e-9)):
        return None
    return float(np.interp(math.log(f), np.log(fs), gs))


def _band_gain(resp: Tuple[np.ndarray, np.ndarray], lo: float, hi: float) -> Optional[float]:
    """The filter's mean power gain over [lo, hi], dB: what it does to white noise in the band (the program's own
    arithmetic)."""
    if _gain_at(resp, lo) is None or _gain_at(resp, hi) is None or hi <= lo:
        return None
    f = np.linspace(lo, hi, 2001)
    g = 10.0 ** (np.interp(np.log(f), np.log(resp[0]), resp[1]) / 10.0)
    return 10.0 * math.log10(float(np.mean(g)))


def _k3_lines(raw: Any) -> List[Tuple[float, float]]:
    """A figure's line list as [(Hz, dB re what the figure is against)]: {"<Hz>": dB} or [[Hz, dB], ...]."""
    if not raw:
        return []
    pts = raw.items() if isinstance(raw, dict) else raw
    try:
        rows = [(float(f), float(g)) for f, g in pts]
    except (TypeError, ValueError):
        raise ValueError("a figure's lines are pairs of frequency (Hz) and level (dBc)") from None
    return [(f, g) for f, g in rows if f > 0 and math.isfinite(g)]


def _k3_band_gain(resp, lo: float, hi: float, fig: Dict[str, Any],
                  base: Optional[Dict[str, Any]]) -> Tuple[Optional[float], str]:
    """The filter's gain on a band figure, dB. Its residual's power is placed where its spectrum's lines say (the
    figure read without the filter carries the composition before the filter: "lines", [[Hz, dBc], ...]), the rest
    taken as white across the band; with no lines the whole residual is taken as white, and the words say so."""
    g_white = _band_gain(resp, lo, hi)
    if g_white is None:
        return None, f"the filter's response is not known across {_hz(lo)} to {_hz(hi)}"
    src = base if base is not None and base.get("lines") else fig
    lines = _k3_lines(src.get("lines"))
    if not lines:
        return g_white, f"the filter's mean gain over {_hz(lo)} to {_hz(hi)} (the residual taken as white)"
    try:
        # the residual's power in the figure's own reference (a dynamic range or SNR is that power turned over)
        v = float(src["value"])
        total = 10.0 ** ((-v if src.get("largerIsBetter") else v) / 10.0)
    except (KeyError, TypeError, ValueError):
        return None, "the figure that carries the lines has no value to weigh them against"
    inband = [(f, 10.0 ** (d / 10.0)) for f, d in lines if lo <= f <= hi]
    gains = [_gain_at(resp, f) for f, _ in inband]
    if any(g is None for g in gains):
        return None, "the filter's response is not known at every line of the figure"
    pw = [10.0 ** (g / 10.0) for g in gains]
    gw = 10.0 ** (g_white / 10.0)
    p_lines = sum(p for _, p in inband)
    white = max(total - p_lines, 0.0)
    if src is fig:
        # lines and figure read through the filter: each line and the white rest taken back to before it
        before = sum(p / w for (_, p), w in zip(inband, pw)) + white / gw
        after = p_lines + white
    else:
        before = p_lines + white
        after = sum(p * w for (_, p), w in zip(inband, pw)) + white * gw
    if not (before > 0 and after > 0):
        return g_white, f"the filter's mean gain over {_hz(lo)} to {_hz(hi)} (the residual taken as white)"
    share = min(p_lines / (p_lines + white), 1.0)
    return 10.0 * math.log10(after / before), _sentence(
        f"the filter's gain at each of the residual's {len(inband)} lines ({_W.num(100.0 * share, '%')} of its power), "
        f"the rest taken as white over {_hz(lo)} to {_hz(hi)}")


def _k3_correction(fig: Dict[str, Any], resp, base: Optional[Dict[str, Any]] = None) -> Tuple[Optional[float], str]:
    """What the filter did to one figure, in its own dB, and how that was found; None with the reason when it can't
    be said. base is the same figure read without the filter (its line list, if any, weighs a band figure)."""
    unit = str(fig.get("unit", ""))
    hz, ref, band = fig.get("hz"), fig.get("refHz"), fig.get("band")
    if band is not None:
        lo, hi = float(band[0]), float(band[1])
        try:
            g, how = _k3_band_gain(resp, lo, hi, fig, base)
        except ValueError as e:
            return None, str(e)
        if g is None:
            return None, how
        if ref is not None:
            gr = _gain_at(resp, float(ref))
            if gr is None:
                return None, f"the filter's response is not known at {_hz(float(ref))}"
            return g - gr, how + f", less its gain at {_hz(float(ref))}"
        return g, how
    if hz is None:
        return None, "the figure does not say where in frequency it lies"
    g = _gain_at(resp, float(hz))
    if g is None:
        return None, f"the filter's response is not known at {_hz(float(hz))}"
    if ref is not None:
        gr = _gain_at(resp, float(ref))
        if gr is None:
            return None, f"the filter's response is not known at {_hz(float(ref))}"
        return g - gr, f"the filter's gain at {_hz(float(hz))} less its gain at {_hz(float(ref))}"
    if unit in RATIO_UNITS:
        return None, "a ratio needs the frequency it is against (refHz)"
    return g, f"the filter's gain at {_hz(float(hz))}"


def _k3_figures(raw: Any) -> Dict[Tuple[str, str], Dict[str, Any]]:
    out: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for fig in raw or []:
        if not isinstance(fig, dict) or "key" not in fig:
            raise ValueError("each figure is a dict with at least a key and a value")
        out[(str(fig["key"]), str(fig.get("channel", "") or ""))] = fig
    return out


def k3_lowpass(inp: MeasInput) -> Result:
    """K3 [design 10.4]: is out-of-band energy upsetting the analyzer's input? The same measurement with and without a
    passive low-pass ahead of the input [TI SLAA114 p. 5; AP 2700 pp. 34-35], compared once the filter's own response
    is taken off the figures read through it (the program's own correction, [design 10.4 K3]). Arithmetic only:
    describing a filter to the program and measuring its response with the analyzer's generator wait for a fixture,
    so both results and the response are given in the record:

        record["lowpass"] = {"filter": words naming it, "responseDb": {"<Hz>": dB, ...} (or [[Hz, dB], ...]),
                             "without": [figure, ...], "with": [figure, ...]}
        figure = {"key", "value", "unit", "channel" (optional), "label" (optional), and where it lies:
                  "hz" (a line), "refHz" (the line a ratio is against), "band" [lo, hi] (a band figure),
                  "largerIsBetter" (optional: a dynamic range or SNR, the filter's loss counted the other way),
                  "lines" (optional, a band figure: its residual's lines as {"<Hz>": dB} or [[Hz, dB], ...], in the
                  figure's own reference, e.g. dBc for a THD+N against the fundamental)}

    A line's level loses the filter's gain at its frequency; a ratio of two lines (dBc) the difference of the two
    gains; a band figure the filter's gain on its residual, less the gain at refHz for a ratio against a line: each
    of the residual's lines (the figure read without the filter carries them, or else the one read with it) at the
    filter's gain at its frequency, the rest of the residual at the filter's mean power gain over the band (taken as
    white); with no lines the whole residual is taken as white, and the words say so. Each figure of `with` is
    matched with `without` by key and channel; "confirmed" when every one agrees within LOWPASS_AGREE_DB, "failed" when
    one does not (the reading without the filter is upset by what lies above the band, or the filter is not as
    described)."""
    res = Result(procedure="checks.k3_lowpass")
    lp = (inp.record or {}).get("lowpass")
    if not lp:
        res.readings = [_absent("k3", "With and without a low-pass", "dB",
                                f"{NOT_MEASURED}: no low-pass was described (K3 waits for a fixture)")]
        res.summary = _sentence("With and without a low-pass:", f"{NOT_MEASURED}.")
        return res
    try:
        resp = _response(lp.get("responseDb") or lp.get("response") or {})
        before, after = _k3_figures(lp.get("without")), _k3_figures(lp.get("with"))
    except ValueError as e:
        res.readings = [_absent("k3", "With and without a low-pass", "dB", str(e))]
        res.summary = _sentence(f"With and without a low-pass: {e}.")
        return res
    words: List[str] = []
    members: List[Tuple[str, str, Optional[str]]] = []
    detail: List[str] = []
    fname = str(lp.get("filter") or "the low-pass").strip()
    # coverage: figures compared, read on one side only, and matched but not comparable (each a "cannot tell")
    compared, with_only, without_only, uncomparable = 0, 0, 0, 0
    for (key, ch), w in after.items():
        label = str(w.get("label") or key)
        rkey = f"k3:{key}"
        b = before.get((key, ch))
        if b is None:
            res.readings.append(_M.dash(rkey, f"{label}, with and without the low-pass", "dB",
                                        "not read without the low-pass", channel=ch))
            words.append("cannot tell")
            members.append((f"{key}|{ch}", "cannot tell", "one-side-only"))
            with_only += 1
            continue
        corr, how = _k3_correction(w, resp, b)
        try:
            vw, vb = float(w["value"]), float(b["value"])
        except (TypeError, ValueError, KeyError):
            corr, how = None, "one of the two figures is not a number"
        if corr is None:
            res.readings.append(_M.dash(rkey, f"{label}, with and without the low-pass", "dB", how, channel=ch))
            words.append("cannot tell")
            members.append((f"{key}|{ch}", "cannot tell", "not-comparable"))
            uncomparable += 1
            continue
        compared += 1
        unit = str(w.get("unit", ""))
        # a dynamic range or an SNR (largerIsBetter) is a level turned upside down: the filter's loss raised it
        sign = -1.0 if w.get("largerIsBetter") else 1.0
        off = vw - sign * corr
        diff = off - vb
        ok = abs(diff) <= LOWPASS_AGREE_DB + 1e-12
        words.append("confirmed" if ok else "failed")
        members.append((f"{key}|{ch}", words[-1], None if ok else "disagree"))
        res.readings.append(Reading(key=rkey, label=f"{label}, with the low-pass (its response taken off) less "
                                                    f"without", value=diff, unit="dB", channel=ch,
                                    notes=(_sentence(f"with {fname}: {_db(vw, unit)}; its response taken off "
                                                     f"({how}, {_db(corr, signed=True)}): {_db(off, unit)}"),
                                           _sentence(f"without: {_db(vb, unit)}"),
                                           f"agree within {_db(LOWPASS_AGREE_DB)}" if ok else
                                           f"differ by more than {_db(LOWPASS_AGREE_DB)}")))
        if not ok:
            detail.append(_sentence(f"{label}{' (' + ch + ')' if ch else ''} differs by {_db(diff, signed=True)}."))
    for (key, ch) in before:
        if (key, ch) not in after:
            res.readings.append(_M.dash(f"k3:{key}", f"{before[(key, ch)].get('label') or key}, with and without the "
                                                      "low-pass", "dB", "not read with the low-pass", channel=ch))
            # [design 10.4 K3]: a figure not read through the filter was not compared, so it can't be confirmed
            words.append("cannot tell")
            members.append((f"{key}|{ch}", "cannot tell", "one-side-only"))
            without_only += 1
    word = _worst(words) if words else "cannot tell"
    total = compared + with_only + without_only + uncomparable
    left = [f"{n} {what}" for n, what in ((with_only, "read with the low-pass only"),
                                         (without_only, "read without the low-pass only"),
                                         (uncomparable, "whose correction could not be made")) if n]
    coverage = (f"{compared} of {total} figure{'s' if total != 1 else ''} compared; not compared: "
                f"{', '.join(left)}." if left else "")
    if word == "confirmed":
        text = (f"Every figure read through {fname}, its response taken off, agrees with the figure read without it "
                f"within {_db(LOWPASS_AGREE_DB)}: nothing above the band is upsetting the input.")
    elif word == "failed":
        text = ("The readings with and without the low-pass differ once its response is taken off: what lies above "
                "the band upsets the input, or the filter is not as described. " + " ".join(detail)
                + (" " + coverage if coverage else ""))
    elif compared:
        text = (f"{coverage} Those compared agree within {_db(LOWPASS_AGREE_DB)}, but the check does not cover the "
                "rest.")
    else:
        text = "No figure could be compared with and without the low-pass." + (" " + coverage if coverage else "")
    pc = PathCheck("K3 with and without a low-pass", word, _sentence(text), {"filter": fname, "agreeDb": LOWPASS_AGREE_DB})
    res.checks.append(pc.why(*_M.check_why(word, members)) if members else pc.why("no-figure"))
    res.record["lowpass"] = {"filter": fname, "points": int(len(resp[0]))}
    res.summary = _summary("With and without a low-pass", res)
    return res


# ---------------------------------------------------------------------------------------------------------------------
# K4: a signal of known distortion [AP 2700 p. 105; design 10.4 K4]
# ---------------------------------------------------------------------------------------------------------------------

def fit_circle(points: Sequence[complex]) -> Tuple[complex, float, float]:
    """The circle through complex points by least squares (Kasa's algebraic fit: |z|^2 = 2 Re(conj(c) z) + d, from
    I. Kasa, "A circle fitting procedure and its error analysis", IEEE Trans. Instrum. Meas., 1976, which has no key
    in the program's list of sources): (centre, radius, RMS distance of the points from the circle). Three points or
    more, not all on one line. Its use for K4 is the program's own [design 10.4 K4]."""
    z = np.asarray(points, dtype=complex)
    if len(z) < KNOWN_MIN_PHASES:
        raise ValueError(f"a circle needs {KNOWN_MIN_PHASES} points or more, not {len(z)}")
    # solved in units of the largest point, so the equations are well scaled whatever the level: with w = z / scale,
    # |w|^2 = 2 Re(conj(c / scale) w) + d / scale^2
    scale = float(np.max(np.abs(z))) or 1.0
    w = z / scale
    A = np.column_stack([2.0 * w.real, 2.0 * w.imag, np.ones(len(w))])
    sol, *_ = np.linalg.lstsq(A, np.abs(w) ** 2, rcond=None)
    c = complex(sol[0], sol[1]) * scale
    r2 = (sol[2] + sol[0] ** 2 + sol[1] ** 2) * scale ** 2
    if not r2 > 0:
        raise ValueError("the points do not lie on a circle")
    r = math.sqrt(r2)
    resid = float(np.sqrt(np.mean((np.abs(z - c) - r) ** 2)))
    return c, r, resid


def _k4_point(part: _M.Part, ch: str) -> Dict[str, Any]:
    """One known part's measured harmonic, referred to its own fundamental, in fractions of it (dac.capture.refer:
    the harmonic turned back by h times the fundamental's phase, the program's own)."""
    tone = _tone(part, ch)
    h = int(part.spec.p("h", 2))
    f0 = float(tone.line.freq)
    lf = _line_at(part, ch, h * f0)
    if lf is None:
        raise _Dash(f"harmonic {h} was not on the split's line list", "no-harmonic-line")
    z = _CP.refer(_vector(lf), _vector(tone), h) / tone.amp_v
    sent = [ln for ln in part.sent.lines if ln.channel == ch and ln.role == "harmonic" and int(ln.order) == h]
    main = [ln for ln in part.sent.lines if ln.channel == ch and ln.role == "tone"]
    inj = None
    if sent and main:
        m = max(main, key=lambda x: x.amp)
        inj = complex(sent[0].amp / m.amp * math.cos(sent[0].phase - h * m.phase),
                      sent[0].amp / m.amp * math.sin(sent[0].phase - h * m.phase))
    noise = _bin_noise_v(part, ch, h * f0) / tone.amp_v
    return {"z": z, "h": h, "f0": f0, "injected": inj, "noise": noise, "tone": tone, "part": part}


def _k4_other(part: _M.Part, ch: str, tone: _M.LineFit) -> Optional[Dict[str, Any]]:
    """The tone that is no harmonic: its level read against the main tone, and as sent."""
    others = [lf for lf in part.split.lines.get(ch, []) if lf.line.role == "tone" and lf.line.channel == ch
              and 0 < lf.line.amp < tone.line.amp]
    if not others:
        return None
    lf = max(others, key=lambda x: x.line.amp)
    return {"hz": float(lf.line.freq), "readDbc": _db20(lf.amp_v / tone.amp_v),
            "sentDbc": _db20(lf.line.amp / tone.line.amp)}


def k4_known(inp: MeasInput) -> Result:
    """K4 [design 10.4]: the known-distortion parts known:<deg>, the injected harmonic's phase stepped through a turn
    ([design 7.6]: known-distortion with level_of "tone", so the tone stays put). The signal is [AP 2700 p. 105]'s
    calibration signal for a distortion analyzer (a tone and a harmonic at a set ratio); the phase steps and the circle
    are the program's own [design 10.4 K4; design T6]. Each part's harmonic h is referred to its own fundamental
    (dac.capture.refer) and a circle fitted to the points (fit_circle): its centre is the combined harmonic of DAC and
    analyzer, with its interval against the analyzer in loopback when that is known [design 11.2]; its radius is the
    injected harmonic as the path delivered it, compared with the harmonic as sent. The tone that is no harmonic
    (other_hz) is the cleaner known answer: its level read against the main tone, against its level as sent.

    "confirmed" when the radius (and the other tone, where sent) agree with what was sent within KNOWN_AGREE_DB,
    "failed" when not, "cannot tell" with fewer than KNOWN_MIN_PHASES phases or a harmonic under the noise."""
    res = Result(procedure="checks.k4_known")
    parts = _known_parts(inp)
    char = _char(inp)
    if not parts:
        res.readings = [_absent("k4Centre", "Known distortion: the circle's centre", "dBc", channel=c)
                        for c in CHANNELS]
        res.summary = f"Known distortion: {NOT_MEASURED}."
        return res
    record: Dict[str, Any] = {}
    for ch in CHANNELS:
        pts: List[Dict[str, Any]] = []
        why: List[str] = []
        for name, part in parts:
            if ch not in part.spec.channels:
                continue
            try:
                pts.append(dict(_k4_point(part, ch), name=name))
            except _Dash as e:
                why.append(f"{name}: {e.reason}")
        if not pts:
            if why:
                res.readings.append(_M.dash("k4Centre", "Known distortion: the circle's centre", "dBc", why[0],
                                            channel=ch))
            continue
        h = pts[0]["h"]
        words: List[str] = []
        why_k4: List[str] = []                 # beside each word, its reason (None where confirmed)
        detail: List[str] = []
        if len(pts) < KNOWN_MIN_PHASES:
            reason = (f"a circle needs {KNOWN_MIN_PHASES} phases or more; {len(pts)} were read"
                      + (f" ({'; '.join(why)})" if why else ""))
            res.readings.append(_M.dash("k4Centre", "Known distortion: the circle's centre", "dBc", reason,
                                        channel=ch))
            words.append("cannot tell")
            why_k4.append("few-phases")
            detail.append(reason)
        else:
            weak = [p["name"] for p in pts if abs(p["z"]) <= p["noise"] * 10.0 ** (SEEN_OVER_NOISE_DB / 20.0)]
            try:
                c, rad, resid = fit_circle([p["z"] for p in pts])
            except ValueError as e:
                res.readings.append(_M.dash("k4Centre", "Known distortion: the circle's centre", "dBc", str(e),
                                            channel=ch))
                words.append("cannot tell")
                why_k4.append("no-circle")
                c = None
            if c is not None:
                cdbc = _db20(abs(c))
                t0 = pts[0]
                lb = _loopback(char, t0["part"], ch, h, _db20(t0["tone"].amp_v / math.sqrt(2.0)), t0["f0"])
                rc = Reading(key="k4Centre", label=f"Known distortion: the circle's centre (harmonic {h} of DAC and "
                                                   "analyzer together)", value=cdbc, unit="dBc", channel=ch,
                             notes=(f"phase {_W.num(math.degrees(math.atan2(c.imag, c.real)), '°')} against the "
                                    f"fundamental", f"from {len(pts)} phases of the injected harmonic",
                                    _sentence(f"points {_db(_db20(resid), 'dBc')} RMS off the circle"),
                                    "dBc re the fundamental's line"))
                res.readings.append(rc)
                # the DAC's own share of the centre: the analyzer's is known in size only, so an interval
                # [design 11.2]
                rd = Reading(key="k4DacHarmonic", label=f"Known distortion: the DAC's own harmonic {h} (the centre "
                                                        "less the analyzer's, as vectors)", value=cdbc, unit="dBc",
                             channel=ch, notes=("dBc re the fundamental's line",
                                                _own_words("harmonic in loopback",
                                                           None if lb is None else lb["dbc"], "dBc")))
                res.readings.append(_A17.with_held(_ST.judged(rd, _lb_db(lb), kind="harmonic"),
                                                   lb if lb is not None and lb.get("heldNearerTop") else None))
                inj = [abs(p["injected"]) for p in pts if p["injected"] is not None]
                rr = Reading(key="k4Radius", label=f"Known distortion: the circle's radius (harmonic {h} injected)",
                             value=_db20(rad), unit="dBc", channel=ch, notes=("dBc re the fundamental's line",))
                if inj:
                    sent_db = _db20(float(np.mean(inj)))
                    err = _db20(rad) - sent_db
                    ok = abs(err) <= KNOWN_AGREE_DB
                    rr = dataclasses.replace(rr, notes=rr.notes + (_sentence(
                        f"injected {_db(sent_db, 'dBc')} as sent; read {_db(err, signed=True)} from it"),))
                    res.readings.append(rr)
                    res.readings.append(Reading(key="k4RadiusError", label="Known distortion: the radius less the "
                                                                           "harmonic as sent", value=err, unit="dB",
                                                channel=ch, notes=(f"agree within {_db(KNOWN_AGREE_DB)}" if ok else
                                                                   f"differ by more than {_db(KNOWN_AGREE_DB)}",)))
                    words.append("confirmed" if ok else "failed")
                    why_k4.append(None if ok else "disagree")
                    detail.append(_sentence(f"radius {_db(_db20(rad), 'dBc')} against {_db(sent_db, 'dBc')} sent"
                                            f" ({_db(err, signed=True)}); centre {_db(cdbc, 'dBc')}."))
                else:
                    res.readings.append(rr)
                    words.append("cannot tell")
                    why_k4.append("no-sent-level")
                if weak:
                    words.append("cannot tell")
                    why_k4.append("weak-phase")
                    detail.append(f"Under the noise at {', '.join(weak)}.")
                res.series.append(Series(key=f"k4Points:{ch}", label=f"Harmonic {h} read at each phase step",
                                         view="checks", x=[float(p["name"][len(KNOWN_PREFIX):]) if
                                                           _is_num(p["name"][len(KNOWN_PREFIX):]) else float(i)
                                                           for i, p in enumerate(pts)],
                                         y=[_db20(abs(p["z"])) for p in pts], x_unit="°", y_unit="dBc", channel=ch,
                                         kind="points"))
                record[ch] = {"centre": [c.real, c.imag], "radius": rad, "residual": resid, "phases": len(pts)}
        # the tone that is no harmonic: the cleaner known answer
        oth = [o for o in (_k4_other(p["part"], ch, p["tone"]) for p in pts) if o is not None]
        if oth:
            read = _db20(float(np.mean([10.0 ** (o["readDbc"] / 20.0) for o in oth])))
            sent = oth[0]["sentDbc"]
            err = read - sent
            ok = abs(err) <= KNOWN_AGREE_DB
            res.readings.append(Reading(key="k4Other", label="Known distortion: the tone that is no harmonic",
                                        value=read, unit="dBc", channel=ch,
                                        notes=(f"{_hz(oth[0]['hz'])}", _sentence(f"sent at {_db(sent, 'dBc')}; read "
                                                                                 f"{_db(err, signed=True)} from it"),
                                               "no harmonic of the tone: the analyzer makes nothing there, so this "
                                               "is the cleaner known answer")))
            res.readings.append(Reading(key="k4OtherError", label="Known distortion: the tone that is no harmonic "
                                                                  "less as sent", value=err, unit="dB", channel=ch))
            words.append("confirmed" if ok else "failed")
            why_k4.append(None if ok else "disagree")
            detail.append(_sentence(f"the tone that is no harmonic read {_db(err, signed=True)} from as sent."))
        w4 = _worst(words) if words else "cannot tell"
        res.checks.append(PathCheck(f"K4 known distortion ({ch})", w4, _sentence(" ".join(detail)) or "Nothing could be read.",
                                    {"phases": len(pts), "h": h}).why(*(_M.check_why(w4, [(ch, w, c) for w, c in zip(words, why_k4)])
                                                                       if words else ("no-figure", None))))
    res.record["knownDistortion"] = record
    res.summary = _summary("Known distortion", res)
    return res


def _is_num(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------------------------------------------------
# K5: the time-domain chain. Nothing below until the next rule uses dac.spectra or dac.clock.coherent: the chain is
# designed and run here, from numpy and the weighting's curve alone (dac.filters.weighting, the one definition both
# methods implement). Two procedures for one figure is [TI SLAA114 p. 6]'s advice; this chain is the program's own
# [design 10.4 K5].
# ---------------------------------------------------------------------------------------------------------------------

def _chain_convolve(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """The full linear convolution of x with h (len(x) + len(h) - 1 samples). Computed through numpy's FFT with enough
    zeros that nothing wraps: the same sum as running the FIR sample by sample, to rounding."""
    n = len(x) + len(h) - 1
    nf = 1 << int(math.ceil(math.log2(max(n, 2))))
    return np.fft.irfft(np.fft.rfft(x, nf) * np.fft.rfft(h, nf), nf)[:n]


def _chain_kaiser_beta(atten_db: float) -> float:
    """Kaiser's beta for a stop band atten_db down (Kaiser's empirical formula, from J. F. Kaiser, "Nonrecursive
    digital filter design using the I0-sinh window function", Proc. IEEE ISCAS, 1974, which has no key in the
    program's list of sources)."""
    a = float(atten_db)
    if a > 50.0:
        return 0.1102 * (a - 8.7)
    if a >= 21.0:
        return 0.5842 * (a - 21.0) ** 0.4 + 0.07886 * (a - 21.0)
    return 0.0


@functools.lru_cache(maxsize=16)
def chain_band_fir(fs: float, lo: float, hi: float, transition_hz: float = CHAIN_TRANSITION_HZ,
                   atten_db: float = CHAIN_STOP_DB, whole_lo: bool = False) -> np.ndarray:
    """The band limit as a windowed-sinc FIR: the ideal band-pass times a Kaiser window, its length from Kaiser's
    formula (the same 1974 source as _chain_kaiser_beta) for a transition transition_hz wide at each edge and a stop
    band atten_db down. Odd length, linear phase. It stands for the standard low-pass [AES17 5.2.5] and the 20 Hz lower
    edge of the band sums. At the band-edge it is flat with the edge included [AES17 5.2.5], as the band sums read it
    (dac.clock.coherent.band_sum's lowpass): the upper transition lies wholly above hi, its half-way point (where the
    ideal band-pass is cut) half a transition past it. At lo it is cut half-way down in amplitude, or, whole_lo, flat
    with lo included, its lower transition wholly under it. A band from 0 Hz has no lower edge."""
    # the band-pass is the difference of two low-passes whose ripples can add: each is designed 6 dB further down
    a = float(atten_db) + 20.0 * math.log10(2.0)
    n = int(math.ceil((a - 7.95) / (14.36 * transition_hz / fs))) + 1
    n += 1 - n % 2
    k = np.arange(n) - (n - 1) / 2.0
    hi = hi + transition_hz / 2.0
    lo = max(0.0, lo - transition_hz / 2.0 if whole_lo else lo)
    h = 2.0 * hi / fs * np.sinc(2.0 * hi / fs * k) - 2.0 * lo / fs * np.sinc(2.0 * lo / fs * k)
    h = h * np.kaiser(n, _chain_kaiser_beta(a))
    h.setflags(write=False)
    return h


@functools.lru_cache(maxsize=16)
def chain_weight_fir(fs: float, weight: str) -> np.ndarray:
    """The weighting as a linear-phase FIR from its curve: the curve's amplitude (the square root of
    dac.filters.weighting's power gain, [AES17 5.2.7] for CCIR-RMS) sampled every CHAIN_WEIGHT_RES_HZ or finer, turned
    into an impulse response and windowed (Kaiser, CHAIN_WEIGHT_BETA). Odd length. The frequency-sampling design is
    the program's own choice."""
    n = int(math.ceil(fs / CHAIN_WEIGHT_RES_HZ))
    n += 1 - n % 2
    f = np.arange(n // 2 + 1) * fs / n
    amp = np.sqrt(np.maximum(_F.weighting(weight, f), 0.0))
    h = np.roll(np.fft.irfft(amp, n), (n - 1) // 2) * np.kaiser(n, CHAIN_WEIGHT_BETA)
    h.setflags(write=False)
    return h


def chain_notch_coeffs(fs: float, f0: float, q: float) -> Tuple[Tuple[float, float, float], Tuple[float, float]]:
    """The second-order notch H(s) = (s^2 + w0^2) / (s^2 + s w0 / Q + w0^2) as a biquad, by the bilinear transform
    prewarped at f0 (textbook digital filter design; no source in the program's list). Its -3 dB points lie w0 / Q
    apart, so Q is [AES17 5.2.8]'s centre frequency over the -3 dB width. Its null falls exactly on f0, and its
    response at f is the analogue one at the frequency tan(pi f / fs) / tan(pi f0 / fs) times f0. That mapping
    stretches the frequencies round f0 by 2x / sin 2x (x = pi f0 / fs), so the analogue prototype's Q is taken that
    much lower: the notch's width in hertz is then matched at f0 too (that correction is the program's own). Away from
    f0 the mapping still bends the skirts a little, more so at a low rate and a low Q: from 20 Hz to 20 kHz the
    response agrees with the analogue one within about 0.0006 dB at 192 kHz, 0.009 dB at 48 kHz and 0.011 dB at
    44.1 kHz with Q 1.2 (0.003 dB at 44.1 kHz with Q 3), all well inside CHAIN_AGREE_DB.
    ((b0, b1, b2), (a1, a2)), a0 = 1."""
    x = math.pi * f0 / fs
    q = q * math.sin(2.0 * x) / (2.0 * x)
    k = math.tan(x)
    a0 = 1.0 + k / q + k * k
    b = ((1.0 + k * k) / a0, 2.0 * (k * k - 1.0) / a0, (1.0 + k * k) / a0)
    a = (2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0)
    return b, a


@functools.lru_cache(maxsize=16)
def chain_notch_ir(fs: float, f0: float, q: float) -> np.ndarray:
    """The notch biquad run sample by sample on a unit impulse, by its difference equation, until its poles have
    decayed under CHAIN_NOTCH_DECAY: the biquad itself in time, to double precision (the program's own)."""
    (b0, b1, b2), (a1, a2) = chain_notch_coeffs(fs, f0, q)
    r = math.sqrt(max(a2, 1e-300))           # the poles' radius
    n = int(math.ceil(math.log(CHAIN_NOTCH_DECAY) / math.log(r))) + 3 if r < 1.0 else 0
    if n <= 0:
        raise ValueError("the notch's poles do not decay")
    y = [0.0] * n
    x1 = x2 = y1 = y2 = 0.0
    for i in range(n):
        x0 = 1.0 if i == 0 else 0.0
        y0 = b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        y[i] = y0
        x2, x1, y2, y1 = x1, x0, y1, y0
    h = np.array(y)
    h.setflags(write=False)
    return h


def chain_whole_lo(n: int, fs: float, lo: float, hi: float, notch: Optional[Tuple[float, float]] = None) -> bool:
    """Whether a record of n samples is long enough for the band limit flat from lo (chain_band_fir's whole_lo), the
    weighting and the notch to leave CHAIN_LONG_SHARE of it. The weighting is counted whether or not it is used, so
    every figure of one record is read through one band limit."""
    taps = (len(chain_band_fir(float(fs), float(lo), float(hi), CHAIN_LOW_TRANSITION_HZ, whole_lo=True))
            + len(chain_weight_fir(float(fs), WEIGHTING))
            + (len(chain_notch_ir(float(fs), float(notch[0]), float(notch[1]))) if notch is not None else 0))
    return n - taps >= CHAIN_LONG_SHARE * n


def time_chain(x: np.ndarray, fs: float, lo: float, hi: float, *, weight: str = "none",
               notch: Optional[Tuple[float, float]] = None, whole_lo: bool = False) -> Dict[str, Any]:
    """The power (V^2) of x through the chain: its mean taken off, the band limit (chain_band_fir), the weighting
    (chain_weight_fir, unless "none") and the notch (chain_notch_ir of (f0, Q), when given), then the mean square in
    time over what is left once every filter has settled (the convolution's valid part): a true RMS meter in time
    [AES17 5.2.3], in the order of [AES17 6.4.1] (low-pass, notch, weighting; the filters are linear, so the order of
    convolution doesn't change the result). whole_lo: the band limit flat from lo (chain_whole_lo says where the record
    is long enough for it). {"power", "samples" read, "taps" {"band", "weight", "notch"}, "flatFrom" the frequency the
    band limit is flat from}. Raises ValueError when less than CHAIN_MIN_SHARE of the record is left."""
    x = np.asarray(x, dtype=float)
    x = x - float(np.mean(x))
    kern = (chain_band_fir(float(fs), float(lo), float(hi), CHAIN_LOW_TRANSITION_HZ, whole_lo=True) if whole_lo else
            chain_band_fir(float(fs), float(lo), float(hi)))
    taps = {"band": len(kern), "weight": 0, "notch": 0}
    if weight and weight != "none":
        w = chain_weight_fir(float(fs), str(weight))
        taps["weight"] = len(w)
        kern = _chain_convolve(kern, w)
    if notch is not None:
        nh = chain_notch_ir(float(fs), float(notch[0]), float(notch[1]))
        taps["notch"] = len(nh)
        kern = _chain_convolve(kern, nh)
    left = len(x) - len(kern) + 1
    if left < CHAIN_MIN_SHARE * len(x):
        raise ValueError(f"the record ({_W.num(len(x) / fs, 's')}) is too short for the chain's filters to settle "
                         f"({_W.num((len(kern) - 1) / fs, 's')} of them)")
    y = _chain_convolve(x, kern)[len(kern) - 1: len(x)]
    return {"power": float(np.mean(y * y)), "samples": int(len(y)), "taps": taps,
            "flatFrom": float(lo) if whole_lo or lo <= 0 else float(lo) + CHAIN_TRANSITION_HZ / 2.0}


# --------------------------------------------------------------------------------------------- (end of the chain)

def _k5_figures(inp: MeasInput, name: str, part: _M.Part, ch: str) -> List[Dict[str, Any]]:
    """The figures of one part by both methods: [{"fig", "label", "unit", "bands", "chain", "notes"}]."""
    out: List[Dict[str, Any]] = []
    _ready(part)
    edge = _edge(inp, part)
    q = _q(inp)
    g = part.grid
    x = np.asarray(g.left if ch == "L" else g.right, dtype=float)
    fs = float(g.fs)
    if name == IDLE_PART:
        p_b = _bsum(part, ch, LOW_HZ, edge, weight=WEIGHTING, lowpass=True)
        c = time_chain(x, fs, LOW_HZ, edge, weight=WEIGHTING, whole_lo=chain_whole_lo(len(x), fs, LOW_HZ, edge))
        out.append({"fig": "idleNoise", "label": "Idle channel noise", "unit": "dBV CCIR-RMS", "bands": _db10(p_b),
                    "chain": _db10(c["power"]), "c": c})
        return out
    tone = _tone(part, ch)
    f0 = float(tone.line.freq)
    notch = _F.Notch(f0, q)
    total_b = _bsum(part, ch, LOW_HZ, edge, lowpass=True)
    res_b = _bsum(part, ch, LOW_HZ, edge, notch=notch, lowpass=True)
    whole = chain_whole_lo(len(x), fs, LOW_HZ, edge, (f0, q))
    total_c = time_chain(x, fs, LOW_HZ, edge, whole_lo=whole)
    res_c = time_chain(x, fs, LOW_HZ, edge, notch=(f0, q), whole_lo=whole)
    out.append({"fig": "thdn", "label": "THD+N", "unit": "dB", "bands": _db10(res_b / total_b),
                "chain": _db10(res_c["power"] / total_c["power"]), "c": res_c})
    if name == DR_PART:
        out.append({"fig": "noise", "label": "Noise under the tone", "unit": "dBV", "bands": _db10(res_b),
                    "chain": _db10(res_c["power"]), "c": res_c})
        p_b = _bsum(part, ch, LOW_HZ, edge, weight=WEIGHTING, notch=notch, lowpass=True)
        c = time_chain(x, fs, LOW_HZ, edge, weight=WEIGHTING, notch=(f0, q), whole_lo=whole)
        l2, _ = _l2(inp, part, ch)
        out.append({"fig": "dynamicRange", "label": "Dynamic range", "unit": "dB CCIR-RMS",
                    "bands": _db20(l2) - _db10(p_b), "chain": _db20(l2) - _db10(c["power"]), "c": c})
    return out


def _without_low_lines(part: _M.Part, ch: str, top_hz: float) -> Tuple[_M.Part, List[float]]:
    """The part with the strongest lines of its remainder between 0 and top_hz taken off channel ch (CHAIN_LOW_LINES at
    most, each one the least-squares sine at the frequency that leaves least), and those frequencies: what both methods
    would have read without them. The program's own."""
    g = part.grid
    fs = float(g.fs)
    r = np.asarray(part.split.remainder[ch], dtype=float)
    t = np.arange(len(r)) / fs
    m = max(1, int(fs // (50.0 * top_hz)))            # the lines are looked for on means of m samples, where they lie whole
    nm = len(r) // m
    tm = (np.arange(nm) * m + (m - 1) / 2.0) / fs

    def sine(f: float, y: np.ndarray, at: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        A = np.column_stack([np.cos(2.0 * np.pi * f * at), np.sin(2.0 * np.pi * f * at), np.ones(len(at))])
        c = np.linalg.lstsq(A, y, rcond=None)[0]
        return A[:, :2] @ c[:2], y - A @ c

    off, found = np.zeros(len(r)), []
    for _ in range(CHAIN_LOW_LINES):
        y = (r - off)[:nm * m].reshape(nm, m).mean(axis=1)
        step = 0.25 / (len(r) / fs)
        cand = np.arange(step, top_hz, step)
        if not len(cand):
            break
        for _ in range(8):
            left = [float(np.sum(sine(f, y, tm)[1] ** 2)) for f in cand]
            f = float(cand[int(np.argmin(left))])
            step /= 4.0
            cand = np.array([v for v in f + step * np.arange(-4, 5) if 0.0 < v < top_hz])
        off = off + sine(f, r - off, t)[0]
        found.append(f)
    side = {"L": "left", "R": "right"}[ch]
    grid = dataclasses.replace(g, **{side: np.asarray(getattr(g, side), dtype=float) - off})
    split = dataclasses.replace(part.split, remainder=dict(part.split.remainder, **{ch: r - off}))
    return dataclasses.replace(part, grid=grid, split=split), found


def _set_apart_by_low_lines(inp: MeasInput, name: str, part: _M.Part, ch: str, f: Dict[str, Any]) -> Optional[str]:
    """Why the two methods' figure f says nothing, in words, where the chain's band limit is not flat from 20 Hz and
    they differ only by lines under the frequency it is flat from: they agree on the record without them. None
    otherwise: they differ for another reason, or as well."""
    flat = f["c"]["flatFrom"]
    if flat <= LOW_HZ:
        return None
    try:
        bare, at = _without_low_lines(part, ch, flat)
        now = next(x for x in _k5_figures(inp, name, bare, ch) if x["fig"] == f["fig"])
    except (_Dash, ValueError, StopIteration):
        return None
    if not abs(now["chain"] - now["bands"]) <= CHAIN_AGREE_DB:
        return None
    return (f"without the lines below {_hz(flat)} (the strongest is at {_hz(at[0])}), the two methods differ by "
            f"{_db(now['chain'] - now['bands'], signed=True)}. The recording is too short for a filter that measures such "
            f"a line in full, so the two can't be compared")


def k5_chain(inp: MeasInput) -> Result:
    """K5 [design 10.4; design T9]: THD+N, noise and dynamic range again, from a chain in the time domain that shares
    no code with the band sums (time_chain: a windowed-sinc FIR band limit, the weighting as an FIR from its curve,
    the second-order notch as a biquad matched to f0 and Q, RMS in time), both implementing one notch response. Every
    figure by two procedures is [TI SLAA114 p. 6]'s advice; the chain is the program's own. Read: THD+N
    [AES17 6.3.1] on every tone part t<n>; on t60 the noise under the tone (unweighted, through the notch, dBV) and
    the dynamic range (CCIR-RMS, through the notch, re L2, [AES17 6.4.1]); on zero the idle noise (CCIR-RMS, dBV,
    [AES17 6.4.2]). Each on the part's grid record, as the band sums read it. "confirmed" when the two agree within
    CHAIN_AGREE_DB, "failed" when not; the difference is printed (the chain less the band sums). "cannot tell" where the
    record is too short for a chain flat from 20 Hz and only lines under the frequency it is flat from set the two apart
    (_set_apart_by_low_lines)."""
    res = Result(procedure="checks.k5_chain")
    parts = [(n, p) for n, p in inp.parts.items() if TONE_PART.match(n)]
    parts.sort(key=lambda x: int(x[0][1:]))
    if inp.has(IDLE_PART):
        parts.append((IDLE_PART, inp.part(IDLE_PART)))
    if not parts:
        res.readings = [_absent("k5Chain:thdn", "THD+N by the time-domain chain", "dB", channel=c) for c in CHANNELS]
        res.summary = f"Two methods: {NOT_MEASURED}."
        return res
    taps: Dict[str, Any] = {}
    transition = CHAIN_TRANSITION_HZ
    blocks: Dict[str, Dict[str, List[int]]] = {}
    for name, part in parts:
        by_fig: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
        for ch in CHANNELS:
            if name != IDLE_PART and ch not in part.spec.channels:
                continue
            try:
                figs = _k5_figures(inp, name, part, ch)
            except (_Dash, ValueError) as e:
                reason = e.reason if isinstance(e, _Dash) else str(e)
                fig, flabel, funit = (("idleNoise", "Idle channel noise", "dBV CCIR-RMS") if name == IDLE_PART
                                      else ("thdn", "THD+N", "dB"))
                res.readings.append(_M.dash(f"k5Chain:{fig}:{name}", f"{flabel} of {name} by the time-domain chain",
                                            funit, reason, channel=ch))
                by_fig.setdefault(fig, []).append((ch, {"reason": reason, "label": flabel,
                                                        "code": e.code if isinstance(e, _Dash) else "unreadable"}))
                continue
            _note_lowpass_block(blocks, name, part, ch)
            for f in figs:
                by_fig.setdefault(f["fig"], []).append((ch, f))
                diff = f["chain"] - f["bands"]
                ok = abs(diff) <= CHAIN_AGREE_DB
                f["diff"], f["ok"] = diff, ok
                f["apart"] = None if ok else _set_apart_by_low_lines(inp, name, part, ch, f)
                flat = f["c"]["flatFrom"]
                transition = CHAIN_LOW_TRANSITION_HZ if flat <= LOW_HZ else CHAIN_TRANSITION_HZ
                taps = f["c"]["taps"]
                notes = (_sentence(f"band sums {_db(f['bands'], f['unit'])}; differ by {_db(diff, signed=True)}"),
                         f"band {_hz(LOW_HZ)} to {_hz(_edge(inp, part))}",
                         _sentence(f"FIR band limit of {taps['band']} taps"
                                   + (CHAIN_FLAT_FROM.format(flat=_hz(flat), lo=_hz(LOW_HZ)) if flat > LOW_HZ else "")
                                   + (f", weighting FIR of {taps['weight']} taps" if taps["weight"] else "")
                                   + (f", notch biquad Q {_W.sig(_q(inp))} ({taps['notch']} samples of its impulse "
                                      "response)" if taps["notch"] else "")
                                   + f"; RMS over {_W.num(f['c']['samples'] / part.grid.fs, 's')}"))
                res.readings.append(Reading(key=f"k5Chain:{f['fig']}:{name}",
                                            label=f"{f['label']} of {name} by the time-domain chain",
                                            value=f["chain"], unit=f["unit"], channel=ch, notes=notes))
                res.readings.append(Reading(key=f"k5ChainDiff:{f['fig']}:{name}",
                                            label=f"{f['label']} of {name}: the chain less the band sums",
                                            value=diff, unit="dB", channel=ch,
                                            notes=(f"agree within {_db(CHAIN_AGREE_DB)}" if ok else
                                                   f"differ by more than {_db(CHAIN_AGREE_DB)}",)))
        for fig, rows in by_fig.items():
            words, detail, members = [], [], []
            for ch, f in rows:
                if "reason" in f:
                    words.append("cannot tell")
                    members.append((ch, "cannot tell", f.get("code") or "unreadable"))
                    detail.append(_sentence(f"{ch}: {f['reason']}."))
                    continue
                words.append("confirmed" if f["ok"] else "cannot tell" if f["apart"] else "failed")
                members.append((ch, words[-1], None if f["ok"] else "low-line-short-record" if f["apart"] else "disagree"))
                detail.append(_sentence(f"{ch}: the chain {_db(f['chain'], f['unit'])}, the band sums "
                                        f"{_db(f['bands'], f['unit'])}, {_db(f['diff'], signed=True)}"
                                        f" ({'within' if f['ok'] else 'outside'} {_db(CHAIN_AGREE_DB)})"
                                        + (f"; {f['apart']}" if f["apart"] else "") + "."))
            label = rows[0][1].get("label", fig)
            res.checks.append(PathCheck(f"K5 two methods ({label}, {name})", _worst(words), " ".join(detail),
                                        {ch: {k: f.get(k) for k in ("chain", "bands", "diff", "reason")}
                                         for ch, f in rows}).why(*_M.check_why(_worst(words), members)))
    res.record["chain"] = {"bandStopDb": CHAIN_STOP_DB, "transitionHz": transition,
                           "weightResolutionHz": CHAIN_WEIGHT_RES_HZ, "taps": taps}
    if blocks:
        res.record["remainderBlocks"] = blocks
    res.summary = _summary("Two methods (time-domain chain against band sums)", res)
    return res


# ---------------------------------------------------------------------------------------------------------------------
# K5: the split against the raw capture ([design 8.3]'s standing check; the program's own)
# ---------------------------------------------------------------------------------------------------------------------

def _raw_span(part: _M.Part, ch: str) -> Tuple[np.ndarray, float]:
    """The raw capture over the stretch the grid record covers, and the clock's ratio (capture Hz per DAC Hz)."""
    g = part.grid
    fit = g.fit
    k0 = float(np.asarray(fit.capture_frame(g.start_t)))
    k1 = float(np.asarray(fit.capture_frame(g.start_t + len(g.left) / float(g.fs))))
    x = np.asarray(part.capture.left if ch == "L" else part.capture.right, dtype=float)
    a, b = max(0, int(math.ceil(k0))), min(len(x), int(math.floor(k1)))
    if b - a < 2:
        raise _Dash("the grid's stretch of the capture could not be found", "no-raw-span")
    return x[a:b], float(fit.a[1])


def _k5_split_part(inp: MeasInput, part: _M.Part, ch: str) -> List[Dict[str, Any]]:
    _ready(part)
    edge = _edge(inp, part)
    g = part.grid
    n_grid = len(g.left)
    nb = _C.remainder_block(n_grid, g.fs)
    raw, ratio = _raw_span(part, ch)
    fs = float(part.capture.fs)
    nb_raw = int(round(nb * fs / float(g.fs)))
    if len(raw) < nb_raw:
        raise _Dash("the capture is shorter than one block", "too-short")
    sp = _S.power_average(raw, fs, nb_raw, window="hann", overlap=_S.recommended_overlap("hann"),
                          detrend="record")
    out = [{"band": "band", "label": f"{_hz(LOW_HZ)} to {_hz(edge)}", "split": _bsum(part, ch, LOW_HZ, edge),
            "raw": _S.band_power(sp, LOW_HZ * ratio, edge * ratio)}]
    tones = [lf for lf in part.split.lines.get(ch, []) if lf.line.role == "tone" and lf.line.amp > 0
             and lf.amp_v > 0]
    if tones:
        tone = max(tones, key=lambda x: x.line.amp)
        f0 = float(tone.line.freq)
        _, rem = _C.band_parts(part.split, ch, LOW_HZ, edge, fs=int(g.fs))
        p_tone = 0.5 * tone.amp_v ** 2
        # where the tone's leakage through the raw capture's Hann window falls LEAK_UNDER_NOISE under the noise
        # (HANN_TAIL, from the window's f^-3 sidelobe fall [Heinzel 2002, C.4])
        noise = max(0.5 * rem, 1e-300)
        d_bins = (p_tone * HANN_TAIL / (LEAK_UNDER_NOISE * noise)) ** 0.2
        reach = max(d_bins * sp.bin_hz, _T.GUARD_HZ, (_S.LOBE_BINS["hann"] + 1) * sp.bin_hz)
        segs = [(lo, hi) for lo, hi in ((LOW_HZ, f0 - reach), (f0 + reach, edge)) if hi - lo > sp.bin_hz]
        if segs:
            out.append({"band": "awayFromTone",
                        "label": " and ".join(f"{_hz(lo)} to {_hz(hi)}" for lo, hi in segs) + " (away from the tone)",
                        "split": sum(_bsum(part, ch, lo, hi) for lo, hi in segs),
                        "raw": sum(_S.band_power(sp, lo * ratio, hi * ratio) for lo, hi in segs),
                        "reachHz": reach})
        else:
            out.append({"band": "awayFromTone", "label": "away from the tone",
                        "reason": _sentence(f"the tone's leakage through the Hann window reaches {_hz(reach)} either "
                                            f"side of it, across the whole band")})
    return out


def k5_split(inp: MeasInput) -> Result:
    """K5 [design 10.4] and [design 8.3]'s standing check, the program's own: the coherent-and-remainder band sums
    against a Hann power average (overlapped as [Heinzel 2002, section 10] recommends, through dac.spectra) of the raw
    capture before resampling, over the same stretch of the capture and in blocks as long in time. Two bands per
    part and channel: the whole band (20 Hz to the band-edge, the tone included) and the band away from the tone,
    starting where the tone's leakage through the raw capture's Hann window falls LEAK_UNDER_NOISE under the noise (the
    raw tone is not on a bin; the split reads it as a fitted line). Frequencies on the raw capture are the DAC's times
    the clock's ratio. "confirmed" within SPLIT_AGREE_DB, "failed" when not. Read: every tone part t<n> and zero."""
    res = Result(procedure="checks.k5_split")
    parts = [(n, p) for n, p in inp.parts.items() if TONE_PART.match(n)]
    parts.sort(key=lambda x: int(x[0][1:]))
    if inp.has(IDLE_PART):
        parts.append((IDLE_PART, inp.part(IDLE_PART)))
    if not parts:
        res.readings = [_absent("k5Split:band", "Band sums against the raw capture", "dB", channel=c)
                        for c in CHANNELS]
        res.summary = f"Split against the raw capture: {NOT_MEASURED}."
        return res
    for name, part in parts:
        words, detail, members = [], [], []
        figures: Dict[str, Any] = {}
        for ch in CHANNELS:
            try:
                rows = _k5_split_part(inp, part, ch)
            except _Dash as e:
                res.readings.append(_M.dash(f"k5Split:band:{name}", f"Band sums of {name} against the raw capture",
                                            "dB", e.reason, channel=ch))
                words.append("cannot tell")
                members.append((ch, "cannot tell", e.code))
                detail.append(_sentence(f"{ch}: {e.reason}."))
                continue
            for row in rows:
                key = f"k5Split:{row['band']}:{name}"
                label = f"Band sums of {name} against the raw capture, {row['label']}"
                if "reason" in row:
                    res.readings.append(_M.dash(key, label, "dB", row["reason"], channel=ch))
                    continue
                diff = _db10(row["split"]) - _db10(row["raw"]) if row["split"] > 0 and row["raw"] > 0 else None
                if diff is None:
                    res.readings.append(_M.dash(key, label, "dB", "nothing was read in the band", channel=ch))
                    words.append("cannot tell")
                    members.append((ch, "cannot tell", "empty-band"))
                    continue
                ok = abs(diff) <= SPLIT_AGREE_DB
                words.append("confirmed" if ok else "failed")
                members.append((ch, words[-1], None if ok else "disagree"))
                figures.setdefault(ch, {})[row["band"]] = {"splitDbv": _db10(row["split"]),
                                                           "rawDbv": _db10(row["raw"]), "diffDb": diff}
                res.readings.append(Reading(
                    key=key, label=label, value=diff, unit="dB", channel=ch,
                    notes=(_sentence(f"coherent part and remainder {_db(_db10(row['split']), 'dBV')}; the raw "
                                     f"capture through a Hann window {_db(_db10(row['raw']), 'dBV')}"),
                           f"agree within {_db(SPLIT_AGREE_DB)}" if ok else
                           f"differ by more than {_db(SPLIT_AGREE_DB)}", "the split less the raw capture")))
                detail.append(_sentence(f"{ch}, {row['label']}: {_db(diff, signed=True)}."))
        w5 = _worst(words) if words else "cannot tell"
        res.checks.append(PathCheck(f"K5 split against the raw capture ({name})", w5, " ".join(detail), figures)
                          .why(*(_M.check_why(w5, members) if members else ("no-figure", None))))
    res.summary = _summary("Split against the raw capture", res)
    return res


# ---------------------------------------------------------------------------------------------------------------------
# K8: power and vector averages ([Dunn AN-5 p. 80] describes both; the comparison is the program's own,
# [design 10.4 K8])
# ---------------------------------------------------------------------------------------------------------------------

def averages_verdict(power_v2: float, power_noise_v2: float, vector_v2: float, vector_noise_v2: float) -> str:
    """K8's verdict on one line from its power in the power average (less the noise in its lobe) and the noise there,
    and its power in the vector average and the noise there (V^2). The program's own rule [design 10.4 K8], the
    tolerances starting values of the build:

    - "agree": both show it (SEEN_OVER_NOISE_DB over their noise) and agree within AVERAGES_AGREE_DB;
    - "power only": the power average shows more than the vector average holds (beyond the tolerance, or the vector
      average does not show it although its floor is low enough): part of the line is not locked to the signal (hum,
      an idle tone, the analyzer's own), so it is not the harmonic it seems;
    - "vector only": the vector average shows more than the power average holds although the power average's floor was
      low enough to show it: the vector average holds something the record does not;
    - "deeper": only the vector average shows it, under the power average's floor (averaging in step reaches lower:
      it averages down what is not locked to the signal, [Dunn AN-5 p. 80; design 7.3]);
    - "neither": under the noise in both."""
    seen_mult = 10.0 ** (SEEN_OVER_NOISE_DB / 10.0)
    tol = 10.0 ** (AVERAGES_AGREE_DB / 10.0)
    p_seen = power_v2 > power_noise_v2 * seen_mult
    v_seen = vector_v2 > vector_noise_v2 * seen_mult
    if p_seen and v_seen:
        r = power_v2 / vector_v2
        if r > tol:
            return "power only"
        if r < 1.0 / tol:
            return "vector only"
        return "agree"
    if p_seen:
        return "power only" if vector_v2 * tol < power_v2 else "agree"
    if v_seen:
        # the power average could have shown it: its floor lies under the line by the margin and the tolerance
        return "vector only" if vector_v2 > power_noise_v2 * seen_mult * tol else "deeper"
    return "neither"


VERDICT_WORDS = {
    "agree": "the power and vector averages agree",
    "power only": "the power average shows more than the vector average: part of this line is not locked to the "
                  "signal (hum, an idle tone, the analyzer's own), so it is not the harmonic it seems",
    "vector only": "the vector average shows more than the power average holds: it is not what it seems",
    "deeper": "only the vector average shows it, under the power average's floor, so the power average could not "
              "confirm it (not shown there)",
    "neither": "under the noise in both averages",
}


def _k8_part(part: _M.Part, ch: str, inp: MeasInput) -> List[Dict[str, Any]]:
    tone = _tone(part, ch)
    g = part.grid
    if not g.period or g.periods < 2:
        raise _Dash("the record holds fewer than two of the signal's periods, so there is no vector average", "few-periods")
    f0 = float(tone.line.freq)
    edge = _edge(inp, part)
    x = np.asarray(g.left if ch == "L" else g.right, dtype=float)
    fs = float(g.fs)
    sp = _S.power_average(x, fs, _C.remainder_block(len(x), fs), window="hann",
                          overlap=_S.recommended_overlap("hann"), detrend="record")
    ex = _S.exact(_C.period_average(x, int(g.period)), fs)
    lobe = _S.LOBE_BINS["hann"]

    def pow_line(f: float) -> Tuple[float, float]:
        u = f / sp.bin_hz
        k0, k1 = max(0, int(math.ceil(u - lobe - 1e-9))), min(len(sp.pwr) - 1, int(math.floor(u + lobe + 1e-9)))
        lines = float(np.sum(sp.pwr[k0:k1 + 1]))
        side = int(math.ceil(NOISE_SIDE_HZ / sp.bin_hz))
        idx = np.r_[max(1, k0 - side):max(1, k0 - 1), min(len(sp.pwr), k1 + 2):min(len(sp.pwr), k1 + 2 + side)]
        per_bin = float(np.mean(sp.pwr[idx])) if len(idx) else 0.0
        noise = per_bin * (k1 - k0 + 1)
        return max(lines - noise, 0.0), noise

    def vec_line(f: float) -> Tuple[float, float]:
        k = int(round(f / ex.bin_hz))
        side = max(2, int(math.ceil(NOISE_SIDE_HZ / ex.bin_hz)))
        idx = np.r_[max(1, k - side):max(1, k - 1), min(len(ex.pwr), k + 2):min(len(ex.pwr), k + 2 + side)]
        return float(ex.pwr[k]), (float(np.mean(ex.pwr[idx])) if len(idx) else 0.0)

    p_f, _ = pow_line(f0)
    v_f, _ = vec_line(f0)
    out = []
    for h in range(2, HARMONICS_MAX + 1):
        fh = h * f0
        if fh > edge:
            break
        p, pn = pow_line(fh)
        v, vn = vec_line(fh)
        out.append({"h": h, "hz": fh, "power": p, "powerNoise": pn, "vector": v, "vectorNoise": vn,
                    "powerDbc": _db10(p / p_f) if p > 0 and p_f > 0 else None,
                    "powerFloorDbc": _db10(pn * 10.0 ** (SEEN_OVER_NOISE_DB / 10.0) / p_f) if p_f > 0 else None,
                    "vectorDbc": _db10(v / v_f) if v > 0 and v_f > 0 else None,
                    "vectorFloorDbc": _db10(vn * 10.0 ** (SEEN_OVER_NOISE_DB / 10.0) / v_f) if v_f > 0 else None,
                    "verdict": averages_verdict(p, pn, v, vn), "blockHz": sp.bin_hz, "periods": int(g.periods)})
    return out


def k8_averages(inp: MeasInput) -> Result:
    """K8 [design 10.4]: each harmonic's level from a power average (Hann blocks of the grid record, the lines' lobes
    summed), less the noise in its lobe, against its level from the vector average (the average over the signal's
    periods, read without a window): power and synchronous averaging as [Dunn AN-5 p. 80] describes them. A line
    only one of them shows is flagged as not what it seems (averages_verdict): the power average alone shows what is
    not locked to the signal; the vector average alone, beyond what the power average could hold, shows something the
    record does not. A line the vector average alone shows under the power average's floor is not flagged
    ([design 7.3]: averaging in step reaches lower), which narrows [design 10.4]'s sentence; its reading and the
    check's detail say the power average could not confirm it. Read: every tone part t<n> with two periods or more.
    "confirmed" when every line both show agrees and nothing is flagged, "failed" when a line is flagged, "not shown"
    when no harmonic stood over the noise in either."""
    res = Result(procedure="checks.k8_averages")
    parts = [(n, p) for n, p in inp.parts.items() if TONE_PART.match(n)]
    parts.sort(key=lambda x: int(x[0][1:]))
    if not parts:
        res.readings = [_absent("k8Power", "Harmonic from the power average", "dBc", channel=c) for c in CHANNELS]
        res.summary = f"Power and vector averages: {NOT_MEASURED}."
        return res
    record: Dict[str, Any] = {}
    for name, part in parts:
        words, detail, members = [], [], []
        for ch in CHANNELS:
            if ch not in part.spec.channels:
                continue
            try:
                rows = _k8_part(part, ch, inp)
            except _Dash as e:
                res.readings.append(_M.dash(f"k8Power:{name}", f"Harmonics of {name} by power and vector averages",
                                            "dBc", e.reason, channel=ch))
                words.append("cannot tell")
                members.append((ch, "cannot tell", e.code))
                detail.append(_sentence(f"{ch}: {e.reason}."))
                continue
            record.setdefault(name, {})[ch] = rows
            for row in rows:
                h, verdict = row["h"], row["verdict"]
                vw = VERDICT_WORDS[verdict]
                common = (f"{_hz(row['hz'])}", vw)
                for kind, val, floor, label, how in (
                        ("Power", row["powerDbc"], row["powerFloorDbc"], "power average",
                         f"Hann blocks, {_W.num(row['blockHz'], 'Hz')} a bin, the lobe summed less the noise in it"),
                        ("Vector", row["vectorDbc"], row["vectorFloorDbc"], "vector average",
                         f"the average of {row['periods']} periods, no window")):
                    key, lab = f"k8{kind}:h{h}:{name}", f"Harmonic {h} of {name} from the {label}"
                    if val is not None and floor is not None and val > floor:
                        res.readings.append(Reading(key=key, label=lab, value=val, unit="dBc", channel=ch,
                                                    notes=common + (how,)))
                    elif floor is not None and math.isfinite(floor):
                        res.readings.append(Reading(key=key, label=lab, value=floor, unit="dBc", channel=ch,
                                                    bound="<", notes=common + (how, "not seen over the noise: a "
                                                                                    "bound there")))
                    else:
                        res.readings.append(_M.dash(key, lab, "dBc", "neither a level nor a floor could be read "
                                                    "here", channel=ch))
                if verdict in ("power only", "vector only"):
                    words.append("failed")
                    members.append((ch, "failed", "power-only" if verdict == "power only" else "vector-only"))
                    detail.append(_sentence(f"{ch}, harmonic {h}: {vw}."))
                elif verdict == "agree":
                    words.append("confirmed")
                elif verdict == "deeper":
                    # [design 7.3]: averaging in step reaches lower, so this is not flagged; but K8 could not check it
                    detail.append(_sentence(f"{ch}, harmonic {h}: {vw}."))
            if not any(r["verdict"] in ("agree", "power only", "vector only") for r in rows):
                words.append("not shown")
                members.append((ch, "not shown", "under-noise"))
        if "failed" in words:
            word = "failed"
        elif "confirmed" in words:
            word = "cannot tell" if "cannot tell" in words else "confirmed"
        else:
            word = _worst(words) if words else "cannot tell"
        if word == "confirmed":
            detail.append("Every harmonic both averages show agrees between them.")
        elif word == "not shown":
            detail.append("No harmonic stood over the noise in either average.")
        res.checks.append(PathCheck(f"K8 power and vector averages ({name})", word, " ".join(detail),
                                    {"flagged": [d for d in detail if "not what it seems" in d or "not locked" in d]})
                          .why(*(_M.check_why(word, members) if members else ("no-figure", None))))
    res.record["averages"] = {n: {c: [{k: v for k, v in r.items() if k in ("h", "verdict", "powerDbc", "vectorDbc")}
                                      for r in rows] for c, rows in chs.items()} for n, chs in record.items()}
    res.summary = _summary("Power and vector averages", res)
    return res
