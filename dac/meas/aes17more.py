"""AES17-2020's remaining measurements [design 10.1, with 8.3]: the two tone pairs, gain non-linearity, the two
noise-modulation tests, power-line products, gain stability, phase and group delay, out-of-band noise, the attenuation
of images and overload.

Each procedure follows its clause of AES17-2020, cited in its docstring with every place it departs from the clause or
where the design's errata correct the design's old wording: diff_freq [AES17 6.3.5]; mod_dist [AES17 6.3.6]; both pairs
at the peak of a sine at the maximum input level [design errata E6]; gain_nonlinearity [AES17 6.3.7]; signal_mod_noise
[AES17 6.4.4]; noise_mod_low [AES17 6.4.5; design errata E2, E3, E17]; power_line [AES17 6.5.1]; gain_stability
[AES17 6.2.5; design errata E9]; phase_delay [AES17 6.8.3, 6.8.4]; oob_noise [AES17 6.4.3, 5.2.6; design errata E10];
images [AES17 6.6.7]; overload [AES17 6.6.8]. Frequency-domain band-passes are [AES17 5.2.10] of a stated width, which
[design errata E4] says is no departure where the clause allows one; the three-times rule is [AES17 5.2.11]. The
statistics of what unchanging noise would read (band_dof, range_quantile) are the program's own working of textbook
results, and the rectifier of [AES17 6.4.4] worked band by band is the design's envelope [design 10.1, its review K]
with the program's own addition of the bands about the tone's odd multiples.

Every procedure is `def name(inp: MeasInput) -> Result` and reads only the parts it names [design 7.6]; a part not
played gives a dash with the reason "not measured in this run". Levels are read on the DAC's grid from the split of
[design 8.3]: band sums are the coherent lines read without a window plus the remainder through one
(dac.clock.coherent.band_sum); hum and other noise come from the remainder alone.

Names follow [design 0, rule 3]: a reading carries "AES17 <clause>" only when every clause it rests on was met as
written; otherwise it is "by the method of AES17 <clause>" and lists its departures by clause. The run's departures come
from dac.meas.aes17.run_departures, the one function both modules word them with (an unstated power supply [AES17 4.2],
a volume control at maximum [AES17 6.2.1], an undithered stimulus or one dithered at another length than the DAC's input
word length, else than the path's width where that length is not known [AES17 5.1.3], a capture under 192 kHz behind an
in-band sum [AES17 5.2.5], a band-edge other than 20 kHz at 44.1 or 48 kHz [AES17 4.3], the notch's Q [AES17 5.2.8],
levels re full scale when L1 is not known [AES17 6.2.1]); then the analyzer's margin [AES17 5.2.11] where the analyzer's
own figure is not three times clear or not known, and each test's own. Three tests are never under the standard's name:
out-of-band noise ([AES17 6.4.3], in part: the high-pass reaches 0.45 of the capture rate), image products
([AES17 6.6.7], in part: its high-pass sum reaches as far) and phase and group delay
([AES17 6.8.3, 6.8.4]: a reading of [AES17 6.8.1], with no triggered capture). Every result's record states once, under
"aes17Notes", the dBFS reference and the dither generator (dac.meas.aes17.AES17_NOTES; [design errata, "Full scale"]).

Choices this module makes where the design leaves room, each a named constant below:
- [AES17 6.3.7] reads the tone in a third-octave band about it: a sum of bins over a stated width, the frequency-domain
  band-pass the clause allows [AES17 5.2.10] at 231 Hz, under its 500 Hz. It stops at the first step whose tone stands
  within 5 dB of the idle channel noise of [AES17 6.4.2] (dither alone, 20 Hz to the band-edge,
  CCIR-RMS). Without the digital-zero part the noise under the lowest step's tone stands in for it, and a note says so.
- [AES17 6.4.4]'s envelope is |z| of the analytic signal z of the band SIGMOD_ENVELOPE_HALF_HZ either side of the tone.
  As the RMS envelope |z| / sqrt(2) times 2 sqrt(2) / pi it is (2 / pi) |z|, what a full-wave rectifier leaves in its
  low band from that band, without the harmonics of twice the tone that rectifying samples folds back [design 10.1, its
  review K]. The rectifier sees the whole output, so the band as wide about each odd multiple of the tone within the
  capture's reach is added, beaten with the rectifier's switching (envelope()): a spur by three times the tone reaches
  the bands as it would through the clause's rectifier. Its third-octave bands are given in dB re the level of the tone itself (its fitted line's RMS), as [AES17 6.4.4] asks, not
  re the rectified mean.
- [AES17 6.4.5] prints beside its figure what unchanging noise would read: the highest-over-lowest ratio that the
  largest across the frequencies read stays under NOISE_MOD_CONFIDENCE of the time, from the bands' degrees of freedom
  as the spectrum was really read (band_dof). With the ideal 2 B T degrees of freedom, four levels and 21 frequencies
  that is 1.83 dB for 1.4 s readings and 0.279 dB for 60 s, where [design 10.1] quotes 1.7 and 0.25 dB and
  [design errata E17] gives 1.83 and 0.28 dB. The figure printed is for the levels and degrees of freedom really read:
  the default 24-bit run at 48 kHz reads nine levels (-40 to -120 dB re L1, the first whose tone is under the idle
  noise) at about 340 degrees of freedom a band, about 1.9 dB. Only the levels down to and including the first whose
  tone is under the idle channel noise are read ([AES17 6.4.5]'s iteration ends there); one played after it is said in
  the notes and not read. Each frequency's lowest reading is judged against the analyzer's own noise in its 100 Hz band
  [AES17 5.2.11]: within the margin the ratio is a ">" bound, since unchanging noise added to every level can only
  shrink it.
- [AES17 6.5.1]'s bands are frequency-domain band-passes [AES17 5.2.10] half the mains frequency wide (25 Hz at 50 Hz),
  the widest the clause allows, at each of the first five multiples; every figure states the width. Each band and their
  sum are judged by the three-times rule [AES17 5.2.11] against the analyzer's own power-line figure, which the
  characterisation reads in the same bands from its shorted-input records (a figure the table of [design 7.6] does not
  list: the program's own addition), as vectors ([design 11.2]: the analyzer's pickup and the DAC's lie at the same
  mains multiples): verified three times clear, an interval nearer, a "<" bound at the sum where the reading is no
  larger than the analyzer's. Without that figure (no characterisation of the range and capture rate, or one made before
  the figure was read) they are "not judged" and say what would supply it.
- [AES17 6.2.5] reads the tone in the same third octave: a band-pass for a noisy device, which [AES17 5.2.9] allows
  where it is noted, so it carries a note with its width and no departure.
- [AES17 6.4.5]'s bands of 100 Hz are the frequency-domain band-pass the clause allows [AES17 5.2.10], no wider than its
  100 Hz, read from the coherent lines and the remainder alike with the 41 Hz line alone taken out: the tone's harmonics
  stay in, as both of the clause's filters leave them [design errata E3]. The idle channel noise (the part "zero") is
  measured first, and levels that stop before the tone is under it depart by [AES17 6.4.5; design errata E2].
- A part played away from the clause's frequency, level (re L1) or step is a departure by that clause, and
  [AES17 6.6.7]'s sweep short of 20 Hz to the band-edge or wider in its steps than a third of an octave departs by
  [AES17 6.6.7; design errata E5].
"""
from __future__ import annotations

import dataclasses
import functools
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import filters as _F
from dac import grid as _G
from dac import spectra as _S
from dac import standing as _ST
from dac import text as _W
from dac import thresholds as _T
from dac.clock import coherent as _C
from dac.meas import aes17 as _A17
from dac.meas import grid_why
from dac.model import NOT_MEASURED, MeasInput, Part, Reading, Result, Series, Standing, dash
from dac.signals import tones as _TN

# ---- constants, each with its clause ---------------------------------------------------------------------------------

NOT_ANALYSED = "the part was not analysed onto the DAC's grid"   # the dash's words; the runner's reason follows
DIFF_BAND_HZ = 500.0              # [AES17 6.3.5]: bands 500 Hz wide at the difference products (2, 16, 22 kHz)
PAIR_LEVEL_DB = 0.0               # [AES17 6.3.5, 6.3.6; design errata E6]: the pair's peak is a sine's peak at L1 (its
                                  # level, as [design 9.1] sets a
                                  # pair's, is 0 dB re L1)
MOD_BAND_HZ = 40.0                # [AES17 6.3.6]: bands of 40 Hz at most at the sidebands (7952, 8034 Hz)
LIN_REF_DB = -5.0                 # [AES17 6.3.7]: the reference step, dB re L1
LIN_STEP_DB = 5.0                 # [AES17 6.3.7]: steps of 5 dB down
LIN_STOP_OVER_IDLE_DB = 5.0       # [AES17 6.3.7]: the steps end when the tone in its band is within this of the idle
                                  # noise
# A tone's level read in a third octave about it (edges a sixth either side; the width the program's own): the
# frequency-domain band-pass of [AES17 6.3.7, 5.2.10], and the band-pass for a noisy device of [AES17 6.2.5, 5.2.9],
# noted [design errata E4].
LEVEL_BAND_HALF = 2.0 ** (1.0 / 6.0)
LIN_BAND_MOST_HZ = 500.0          # [AES17 6.3.7]: a frequency-domain band-pass no wider than this
IDLE_WEIGHT = "CCIR-RMS"          # [AES17 6.4.2, 5.2.7]: idle channel noise is weighted
SIGMOD_BANDS_HZ = (50.0, 500.0)   # [AES17 6.4.4]: third-octave bands from 50 to 500 Hz
SIGMOD_ENVELOPE_HALF_HZ = 1000.0  # [design 10.1, its review K]: the band about the tone the envelope is taken from,
                                  # either side; an assumption (the design asks only that it be stated): wide enough for
                                  # the 500 Hz band's upper edge (561 Hz), far from twice the tone; the same width about
                                  # each odd multiple of the tone (envelope())
SIGMOD_SCALE = 2.0 * math.sqrt(2.0) / math.pi   # [design 10.1]: the RMS envelope to what a full-wave rectifier gives
                                  # (a rectified sine's mean is 2 / pi of its peak, a textbook result)
SIGMOD_ENVELOPE_RATE_HZ = 4000.0  # the envelope is formed at about this rate (it holds nothing above the half band; the
                                  # program's own)
NOISE_MOD_FROM_HZ = 200.0         # [AES17 6.4.5]: every third-octave frequency from 200 Hz
NOISE_MOD_BAND_HZ = 100.0         # [AES17 6.4.5]: frequency-domain band-passes [AES17 5.2.10] of 100 Hz at most
NOISE_MOD_CONFIDENCE = 0.95       # [design 10.1, its review K; design errata E17]: the expectation printed is what
                                  # unchanging noise stays under this often (95 %, as E17 has it)
POWER_LINE_ORDERS = _T.MAINS_ORDERS   # [AES17 6.5.1]: the first five multiples of the mains frequency
# [AES17 6.5.1]: a frequency-domain band-pass [AES17 5.2.10] at each multiple, no wider than half the mains frequency;
# the widest allowed, so the most of each product's skirt is kept [design errata E4].
POWER_LINE_BAND_SHARE = 0.5
POWER_LINE_OWN_UNKNOWN = ("AES17 5.2.11: the analyzer's own power-line figure is not known for this input range and "
                          "capture rate: no characterisation holds it (characterising the analyzer reads it from its "
                          "shorted inputs, 7.6)")
POWER_LINE_OWN_OLDER = ("AES17 5.2.11: the analyzer's own power-line figure is not known: its characterisation was "
                        "made before that figure was read, and a new characterisation (inputs shorted, 7.6) would "
                        "supply it")
POWER_LINE_OWN_AT_INPUTS = ("AES17 5.2.11: the analyzer's own power-line figure is known only at its inputs, and this run "
                            "did not save whether a preamplifier or an attenuator was connected")
# why the analyzer's own noise above the audio band is not known, after what it says of it (_own_high_noise): the page finds
# each again by these words (app.present_pages.OWN_NOISE_WHY)
HIGH_NOISE_AT_INPUTS = ("is known only at its inputs, because this run did not save whether a preamplifier or an attenuator was "
                        "connected. It may account for all of this figure")
HIGH_NOISE_OLDER = ("is not known, so it may account for all of this figure. The characterisation was made with a version that "
                    "did not measure it. Run the shorted-input step of the characterisation again")
HIGH_NOISE_UNKNOWN = ("is not known, so it may account for all of this figure: it is not characterised for this input range and "
                      "capture rate. The shorted-input step of the characterisation measures it")
BAND_MIN_BINS = 8                # a narrow band is read with bins at least this many to its width, the record allowing
                                 # (the program's own, so a band of fixed width in hertz holds several bins,
                                 # [AES17 B.5.1])
STAB_HOUR_S = 3600.0              # [AES17 6.2.5]: an hour straight after warm-up ...
STAB_GAP_S = 60.0                 # ... read at most a minute apart (the hour judged on the span plus one interval,
                                  # [design errata E9])
PHASE_LEVEL_DB = -20.0            # [AES17 6.8.3]: the signal at -20 dB re L1 (a multitone's level: a sine's of the same
                                  # peak)
PHASE_FIT_FROM_HZ = _G.AES17_LOW_HZ   # [design 10.1; AES17 6.8.3, 6.8.4]: the straight line is fitted from 20 Hz to the
                                  # band-edge, every tone weighted alike (the range and weighting are the design's: the
                                  # clause asks for "a linear fit")
IMAGES_HP_FROM_HZ = 24000.0       # [design 10.1, its review I; AES17 6.6.7]: the high-pass sum starts no higher than
                                  # 24 kHz, under the 26 kHz of [AES17 5.2.6], where the clause sets no response: noted
IMAGES_HP_EDGE_SHARE = IMAGES_HP_FROM_HZ / _T.UPPER_BAND_EDGE_HZ   # ... and for another band-edge at the same share
                                  # over it (1.2), as [AES17 5.2.6] scales its own start (1.3 times the band-edge); the
                                  # share is the program's own
IMAGES_NOTCH_Q = _F.NOTCH_Q_RANGE[1]   # [design 10.1; AES17 6.6.7]: the notch second-order at the high-Q end of the
                                  # range of [AES17 5.2.8]
OVERLOAD_OVER_DB = 3.0            # [AES17 6.6.8]: 997 Hz at 3 dB over L1 ...
OVERLOAD_MIN_UNDER_FS_DB = 3.0    # [design 10.1]: ... only for a DAC whose L1 is this far or more under full scale (the
                                  # design's condition: a DAC with L1 at full scale can't be played 3 dB over it)
OVERLOAD_ROLLOVER_DB = 20.0 * math.log10(0.2)   # [AES17 6.6.8]: THD+N over 20 % (-14 dB) strongly indicates rollover
LIN_FREQ_HZ = _G.AES17_REF_HZ     # [AES17 6.3.7, 6.2.5, 6.6.7] (reference), [AES17 6.6.8]: the tone at 997 Hz
NOISE_MOD_FREQ_HZ = 41.0          # [AES17 6.4.5]: the tone ...
NOISE_MOD_TOP_DB = -40.0          # ... from -40 dB re L1 ...
NOISE_MOD_STEP_DB = 10.0          # ... down in 10 dB steps
STAB_LEVEL_DB = -6.0              # [AES17 6.2.5]: 997 Hz at -6 dB re L1
IMAGES_LEVEL_DB = -20.0           # [AES17 6.6.7]: the reference and the sweep at -20 dB re L1 ...
IMAGES_STEP_RATIO = 2.0 ** (1.0 / 3.0)   # ... the sweep in third-octave steps (dac.grid checks the sweep)
AS_ASKED_LEVEL_DB = _A17.LEVEL_TOL_DB + 1e-9   # a part played further than this from the clause's level is a departure:
                                  # a digital generator's accuracy in level [AES17 5.1.4], as in dac.meas.aes17
                                  # ([design 0, rule 3])
AS_ASKED_FREQ_SHARE = 0.01        # ... and further than this share from its frequency (a tone is moved onto the
                                  # signal's period by far less, [design 5.1]; well inside the clause's own 0.05 %
                                  # generator accuracy for a tone that is not moved [AES17 5.1.4])
GENERATOR_FREQ_SHARE = 0.05e-2    # [AES17 5.1.4]: the generator sets a frequency within 0.05 %: a signal modulation
                                  # tone further than this from 0.4999 of the band-edge set is another signal
                                  # [AES17 6.4.4] (the loop moves a tone by a tenth of this at most, dac.grid)

UNIT_DB = "dB"
UNIT_DBV = "dBV"


# ---- small arithmetic ------------------------------------------------------------------------------------------------

def _db10(p: float) -> Optional[float]:
    """10 log10 of a power ratio or V^2; None when it is not a positive finite number."""
    try:
        p = float(p)
    except (TypeError, ValueError):
        return None
    if not (p > 0.0 and math.isfinite(p)):
        return None
    return 10.0 * math.log10(p)


def _k(v: float) -> str:
    """A number for a machine key: whole numbers without a point (-80, 1000), else up to three decimals."""
    v = float(v)
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.3f}".rstrip("0").rstrip(".")


def _num_of(name: str, prefix: str) -> Optional[float]:
    """The number in a part's name after its family's prefix ("lin:-80" -> -80.0); None when there is none."""
    rest = name[len(prefix):].split(":")[0]
    try:
        v = float(rest)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _dac(inp: MeasInput) -> Dict[str, Any]:
    return dict(inp.settings.get("dac") or {})


def _band_edge(inp: MeasInput) -> float:
    v = _dac(inp).get("bandEdge")
    return float(v) if v else _T.UPPER_BAND_EDGE_HZ


def _mains(inp: MeasInput) -> Tuple[float, Optional[str]]:
    """The project's mains frequency and, when it was not given, the note saying what was assumed."""
    v = inp.settings.get("mainsHz")
    if v:
        return float(v), None
    m = _T.MAINS_HZ[0]
    return m, f"The project's mains frequency was not given: {_W.num(m, 'Hz')} assumed."


def _channels(part: Part) -> List[str]:
    chans = str(getattr(part.spec, "channels", "LR") or "LR")
    return [c for c in ("L", "R") if c in chans] or ["L", "R"]


def _not_ready(part: Part) -> Optional[str]:
    """Why the part can't be read on the grid, or None when it can. A capture that reached the analyzer's full scale
    is not read: the analyzer's own clipping would pass for the DAC's [design 7.2 item 1]."""
    if part.capture.overloaded:
        return "the analyzer's input was overloaded on this capture"
    if part.grid is None or part.split is None:
        why = grid_why(part)
        return f"{NOT_ANALYSED}: {why}" if why else NOT_ANALYSED
    return None


def _none_ready(what: str, parts: Dict[str, Part]) -> str:
    """`what`, with the reason for the first part that has one (none of `parts` could be read on the grid): an overload
    of the analyzer's input on any of them [design 7.2 item 1], else the runner's."""
    for p in sorted(parts.values(), key=lambda p: not p.capture.overloaded):
        why = _not_ready(p) if p.capture.overloaded else grid_why(p)
        if why:
            return f"{what}: {why}"
    return what


def _tones(part: Part, ch: str) -> List[float]:
    """The frequencies sent as tones on that channel, lowest first."""
    seen = {}
    for ln in getattr(part.sent, "lines", ()) or ():
        if ln.channel == ch and ln.role == "tone" and ln.amp > 0 and ln.freq > 0:
            seen.setdefault(round(float(ln.freq), 6), float(ln.freq))
    return sorted(seen.values())


def _fit_amp(part: Part, ch: str, f: float, role: Optional[str] = None) -> Optional[float]:
    """The fitted peak volts of the line at f on a channel (the coherent part), or None when it is not on the list."""
    best = None
    for lf in part.split.lines.get(ch, []):
        if abs(float(lf.line.freq) - f) <= max(1e-6, 1e-9 * f) and (role is None or lf.line.role == role):
            best = lf
            break
    return None if best is None else float(best.amp_v)


def _fs(part: Part) -> int:
    return int(part.grid.fs)


def _reach(part: Part) -> float:
    """The highest frequency a sum can be read to: 0.45 of the capture rate (dac.filters.highpass_top), and below
    half the grid's rate."""
    return min(_F.highpass_top(part.capture.fs), _fs(part) / 2.0)


def _band(part: Part, ch: str, lo: float, hi: float, *, weight: str = "none", notch=None,
          n: Optional[int] = None, lowpass: bool = False) -> float:
    """The band sum from lo to hi; lowpass True where the band is AES17's standard low-pass from 20 Hz to the
    band-edge, flat through both ends [AES17 5.2.5] (dac.clock.coherent.band_sum's lowpass)."""
    return _C.band_sum(part.split, ch, lo, hi, fs=_fs(part), weight=weight, notch=notch, n=n, lowpass=lowpass)


def _block(part: Part, ch: str, width_hz: float) -> Optional[int]:
    """The remainder's block length for a band this narrow: band_sum's own, made longer (a power of two the record
    still holds) while a bin is wider than the band over BAND_MIN_BINS. None keeps band_sum's own."""
    n_rec = len(part.split.remainder[ch])
    fs = _fs(part)
    n = _C.remainder_block(n_rec, fs)
    base = n
    while fs / n > width_hz / BAND_MIN_BINS and 2 * n <= n_rec:
        n *= 2
    return None if n == base else n


def _note_block(blocks: Dict[str, Dict[str, List[int]]], name: str, ch: str, n: Optional[int]) -> Optional[int]:
    """Keep a block length other than band_sum's own for the record's "remainderBlocks" {part: {channel: [blocks]}}, so
    the run's record states the averages this reading rests on [design F4/F5 5]; n passes through."""
    if n is not None:
        got = blocks.setdefault(name, {}).setdefault(ch, [])
        if int(n) not in got:
            got.append(int(n))
    return n


def _level_band(f: float, edge: Optional[float] = None) -> Tuple[float, float]:
    lo, hi = f / LEVEL_BAND_HALF, f * LEVEL_BAND_HALF
    return lo, (hi if edge is None else min(hi, edge))


def _level_band_words(f: float) -> str:
    """The band a tone's level is read in, with its width ([AES17 5.2.10]: a frequency-domain band-pass's width is
    stated)."""
    lo, hi = _level_band(f)
    return (f"{_W.num(lo, 'Hz')} to {_W.num(hi, 'Hz')}, {_W.num(hi - lo, 'Hz')} wide (a third octave about the tone, "
            f"as a sum of bins)")


def _tone_dbv(part: Part, ch: str, f: float) -> Optional[float]:
    """A tone's level read in a third octave about it (coherent line plus the noise in the band), dBV."""
    lo, hi = _level_band(f, _reach(part))
    return _db10(_band(part, ch, lo, hi))


def _rem_spec(part: Part, ch: str, n: Optional[int] = None) -> _S.Spec:
    """The remainder's power average exactly as band_sum reads it (window Hann at its recommended overlap,
    [Heinzel 2002, §10]; [design 7.3])."""
    r = np.asarray(part.split.remainder[ch], dtype=float)
    fs = _fs(part)
    nb = _C.remainder_block(len(r), fs) if n is None else int(n)
    return _S.power_average(r, fs, nb, window="hann", overlap=_S.recommended_overlap("hann"), detrend="record")


# ---- names, departures and standings [design 0, rule 3; 11.1 to 11.3] ----------------------------------------------

def _general_departures(inp: MeasInput, *parts: Optional[Part], lowpass: bool = True, notch: bool = False,
                        levels: bool = True, low_level: bool = False) -> List[str]:
    """The departures every reading here carries when they hold ([design 10.1]'s list of shortfalls): dac.meas.aes17's
    run_departures, the one function both modules word them with, over each part the reading rests on (once each).
    lowpass: the reading is a sum of bins in the audio band, which a capture under 192 kHz may fold into [AES17 5.2.5];
    notch: it uses the setting's notch [AES17 5.2.8]; levels: its clause sets the level re L1 ([AES17 6.4.4]'s is re
    full scale); low_level: [AES17 6.3.7] or [AES17 6.4.5] (kept for callers; [AES17 5.1.3]'s input word length is
    judged on every reading)."""
    ps = [p for p in parts if p is not None] or [None]
    out: List[str] = []
    for p in ps:
        for d in _A17.run_departures(inp, p, lowpass=lowpass, notch=notch, levels=levels, low_level=low_level):
            if d not in out:
                out.append(d)
    return out


def _with_notes(res: Result) -> Result:
    """The result's record states once what every AES17 result does (dac.meas.aes17.AES17_NOTES, [design 11.1])."""
    res.record["aes17Notes"] = list(_A17.AES17_NOTES)
    return res


def _named(clause: str, departures: Sequence[str], *, in_part: bool = False, reading_of: bool = False) -> str:
    """The claim in its canonical words (dac.meas.aes17.claim): a reading of the clause, its method in part, its
    method, or its full name when nothing departed."""
    if reading_of:
        return _A17.claim(clause, _A17.CLAIM_READING)
    if in_part or departures:
        return _A17.claim(clause, _A17.CLAIM_METHOD, in_part=in_part)
    return _A17.claim(clause, _A17.CLAIM_FULL)


def _margin_departure(st) -> Optional[str]:
    if st is None or st.word == "verified":
        return None
    if st.word == "not judged":
        return "AES17 5.2.11: the analyzer's own figure for this reading is not known"
    return "AES17 5.2.11: the analyzer is not three times better than this figure"


def _finish(r: Reading, clause: str, base_deps: Sequence[str], *, own_db: Optional[float] = None,
            kind: Optional[str] = None, larger_is_better: bool = False, in_part: bool = False,
            reading_of: bool = False, margin_words: Optional[str] = None) -> Reading:
    """The reading judged against the analyzer's own figure (kind given; or a standing the caller set) and named
    under [design 0, rule 3]. margin_words, when given, is the [AES17 5.2.11] departure in place of the general
    one."""
    deps = list(base_deps) + list(r.departures)
    if kind is not None and not r.is_dash:
        r = _ST.judged(r, own_db, kind=kind, larger_is_better=larger_is_better)
    if not r.is_dash and r.standing is not None:
        md = _margin_departure(r.standing)
        if md:
            deps.append(margin_words or md)
    seen = []
    for d in deps:
        if d not in seen:
            seen.append(d)
    r.departures = tuple(seen)
    # a dash claims nothing (nothing was read to meet the clause), as dac.meas.aes17 names its dashes; the label
    # carries the claim made and no other ([design 0, rule 3]: the raw labels here name no clause)
    r.named = "" if r.is_dash else _named(clause, seen, in_part=in_part, reading_of=reading_of)
    r.label = _A17.labelled(r.label, r.named)
    return r


def _companion(r: Reading, base_deps: Sequence[str]) -> Reading:
    """A reading of the program's own beside a clause's figure: it keeps the run's and the part's departures as its
    qualifications but carries no clause name, since the clause does not ask for it [design 0, rule 3]."""
    seen: List[str] = []
    for d in list(base_deps) + list(r.departures):
        if d not in seen:
            seen.append(d)
    r.departures = tuple(seen)
    r.named = ""
    r.label = _A17.labelled(r.label, "")
    return r


def _value(key: str, label: str, value: Optional[float], unit: str, ch: str, *, reason: str,
           notes: Sequence[str] = (), bound: Optional[str] = None, departures: Sequence[str] = ()) -> Reading:
    """A number, or a dash with the reason when there is no finite figure."""
    if value is None or not math.isfinite(float(value)):
        return dash(key, label, unit, reason, channel=ch, notes=tuple(notes), departures=tuple(departures))
    return Reading(key=key, label=label, value=float(value), unit=unit, channel=ch, bound=bound,
                   notes=tuple(notes), departures=tuple(departures))


def _absent(res: Result, key: str, label: str, unit: str, reason: str) -> Result:
    label = _A17.labelled(label, "")
    res.readings.append(dash(key, label, unit, reason))
    res.summary = f"{label}: {reason}."
    return _with_notes(res)


def _characterisation(inp: MeasInput):
    if not inp.analyzer:
        return None
    from dac.capture import own_figures            # the [design 7.6] figures; imported here so the module loads lightly
    try:
        return own_figures(inp.analyzer, inp.settings)
    except (KeyError, TypeError, ValueError):
        return None


def _own_noise_dbv(inp: MeasInput, part: Part, ch: str, width_hz: float) -> Optional[float]:
    """The analyzer's own noise in a band of width_hz, from its 20 Hz to 20 kHz figure taken as white [design 7.6]. None
    without a characterisation of this range and capture rate."""
    cz = _characterisation(inp)
    if cz is None:
        return None
    v = cz.own_noise(part.capture.input_range, part.capture.fs, ch)
    if v is None or width_hz <= 0:
        return None
    return float(v) + 10.0 * math.log10(width_hz / (_T.UPPER_BAND_EDGE_HZ - _G.AES17_LOW_HZ))


def _own_mains(inp: MeasInput, part: Part, ch: str, mains: float) -> Tuple[Optional[List[float]], Optional[str]]:
    """The analyzer's own power-line figure for [AES17 6.5.1], to judge by [AES17 5.2.11] (read by the characterisation
    from its shorted-input records, an addition of the program's own to the table of [design 7.6]): (its levels in the
    five bands on the part's input range and capture rate at this mains frequency, from the characterisation's
    shorted-input records, None), or (None, the [AES17 5.2.11] departure saying why it is not known: no characterisation
    holds it, or the one there was made before the figure was read). "Made before" only when it holds the shorted-input
    noise for this range and rate but no power-line figure at all: a new characterisation whose shorted step never ran
    (or whose noise rows were all refused) holds neither, and was not made before the figure existed."""
    cz = _characterisation(inp)
    if cz is None:
        return None, POWER_LINE_OWN_UNKNOWN
    if not cz.gain_known(ch):
        return None, POWER_LINE_OWN_AT_INPUTS
    rng, fs = part.capture.input_range, part.capture.fs
    own = cz.own_mains(rng, fs, ch, mains)
    if own is not None and len(own) >= POWER_LINE_ORDERS and all(math.isfinite(o) for o in own):
        return list(own[:POWER_LINE_ORDERS]), None
    older = not cz.mains_dbv and cz.own_noise(rng, fs, ch) is not None
    return None, (POWER_LINE_OWN_OLDER if older else POWER_LINE_OWN_UNKNOWN)


def _own_high_noise(inp: MeasInput, part: Part, ch: str, lo: float, hi: float) -> Tuple[Optional[float], Optional[str]]:
    """The analyzer's own noise from lo to hi hertz, above the audio band, for [AES17 6.4.3], to judge by [AES17 5.2.11]
    (read by the characterisation from its shorted-input records, an addition of the program's own to the table of
    [design 7.6]), at the device (dac.capture.Characterisation.at_device). (dBV, None), or (None, the [AES17 5.2.11]
    departure saying why it is not known, as _own_mains's)."""
    cz = _characterisation(inp)
    rng, fs = part.capture.input_range, part.capture.fs
    own = None if cz is None else cz.own_high_noise(rng, fs, ch, lo, hi)
    if own is not None:
        return own, None
    if cz is not None and not cz.gain_known(ch):
        why = HIGH_NOISE_AT_INPUTS
    elif cz is not None and not cz.high_noise_dbv and cz.own_noise(rng, fs, ch) is not None:
        why = HIGH_NOISE_OLDER
    else:
        why = HIGH_NOISE_UNKNOWN
    return None, (f"AES17 5.2.11: the analyzer's own noise from {_W.num(lo / 1000.0, 'kHz')} to "
                  f"{_W.num(hi / 1000.0, 'kHz')} {why}")


def _l2_here(inp: MeasInput, part: Part, say: str = "") -> Tuple[Optional[float], str, List[str]]:
    """L2 (the maximum output level, [design 9.1]) in dBV, put on the input range this part was read on by the
    characterised steps between that and the range L2 is on (aes17.l2_on_range), its note, and the [AES17 5.2.11]
    departure where a step is not characterised and the two are compared as read. say: the note's first words in place of
    "dB re L2, ..." (it holds "{l2}" for L2 in volts). (None, "", []): L2 is not known."""
    if inp.l2_v is None or not inp.l2_v > 0:
        return None, "", []
    cz, rng, l2 = _characterisation(inp), int(part.capture.input_range), float(inp.l2_v)
    v, words = _A17.l2_on_range(inp, cz, part, "", l2, say.format(l2=_W.num(l2, "V")) if say else
                                f"dB re L2, {_W.num(l2, 'V')} ({_W.db(20.0 * math.log10(l2), 'dBV')})")
    deps: List[str] = []
    if _A17.l2_step_db(inp.record, cz, rng, "") is None:
        basis = _A17.l2_basis_of(inp.record, "")
        deps = [_A17.l2_unplaced_departure(inp.record, "")] if basis is None else _A17._as_read_departures([basis, rng], [rng], int(basis))
    return 20.0 * math.log10(v), words, deps


def _re_l2(l2: Tuple[Optional[float], str, List[str]], key: str, label: str, dbv: Optional[float], ch: str,
           notes: Sequence[str]) -> Reading:
    """The same level in dB re L2 (l2: _l2_here's, for the part it was read on), or a dash when L2 is not known."""
    l2_dbv, words, deps = l2
    if l2_dbv is None:
        return dash(key, label, UNIT_DB, "L2, the maximum output level, is not known", channel=ch)
    if dbv is None:
        return dash(key, label, UNIT_DB, "nothing measurable in the band", channel=ch)
    return Reading(key=key, label=label, value=dbv - l2_dbv, unit=UNIT_DB, channel=ch,
                   notes=tuple(notes) + (words,), departures=tuple(deps))


def _level_ref_note(inp: MeasInput) -> str:
    if inp.l1_dbfs is None:
        return "Levels in dB re L1; L1 is not known, so they are dB re full scale."
    return f"Levels in dB re L1, {_W.db(inp.l1_dbfs, 'dBFS')}."


# ---- was the part played as the clause asks? [design 0, rule 3] ------------------------------------------------------

def _re_l1(inp: MeasInput, part: Part, ch: Optional[str] = None) -> Optional[float]:
    """The part's level as sent on channel ch (None: the louder one), dB re L1 (re full scale when L1 is not known, as the
    run plays it then, [AES17 6.2.1]): the signal's own line, else the level stated; None when the part's description
    carries no level."""
    lvl = getattr(part.spec, "level", None)
    if lvl is None:
        return None
    sent = _played_dbfs(part, ch)
    # (the line's amplitude gives a level back to some 1e-15 dB: one that is the level stated is printed and drawn as it)
    return (float(lvl) if sent is None or abs(sent - float(lvl)) < 1e-9 else sent) - float(inp.l1_dbfs or 0.0)


def _step_at(inp: MeasInput, part: Part, ch: str, name_db: float, clause: str, what: str) -> Tuple[float, List[str]]:
    """Where a step named name_db (dB re L1) stands: at the level sent on channel ch, which is what its output is held
    against [AES17 5.1.4], at its name where no level is known; and the departure where that is not the level it is named
    by, within the clause's accuracy, or is not known."""
    sent = _played_dbfs(part, ch)
    v = _re_l1(inp, part, ch) if sent is None else sent - float(inp.l1_dbfs or 0.0)
    if v is None:
        return float(name_db), [_W.minus(f"AES17 {clause}: the actual level of the {_W.db(name_db)} {what} is not known")]
    if abs(v - name_db) > AS_ASKED_LEVEL_DB:
        return v, [_W.minus(f"AES17 {clause}: the {_W.db(name_db)} {what} was sent at {_A17._off_db(v, name_db)} re L1")]
    return float(name_db) if abs(v - name_db) < 1e-9 else v, []


def _played_freq(part: Part) -> Optional[float]:
    """The frequency the part's description asks for, else its lowest tone on either channel; None when neither."""
    f = getattr(part.spec, "freq", None)
    if f:
        return float(f)
    tones = [float(ln.freq) for ln in getattr(part.sent, "lines", ()) or () if ln.role == "tone" and ln.amp > 0]
    return min(tones) if tones else None


def _played_dbfs(part: Part, ch: Optional[str] = None) -> Optional[float]:
    """The level the part's signal was sent at on channel ch (None: the louder one), dBFS, by its own line list
    (dac.meas.aes17.sent_dbfs); None where it holds none."""
    return _A17.sent_dbfs(part, ch)


def _as_asked(clause: str, what: str, inp: MeasInput, part: Part, *, freq_hz: Optional[float] = None,
              level_db: Optional[float] = None) -> List[str]:
    """Departures where a part was played away from the clause's frequency or level (re L1) on any channel it drives, the
    level sent and the one stated both held to it, or at a level not stated: the program's own check
    [design 0, rule 3]."""
    out = []
    if freq_hz is not None:
        f = _played_freq(part)
        if f is not None and abs(f / freq_hz - 1.0) > AS_ASKED_FREQ_SHARE:
            out.append(f"AES17 {clause}: {what} at {_W.num(f, 'Hz')}, not {_W.num(freq_hz, 'Hz')}")
    if level_db is not None:
        by = {c: _re_l1(inp, part, c) for c in _channels(part)}
        stated = getattr(part.spec, "level", None)
        if stated is None:
            out.append(_W.minus(f"AES17 {clause}: {what}'s level is not stated, so it can't be checked against {_W.db(level_db)} "
                                f"re L1"))
        else:
            by = {c: max(v, float(stated) - float(inp.l1_dbfs or 0.0), key=lambda x: abs(x - level_db)) for c, v in by.items()}
            off = {c: v for c, v in by.items() if abs(v - level_db) > AS_ASKED_LEVEL_DB}
            for v in dict.fromkeys(off.values()):
                on = [c for c in off if off[c] == v]
                where = "" if len(on) == len(by) else f" on {on[0]}"
                out.append(f"AES17 {clause}: {what} at {_A17._off_db(v, level_db)} re L1{where}, not {_W.db(level_db)}")
    return out


def _steps_departure(clause: str, levels_db: Sequence[float], most_db: float) -> List[str]:
    """A departure where adjacent levels stand further apart than the clause's step (finer steps meet it,
    [AES17 5.3])."""
    lv = sorted(levels_db, reverse=True)
    gaps = [a - b for a, b in zip(lv, lv[1:])]
    if gaps and max(gaps) > most_db + AS_ASKED_LEVEL_DB:
        return [f"AES17 {clause}: steps of up to {_A17._off_db(max(gaps), most_db)}, not {_W.db(most_db)} at most"]
    return []


# ---- [AES17 6.3.5] difference-frequency distortion -------------------------------------------------------------------

def diff_freq(inp: MeasInput) -> Result:
    """[AES17 6.3.5]: 18 and 20 kHz at equal amplitudes, their peak a sine's at L1 [design errata E6] (the clause's
    pair for a band-edge of 20 kHz or more; the tones are read as sent); frequency-domain band-passes [AES17 5.2.10]
    500 Hz wide at the difference products (2, 16 and 22 kHz); their RMS sum against the lower fundamental, the RMS
    level through the same band-pass at the 18 kHz tone (all the band passes, as the clause measures it). The 22 kHz
    band needs the capture to reach 22.25 kHz: where it doesn't, the sum of the bands that can be read
    is a lower bound (">") and says which band is missing."""
    res = Result("aes17more.diff_freq")
    key, label = "diffFreq", "Difference-frequency distortion"
    if not inp.has("pair:hf"):
        return _absent(res, key, label, UNIT_DB, NOT_MEASURED)
    part = inp.part("pair:hf")
    why = _not_ready(part)
    if why:
        return _absent(res, key, label, UNIT_DB, why)
    base = _general_departures(inp, part)
    base += _as_asked("6.3.5", "the pair", inp, part, level_db=PAIR_LEVEL_DB)
    reach = _reach(part)
    record: Dict[str, Any] = {"bandWidthHz": DIFF_BAND_HZ, "reachHz": reach}
    for ch in _channels(part):
        tones = _tones(part, ch)
        if len(tones) < 2:
            res.readings.append(dash(key, label, UNIT_DB, "the pair's two tones are not in the signal", channel=ch))
            continue
        f1, f2 = tones[0], tones[-1]
        # the reference is the lower fundamental as the clause reads it: the RMS level through the same 500 Hz
        # band-pass at 18 kHz, all it passes [AES17 6.3.5]
        rlo, rhi = f1 - DIFF_BAND_HZ / 2.0, f1 + DIFF_BAND_HZ / 2.0
        ref_why = (f"the band at the lower fundamental reaches {_W.num(rhi / 1000.0, 'kHz')}, beyond the capture's "
                   f"{_W.num(reach / 1000.0, 'kHz')}" if rhi > reach else "nothing measurable in the band at the "
                   "lower fundamental")
        ref = None if rhi > reach else _db10(_band(part, ch, rlo, rhi))
        centres = [("2", f2 - f1), ("16", 2 * f1 - f2), ("22", 2 * f2 - f1)]
        total, missing, xs, ys, ks = 0.0, [], [], [], []
        for name, fc in centres:
            lo, hi = fc - DIFF_BAND_HZ / 2.0, fc + DIFF_BAND_HZ / 2.0
            bkey = f"diffFreqBand:{name}k"
            blabel = f"Difference product near {name} kHz"
            if hi > reach or lo <= 0:
                missing.append(fc)
                res.readings.append(dash(bkey, blabel, UNIT_DB, f"the band reaches {_W.num(hi / 1000.0, 'kHz')}, "
                                         f"beyond the capture's {_W.num(reach / 1000.0, 'kHz')}", channel=ch))
                continue
            p = _band(part, ch, lo, hi)
            total += p
            v = None if ref is None or _db10(p) is None else _db10(p) - ref
            xs.append(fc)
            ys.append(v)
            ks.append(bkey)
            ref_words = (f"dB re the level in the {_W.num(DIFF_BAND_HZ, 'Hz')} band at the {_W.num(f1, 'Hz')} "
                         "tone")
            notes = (f"band {_W.num(DIFF_BAND_HZ, 'Hz')} wide at {_W.num(fc, 'Hz')}", ref_words, "RMS")
            res.readings.append(_finish(_value(bkey, blabel, v, UNIT_DB, ch, reason="nothing measurable in the band"
                                               if ref is not None else ref_why, notes=notes), "6.3.5", base,
                                        own_db=None, kind="harmonic"))
        notes = [f"bands {_W.num(DIFF_BAND_HZ, 'Hz')} wide at "
                 + ", ".join(_W.num(fc, "Hz") for _, fc in centres),
                 f"dB re the level in the {_W.num(DIFF_BAND_HZ, 'Hz')} band at the {_W.num(f1, 'Hz')} tone",
                 "RMS sum of the bands"]
        deps, bound = [], None
        if missing:
            bound = ">"
            deps.append("AES17 6.3.5: the band at " + ", ".join(_W.num(fc, "Hz") for fc in missing)
                        + f" is beyond the capture's reach ({_W.num(reach / 1000.0, 'kHz')}); the sum is of the "
                          "others, a lower bound")
        v = None if ref is None or _db10(total) is None else _db10(total) - ref
        r = _value(key, label, v, UNIT_DB, ch, reason="nothing measurable in the bands" if ref is not None
                   else ref_why, notes=notes, bound=bound, departures=deps)
        # judged as the complete total is: the analyzer's own is not known either way, and the ">" stays
        res.readings.append(_finish(r, "6.3.5", base, own_db=None, kind="harmonic"))
        if xs:
            res.series.append(_A17.linked(Series(key=f"{key}:{ch}", label=f"Difference products ({ch})",
                                                 view="spectrum", x=xs, y=ys, x_unit="Hz", y_unit="dB", channel=ch,
                                                 kind="stem"), ks))
        record[ch] = {"tonesHz": [f1, f2], "bandsHz": [fc for _, fc in centres], "missingHz": missing}
    res.record = {"diffFreq": record}
    res.summary = _summary(res, key, "Difference-frequency distortion")
    return _with_notes(res)


# ---- [AES17 6.3.6] modulation distortion -----------------------------------------------------------------------------

def mod_dist(inp: MeasInput) -> Result:
    """[AES17 6.3.6]: 41 and 7993 Hz at 4 to 1, their peak a sine's at L1 [design errata E6]; frequency-domain
    band-passes [AES17 5.2.10] of 40 Hz at 7952 and 8034 Hz (the high tone less and plus the low one); their RMS sum
    against the upper fundamental, the RMS level through the same band-pass at the 7993 Hz tone (all the band passes,
    as the clause measures it). The analyzer's own (the loopback baseline of [design 7.6]) beside when it is
    characterised, and the reading judged against it [AES17 5.2.11]."""
    res = Result("aes17more.mod_dist")
    key, label = "modDist", "Modulation distortion"
    if not inp.has("pair:mod"):
        return _absent(res, key, label, UNIT_DB, NOT_MEASURED)
    part = inp.part("pair:mod")
    why = _not_ready(part)
    if why:
        return _absent(res, key, label, UNIT_DB, why)
    base = _general_departures(inp, part)
    base += _as_asked("6.3.6", "the pair", inp, part, level_db=PAIR_LEVEL_DB)
    cz = _characterisation(inp)
    record: Dict[str, Any] = {"bandWidthHz": MOD_BAND_HZ}
    blocks: Dict[str, Dict[str, List[int]]] = {}
    for ch in _channels(part):
        tones = _tones(part, ch)
        if len(tones) < 2:
            res.readings.append(dash(key, label, UNIT_DB, "the pair's two tones are not in the signal", channel=ch))
            continue
        f1, f2 = tones[0], tones[-1]
        a1, a2 = _fit_amp(part, ch, f1), _fit_amp(part, ch, f2)
        total = 0.0
        sides = (f2 - f1, f2 + f1)
        n = _note_block(blocks, "pair:mod", ch, _block(part, ch, MOD_BAND_HZ))
        # the reference is the upper fundamental as the clause reads it: the RMS level through the same band-pass at
        # 7993 Hz, all it passes [AES17 6.3.6]
        reach = _reach(part)
        top = sides[1] + MOD_BAND_HZ / 2.0       # the upper sideband's band, the highest read
        ref_p = None if top > reach else _band(part, ch, f2 - MOD_BAND_HZ / 2.0, f2 + MOD_BAND_HZ / 2.0, n=n)
        ref = None if ref_p is None else _db10(ref_p)
        if ref_p is not None:
            for fc in sides:
                total += _band(part, ch, fc - MOD_BAND_HZ / 2.0, fc + MOD_BAND_HZ / 2.0, n=n)
        v = None if ref is None or _db10(total) is None else _db10(total) - ref
        notes = (f"bands {_W.num(MOD_BAND_HZ, 'Hz')} wide at {_W.num(sides[0], 'Hz')} and {_W.num(sides[1], 'Hz')}",
                 f"dB re the level in the {_W.num(MOD_BAND_HZ, 'Hz')} band at the {_W.num(f2, 'Hz')} tone",
                 "RMS sum of the bands")
        # the analyzer's own: the loopback baseline of [design 7.6], the two sidebands taken at its figure each (the
        # program's own reading of it). Its figure is dBc of the upper carrier, so it is moved onto the reading's
        # reference, the level in the band at the upper fundamental [AES17 6.3.6]
        own, own_note, held_own, margin_words = None, "the analyzer is not characterised for this test", None, None
        if cz is not None and a1 is not None and a2 is not None and ref_p:
            from dac.capture import peak_dbv, under_range_db
            rng = part.capture.input_range
            under = under_range_db(peak_dbv(a1 + a2), rng)
            got = cz.imd_baseline_dbc(rng, under, round(f1), ch)
            under -= cz.before(ch)                   # as it is at the input, for the words
            if got is not None and got.get("heldNearerTop"):
                # held from a quieter pair: context only, no limit on the baseline here, so nothing is judged against
                # it [design 2.2, 11.2]; the figure is shown beside, where it was held from said
                held_own = float(got["dbc"]) + 10.0 * math.log10(2.0) + 10.0 * math.log10(0.5 * a2 * a2 / ref_p)
                own_note = (_W.minus(f"the analyzer in loopback, {_W.num(rng, 'dBV')} range, measured with nothing connected before "
                            f"the inputs. This input has a Probe / preamp gain of "
                            f"{_W.db(float(got['beforeDb']), signed=True)}, so the figure is not used to judge this reading") if got.get("beforeDb") is not None else
                            f"the analyzer in loopback, {_W.num(rng, 'dBV')} range, known only from a quieter pair "
                            f"(held from {_W.db(float(got['heldFromDb']))} under the range, the pair "
                            f"{_W.db(under)} under it): no limit on its own here, nothing judged against it")
                margin_words = ("AES17 5.2.11: the analyzer's own baseline was measured with nothing connected before its "
                                "inputs, unlike this reading, so the three-times margin can't be checked"
                                if got.get("beforeDb") is not None else
                                "AES17 5.2.11: the analyzer's own baseline is known here only from a quieter pair, "
                                "no limit on its own at this level, so its three-times margin is not shown")
            elif got is not None:
                own = float(got["dbc"]) + 10.0 * math.log10(2.0) + 10.0 * math.log10(0.5 * a2 * a2 / ref_p)
                own_note = (f"the analyzer in loopback, {_W.num(rng, 'dBV')} range, the pair "
                            f"{_W.db(under)} under it")
            else:
                own_note = "the analyzer's baseline is not characterised at this range and level"
        if ref_p is None:
            why_ref = (f"the band at {_W.num(sides[1], 'Hz')} reaches "
                       f"{_W.num(top / 1000.0, 'kHz')}, beyond the capture's {_W.num(reach / 1000.0, 'kHz')}")
            if cz is not None:
                own_note = why_ref
        else:
            why_ref = "nothing measurable in the band at the upper fundamental"
        # the two bands hold the analyzer's own noise as well as its sidebands [AES17 5.2.11]: the figure the reading
        # is judged against is both, the noise from its shorted-input figure taken as white (7.6) over both bands, on
        # the same reference. Without that noise figure the analyzer's own is not known, and the reading is not judged
        judge, noise_db = None, None
        if own is not None:
            noise = _own_noise_dbv(inp, part, ch, 2.0 * MOD_BAND_HZ)
            if noise is None:
                margin_words = ("AES17 5.2.11: the analyzer's own noise in the two bands is not known here (no "
                                "characterisation of its shorted inputs on this range and capture rate, 7.6), so its "
                                "own figure for this reading is not known")
            else:
                noise_db = noise - 10.0 * math.log10(ref_p)
                judge = _db10(10.0 ** (own / 10.0) + 10.0 ** (noise_db / 10.0))
                notes = notes + (f"judged against the analyzer's own sidebands and its own noise in both bands, "
                                 f"{_W.db(noise_db)} (its shorted-input figure taken as white, 7.6)",)
        if held_own is not None and ref_p is not None:
            notes = notes + (own_note,)
        r = _value(key, label, v, UNIT_DB, ch, reason="nothing measurable in the bands" if ref is not None
                   else why_ref, notes=notes)
        res.readings.append(_finish(r, "6.3.6", base, own_db=judge, kind="harmonic", margin_words=margin_words))
        okey, olabel = "modDistAnalyzer", "The analyzer's own modulation distortion (7.6)"
        if own is None and held_own is None:
            res.readings.append(dash(okey, olabel, UNIT_DB, own_note, channel=ch))
        else:
            res.readings.append(Reading(key=okey, label=olabel, value=own if own is not None else held_own,
                                        unit=UNIT_DB, channel=ch,
                                        notes=(own_note, f"dB re the level in the {_W.num(MOD_BAND_HZ, 'Hz')} "
                                                           f"band at the {_W.num(f2, 'Hz')} tone"), named=""))
        record[ch] = {"tonesHz": [f1, f2], "sidebandsHz": list(sides), "analyzerDb": own,
                      "analyzerNoiseDb": noise_db}
    res.record = {"modDist": record, "remainderBlocks": blocks}
    res.summary = _summary(res, key, "Modulation distortion")
    return _with_notes(res)


# ---- [AES17 6.3.7] gain non-linearity --------------------------------------------------------------------------------

IDLE_FROM_ZERO = "idle channel noise from digital zero"
IDLE_STANDS_IN = ("AES17 6.3.7: the idle channel noise was not measured first (6.4.2: digital zero was not played); "
                  "the noise under the lowest step's tone stands in for it")


def _zero_unread(inp: MeasInput) -> str:
    """Why digital zero gave no idle channel noise: not played, or played and not read, with the reason (an overload
    of the analyzer's input first [design 7.2 item 1])."""
    if not inp.has("zero"):
        return "digital zero was not played"
    if not _A17.dithered_zero(inp.part("zero").spec):
        # [AES17 3.14]: digital zero is dither alone
        return "the part played as digital zero carried all-zero codes, not dither alone (3.14)" \
            if inp.part("zero").spec.kind == "zero" else "the part played as digital zero is not dither alone (3.14)"
    why = _not_ready(inp.part("zero"))
    return f"digital zero was played, but {why}" if why else "digital zero could not be read"


def _idle_stands_in(inp: MeasInput) -> str:
    """IDLE_STANDS_IN, saying why digital zero gave no idle channel noise."""
    return IDLE_STANDS_IN.replace("digital zero was not played", _zero_unread(inp))


def _idle_dbv(inp: MeasInput, ch: str, edge: float, fallback: Optional[Part]) -> Tuple[Optional[float], str]:
    """The idle channel noise of [AES17 6.4.2] (dither alone, 20 Hz to the band-edge, CCIR-RMS), dBV, and where it came
    from.
    Without the digital-zero part, the noise under the lowest step's tone (its remainder, the tone and its harmonics
    out) stands in when a fallback part is given; the words then start "digital zero was not played"."""
    if inp.has("zero"):
        z = inp.part("zero")
        # [AES17 3.14, 6.4.2]: the idle channel noise is read on dither alone, never on all-zero codes
        if _A17.dithered_zero(z.spec) and _not_ready(z) is None and ch in z.split.remainder:
            return (_db10(_band(z, ch, _G.AES17_LOW_HZ, min(edge, _reach(z)), weight=IDLE_WEIGHT, lowpass=True)),
                    IDLE_FROM_ZERO + " (dither alone), CCIR-RMS, 20 Hz to the band-edge")
    if fallback is not None and _not_ready(fallback) is None and ch in fallback.split.remainder:
        _, rem = _C.band_parts(fallback.split, ch, _G.AES17_LOW_HZ, min(edge, _reach(fallback)),
                               fs=_fs(fallback), weight=IDLE_WEIGHT, lowpass=True)
        return (_db10(rem), f"{_zero_unread(inp)}: the noise under the {fallback.name} tone, CCIR-RMS, "
                            "20 Hz to the band-edge, stands in for the idle channel noise")
    return None, "the idle channel noise is not known"


# [AES17 5.2.11]: the characterisation (7.6) holds no figure for the analyzer's own gain non-linearity, so its accuracy
# in this parameter is not established and the three-times margin can't be shown
LIN_ACCURACY_UNKNOWN = ("AES17 5.2.11: the analyzer's own gain non-linearity is not known here (its characterisation "
                        "holds no such figure), so its accuracy in this figure is not established and its "
                        "three-times margin is not shown")


def _range_step_db(cz, basis: int, rng: int) -> Optional[float]:
    """[design 7.2 item 7]: how much higher a level reads on range rng than on range basis, dB, from the characterised
    steps between adjacent ranges; 0 for the same range; None when a step between them is not characterised."""
    if int(rng) == int(basis):
        return 0.0
    if cz is None:
        return None
    try:
        return cz.range_step(basis, rng)
    except (ValueError, KeyError):
        return None


def _range_words(r: int) -> str:
    return _W.num(r, "dBV", signed=r > 0)


def gain_nonlinearity(inp: MeasInput) -> Result:
    """[AES17 6.3.7]: 997 Hz read in a band (a third octave about the tone); the reference at -5 dB re L1; down in 5 dB
    steps until the tone in its band is within 5 dB of the idle channel noise of [AES17 6.4.2] (wide-band, CCIR-RMS); at
    each step the departure from a FIXED line of slope one through the reference. The clause's formula prints the
    ideal output as the reference output times the test level less the reference test level (rendered page 19 of
    [AES17 6.3.7]): in dB the times must be a plus, and a line fitted to the points would hide a gain error, so this
    is its only sensible meaning [design 10.1, the row for 6.3.7, its review 2.4]. The band is the frequency-domain
    band-pass the clause allows, under its 500 Hz [AES17 5.2.10; design errata E4]. Steps played below the stop are
    not read here: going further is the linearity of [design 10.2 X5]. Levels read on another input range than the
    reference's, the idle channel noise among them, are put on the reference's range by the characterised steps
    between ranges before they are compared [design 7.2 item 7]; where a step is not characterised they are compared
    as read and depart by [AES17 5.2.11]. The analyzer's own gain non-linearity is never characterised, so every step
    and the headline depart by [AES17 5.2.11] (LIN_ACCURACY_UNKNOWN)."""
    res = Result("aes17more.gain_nonlinearity")
    key, label = "gainNonlinearity", "Gain non-linearity, largest departure"
    parts = {}
    for name, p in inp.parts_like("lin:").items():
        d = _num_of(name, "lin:")
        if d is not None:
            parts[d] = p
    if not parts:
        return _absent(res, key, label, UNIT_DB, NOT_MEASURED)
    steps = sorted(parts, reverse=True)
    ref_db = min(steps, key=lambda d: (abs(d - LIN_REF_DB), -d))
    steps = [d for d in steps if d <= ref_db]
    ref_part = parts[ref_db]
    why = _not_ready(ref_part)
    if why:
        return _absent(res, key, label, UNIT_DB, why)
    base = _general_departures(inp, *[parts[d] for d in steps], low_level=True)
    if abs(ref_db - LIN_REF_DB) > 1e-9:
        base.append(f"AES17 6.3.7: the reference is at {_W.db(ref_db)} re L1, not {_W.db(LIN_REF_DB)}")
    base += _as_asked("6.3.7", "the tone", inp, ref_part, freq_hz=LIN_FREQ_HZ)
    # [AES17 5.1.4]: every step stands at the level sent, channel by channel, never at its name: a tone sent 0.2 dB under
    # its step is 0.2 dB lower at a linear DAC's output too
    stands = {ch: {d: _step_at(inp, parts[d], ch, d, "6.3.7", "step") for d in steps} for ch in _channels(ref_part)}
    at = {ch: {d: v for d, (v, _) in by.items()} for ch, by in stands.items()}
    edge = _band_edge(inp)
    lowest = parts[steps[-1]]
    cz = _characterisation(inp)
    ref_rng = int(ref_part.capture.input_range)
    record: Dict[str, Any] = {"referenceDb": ref_db, "stepsDb": steps, "stopOverIdleDb": LIN_STOP_OVER_IDLE_DB}
    for ch in _channels(ref_part):
        tones = _tones(ref_part, ch)
        if not tones:
            res.readings.append(dash(key, label, UNIT_DB, "the reference tone is not in the signal", channel=ch))
            continue
        f = tones[0]
        ref_dbv = _tone_dbv(ref_part, ch, f)
        idle, idle_words = _idle_dbv(inp, ch, edge, lowest)
        # [design 7.2 item 7]: every level on the reference's range; the ranges whose step is not characterised
        moved, unknown = set(), set()

        def _on_ref(level: Optional[float], p: Part) -> Optional[float]:
            """The level read on p's range put on the reference's; as read where the step is not characterised."""
            rng = int(p.capture.input_range)
            s = _range_step_db(cz, ref_rng, rng)
            if s is None:
                unknown.add(rng)
            elif rng != ref_rng:
                moved.add(rng)
            return level if level is None or s is None else level - s

        if idle is not None:
            idle = _on_ref(idle, inp.part("zero") if idle_words.startswith(IDLE_FROM_ZERO) else lowest)
        if ref_dbv is None:
            res.readings.append(dash(key, label, UNIT_DB, "the reference tone was not found", channel=ch))
            continue
        lo, hi = _level_band(f)
        # the band follows this channel's tone, so its departure is the channel's own, never left in the shared base
        wide = ([f"AES17 6.3.7: the band-pass is {_W.num(hi - lo, 'Hz')} wide, over {_W.num(LIN_BAND_MOST_HZ, 'Hz')}"]
                if hi - lo > LIN_BAND_MOST_HZ else [])
        # [AES17 6.3.7] measures the idle channel noise first; the noise under the lowest step stands in only as a
        # reading
        ch_base = list(base) + wide + ([_idle_stands_in(inp)] if idle is not None
                                       and not idle_words.startswith(IDLE_FROM_ZERO) else [])
        notes = [f"the tone read through a frequency-domain band-pass (AES17 5.2.10), {_level_band_words(f)}; "
                 f"6.3.7 allows {_W.num(LIN_BAND_MOST_HZ, 'Hz')} at most",
                 f"departure from a line of slope one through the reference at {_W.db(at[ch][ref_db])} re L1",
                 _level_ref_note(inp), "RMS"]
        if idle is not None:
            notes.append(f"{idle_words}: {_W.db(idle, 'dBV')}")
        xs, ys, ks, worst, stopped_at, read = [], [], [], None, None, []
        step_rs: List[Tuple[Reading, bool]] = []      # each step, and whether it is still to be named (after the stop)
        for d in steps:
            p = parts[d]
            skey = f"gainNonlinearity:{_k(d)}"
            slabel = f"Gain non-linearity at {_W.db(d)} re L1"
            w = _not_ready(p)
            own = [] if w else _tones(p, ch)
            lvl = _on_ref(_tone_dbv(p, ch, own[0]), p) if own else None
            if w or lvl is None:
                step_rs.append((dash(skey, slabel, UNIT_DB, w or "the tone was not found", channel=ch), False))
                continue
            dev = lvl - (ref_dbv + (at[ch][d] - at[ch][ref_db]))
            read.append(at[ch][d])
            xs.append(at[ch][d])
            ys.append(dev)
            ks.append(skey)
            step_notes = list(notes) + [f"tone {_W.db(lvl, 'dBV')} in its band"]
            stop = idle is not None and lvl - idle <= LIN_STOP_OVER_IDLE_DB
            if stop:
                step_notes.append(f"the last step: the tone in its band is within {_W.db(LIN_STOP_OVER_IDLE_DB)} "
                                  f"of the idle channel noise")
            step_rs.append((_value(skey, slabel, dev, UNIT_DB, ch, reason="no level", notes=step_notes), True))
            if worst is None or abs(dev) > abs(worst[1]):
                worst = (at[ch][d], dev)
            if stop:
                stopped_at = at[ch][d]
                break
        # a step not sent at the level it is named by, among those read
        off = {d: ws for d, (v, ws) in stands[ch].items() if v in read}
        deps = off.pop(ref_db, [])                      # (the reference is every step's)
        if idle is None:
            deps.append("AES17 6.3.7: the idle channel noise is not known, so the stop can't be found")
        elif stopped_at is None and read:
            deps.append(f"AES17 6.3.7: the steps played end at {_W.db(read[-1])} re L1, before the tone came within "
                        f"{_W.db(LIN_STOP_OVER_IDLE_DB)} of the idle channel noise")
        # [design 7.2 item 7; AES17 5.2.11]: a range whose step from the reference's is not characterised was compared
        # as read
        deps += [f"AES17 5.2.11: the step between the {_range_words(ref_rng)} and {_range_words(r_)} input ranges is "
                 f"not characterised (7.2 item 7), so levels read on them are compared as read" for r_ in sorted(unknown)]
        range_note = ([f"levels read on the {', '.join(_range_words(r_) for r_ in sorted(moved))} input "
                       f"range{'s' if len(moved) > 1 else ''} put on the reference's {_range_words(ref_rng)} range by "
                       f"the characterised steps between ranges (7.2 item 7)"] if moved else [])
        # each step is named only now: the stop (or its absence) is the channel's, and departs on every step it
        # exports as on the headline [AES17 6.3.7; design 0, rule 3]; each is not judged against the analyzer's own
        # gain non-linearity, which is not known [AES17 5.2.11]
        for d, (sr, named) in zip(steps, step_rs):
            if named:
                sr.notes = tuple(sr.notes) + tuple(range_note)
                sr = _finish(sr, "6.3.7", list(ch_base) + deps + off.get(d, []), own_db=None, kind="harmonic",
                             margin_words=LIN_ACCURACY_UNKNOWN)
            res.readings.append(sr)
        beyond = [d for d in steps if stopped_at is not None and at[ch][d] < stopped_at]
        hnotes = list(notes) + range_note
        if worst is not None:
            hnotes.append(f"largest at {_W.db(worst[0])} re L1")
        if beyond:
            hnotes.append(f"{len(beyond)} step(s) below the stop not read here (10.2's linearity)")
        r = _value(key, label, None if worst is None else worst[1], UNIT_DB, ch, reason="no step could be read",
                   notes=hnotes, departures=deps + [w for ws in off.values() for w in ws])
        res.readings.append(_finish(r, "6.3.7", ch_base, own_db=None, kind="harmonic",
                                    margin_words=LIN_ACCURACY_UNKNOWN))
        if xs:
            res.series.append(_A17.linked(Series(key=f"{key}:{ch}", label=f"Gain non-linearity ({ch})",
                                                 view="linearity", x=xs, y=ys, x_unit="dB re L1", y_unit="dB",
                                                 channel=ch, kind="points"), ks))
        record[ch] = {"toneHz": f, "referenceDbv": ref_dbv, "idleDbv": idle, "stopDb": stopped_at, "readDb": read}
    # [AES17 6.3.7]: steps of 5 dB at most, down to the step that found the stop, judged on each channel's steps read
    # (dac.meas.aes17.sweep_coverage_departures)
    res.record = {"gainNonlinearity": record, _A17.SWEEP_COVERAGE_RECORD: [
        _A17.coverage_group("6.3.7", ch, {f"gainNonlinearity:{_k(d)}": at[ch][d] for d in steps}, step="levels",
                            most_db=LIN_STEP_DB, slack_db=AS_ASKED_LEVEL_DB, also=[key],
                            stop_db=(record.get(ch) or {}).get("stopDb"),
                            stop_words=f"where the tone came within {_W.db(LIN_STOP_OVER_IDLE_DB)} of the idle "
                                       f"channel noise")
        for ch in _channels(ref_part)]}
    _A17.sweep_coverage_departures(res)
    res.summary = _summary(res, key, "Gain non-linearity, largest departure")
    return _with_notes(res)


# ---- [AES17 6.4.4] signal modulation noise ---------------------------------------------------------------------------

def rectifier_multiples(f0: float, top: float, half_hz: float = SIGMOD_ENVELOPE_HALF_HZ) -> List[int]:
    """The odd multiples of the tone whose bands (h f0 +- half_hz) lie wholly or partly under `top`, the capture's
    reach: the bands envelope() reads, a band that crosses the reach as far as the reach goes. A full-wave rectifier
    switches at the tone's zero crossings, a square wave with only odd multiples of the tone, so only the bands about
    those leave anything in its low band (to first order)."""
    out, h = [1], 3
    while h * f0 - half_hz < top:
        out.append(h)
        h += 2
    return out


def envelope(x: np.ndarray, fs: float, f0: float, half_hz: float = SIGMOD_ENVELOPE_HALF_HZ,
             top: Optional[float] = None) -> Tuple[np.ndarray, float]:
    """The low band a full-wave rectifier leaves from a record carrying a tone at f0 [AES17 6.4.4], worked out band by
    band so no sample is rectified and no harmonic of twice the tone folds back [design 10.1, its review K]:
    - the band f0 +- half_hz by its envelope, (2 / pi) |z| with z the analytic signal of that band (2 sqrt(2) / pi
      times the RMS envelope |z| / sqrt(2)), exact for any modulation of the tone [design 10.1];
    - each band h f0 +- half_hz about an odd multiple h of the tone, up to `top` (rectifier_multiples; the whole
      record's half rate when None), beaten with the h-th harmonic of the rectifier's switching, a square wave in
      step with the tone, (4 / pi) (-1)^((h - 1) / 2) / h cos(h (2 pi f0 t + phi)): it leaves
      (2 / pi) (-1)^((h - 1) / 2) / h Re(z_h e^(-j h phi)), z_h that band's analytic signal taken down by h f0. A
      spur by three times the tone beats into the bands this way, as the rectifier the clause asks for would make it.
    What this leaves out is second order in what is not the tone (products of two small components, and their shift
    of the zero crossings). The analytic signal and a square wave's series are textbook; this working of the clause's
    rectifier is the program's own. Formed at a reduced rate (about SIGMOD_ENVELOPE_RATE_HZ, never under what a band
    needs); returns (envelope, its rate)."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    X = np.fft.rfft(x)
    k0 = int(round(f0 * n / fs))
    kh = int(math.ceil(half_hz * n / fs))
    m = max(int(round(n * SIGMOD_ENVELOPE_RATE_HZ / fs)), 2 * (2 * kh + 1) + 2)
    reach = fs / 2.0 if top is None else min(top, fs / 2.0)
    k_top = min(len(X) - 1, int(math.floor(reach * n / fs)))      # a band that crosses the reach is read to it

    def _down(kc: int) -> np.ndarray:
        """The band of bins kc +- kh (none past the reach) taken down to 0 Hz at the reduced rate; |.| is the band's
        peak amplitude."""
        lo, hi = max(1, kc - kh), min(k_top, kc + kh)
        Z = np.zeros(m, dtype=complex)
        idx = np.arange(lo, hi + 1)
        Z[(idx - kc) % m] = X[lo:hi + 1]
        return np.fft.ifft(Z) * (2.0 * m / n)

    env = SIGMOD_SCALE * np.abs(_down(k0)) / math.sqrt(2.0)
    phi = float(np.angle(X[k0]))                  # the tone's phase: the rectifier switches in step with it
    for h in rectifier_multiples(f0, reach, half_hz)[1:]:
        sign = -1.0 if (h - 1) // 2 % 2 else 1.0
        env = env + (2.0 / math.pi) * sign / h * np.real(_down(h * k0) * np.exp(-1j * h * phi))
    return env, fs * m / n


def _nominal_thirds(lo: float, hi: float) -> List[Tuple[float, float, float]]:
    """Third-octave bands on IEC 61260-1's base-10 grid (as dac.filters has it) from lo to
    hi, each labelled by its nominal frequency from [AES17 5.4]'s Table 3."""
    noms = _G.aes17_frequencies("third", top_hz=max(hi * 1.2, _G.AES17_LOW_HZ))
    noms = [1000.0 if abs(v - _G.AES17_REF_HZ) < 1e-6 else v for v in noms]
    out = []
    for fc, a, b in _F.thirds(lo, hi):
        nom = min(noms, key=lambda v: abs(math.log(v / fc)))
        out.append((nom, a, b))
    return out


def signal_mod_noise(inp: MeasInput) -> Result:
    """[AES17 6.4.4]: 9998 Hz (0.4999 of the band-edge) at -5 dB FS; the output rectified and read in third-octave
    bands from 50 to 500 Hz. The rectifier is worked out band by band (envelope()): the tone's band by its envelope,
    and the band about each odd multiple of the tone within the capture's reach beaten with the rectifier's switching,
    as a full-wave rectifier on the whole output would leave them; rectifying samples would fold harmonics of twice the
    tone back into the bands (-53 dB false lines at 48 kHz capture, [design 10.1, its review K]). Each band in dB re the level of the tone itself (its fitted line's RMS, the clause's "original sine
    wave"), never re the rectified mean; the largest is the headline (the clause asks for a graph)."""
    res = Result("aes17more.signal_mod_noise")
    key, label = "sigModNoise", "Signal modulation noise, largest band"
    if not inp.has("sigmod"):
        return _absent(res, key, label, UNIT_DB, NOT_MEASURED)
    part = inp.part("sigmod")
    why = _not_ready(part)
    if why:
        return _absent(res, key, label, UNIT_DB, why)
    base = _general_departures(inp, part, levels=False)        # the level of [AES17 6.4.4] is 5 dB under full scale,
                                                               # not re L1
    # [AES17 6.4.4]: the tone is 0.4999 of the band-edge set; a recording made for another band-edge (read again with
    # the edge changed, on the page or by a kept run's re-analysis) holds the tone it was played with, not this one
    edge, played = _band_edge(inp), _played_freq(part)
    want = _TN.SIGMOD_SHARE * edge
    if played is not None and abs(played / want - 1.0) > GENERATOR_FREQ_SHARE:
        base.append(f"AES17 6.4.4: the tone at {_W.num(played, 'Hz', n=5)}, not {_W.num(want, 'Hz', n=5)} (0.4999 of the "
                    f"{_W.num(edge / 1000.0, 'kHz')} band-edge set): a recording can't be given another tone, so a new "
                    f"run is needed to read at this band-edge")
    bands = _nominal_thirds(*SIGMOD_BANDS_HZ)
    record: Dict[str, Any] = {"envelopeBandHz": SIGMOD_ENVELOPE_HALF_HZ, "scale": "2√2/π of the RMS envelope"}
    fs = _fs(part)
    xs_all = {"L": np.asarray(part.grid.left, dtype=float), "R": np.asarray(part.grid.right, dtype=float)}
    for ch in _channels(part):
        tones = _tones(part, ch)
        if not tones:
            res.readings.append(dash(key, label, UNIT_DB, "the tone is not in the signal", channel=ch))
            continue
        f0 = tones[-1]
        a = _fit_amp(part, ch, f0)
        ref = None if a is None else a * a / 2.0
        top = _reach(part)
        mult = rectifier_multiples(f0, top)
        e, fe = envelope(xs_all[ch], fs, f0, top=top)
        # the envelope's noise and modulation are in no step with the grid: its spectrum is taken through a Hann
        # window of the whole record, power-normalised so a band sum is the power in the band, and not as an exact
        # period, whose rectangular window would leak a modulation that does not fit the record into the neighbouring
        # third octaves [design 7.3; AES17 B.3]. A line that does fit stays within a bin either side
        sp = _S.power_average(e - float(np.mean(e)), fe, len(e), window="hann", detrend="none")
        odd = (f"; the bands {_W.num(SIGMOD_ENVELOPE_HALF_HZ, 'Hz')} either side of "
               + ", ".join(f"{h} times" for h in mult[1:]) + " the tone beaten with the rectifier's switching"
               if len(mult) > 1 else "; no odd multiple of the tone lies within the capture's reach")
        # [AES17 6.4.4] rectifies the whole output; envelope() works its rectifier to first order in what is not the
        # tone, which is the method [design 10.1] takes as meeting the clause (its envelope of the tone's band, here
        # with the program's own bands about the odd multiples) and is stated in the notes; a band about an odd
        # multiple cut at the capture's reach departs
        ch_deps = []
        # [AES17 6.4.4]: the tone 5 dB below full scale: as the signal sent holds it on this channel (its own line) and as
        # stated, the one further off counting
        lvs = [v for v in (part.spec.level, _played_dbfs(part, ch)) if v is not None]
        lv = max(lvs, key=lambda v: abs(float(v) - _TN.SIGMOD_DBFS), default=None)
        if lv is None:
            ch_deps.append(_W.minus(f"AES17 6.4.4: the tone's level is not stated, so it can't be checked against "
                                    f"{_W.db(_TN.SIGMOD_DBFS, 'dBFS')}"))
        elif abs(lv - _TN.SIGMOD_DBFS) > AS_ASKED_LEVEL_DB:
            ch_deps.append(_W.minus(f"AES17 6.4.4: the tone at {_A17._off_db(lv, _TN.SIGMOD_DBFS, 'dBFS')}, not "
                                    f"{_W.db(_TN.SIGMOD_DBFS, 'dBFS')}"))
        cut = [h for h in mult[1:] if h * f0 + SIGMOD_ENVELOPE_HALF_HZ > top]
        if cut:
            ch_deps.append(f"AES17 6.4.4: the band about {', '.join(str(h) for h in cut)} times the tone reaches past "
                           f"the capture's {_W.num(top / 1000.0, 'kHz')}; it is rectified only as far as that")
        notes = (f"full-wave rectifier, worked band by band: |z| of the analytic signal of "
                 f"{_W.num(f0 - SIGMOD_ENVELOPE_HALF_HZ, 'Hz')} to {_W.num(f0 + SIGMOD_ENVELOPE_HALF_HZ, 'Hz')}, as RMS "
                 f"times 2√2/π{odd}, to the capture's reach of {_W.num(top / 1000.0, 'kHz')} (nothing folded back)",
                 "the rectifier worked to first order in what is not the tone: products of two components other than "
                 "the tone, and their shift of the rectifier's switching instants, are left out",
                 "third-octave bands as sums of bins (IEC 61260-1 grid)",
                 f"dB re the {_W.num(f0, 'Hz')} tone's RMS level")
        xs, ys, ks, worst = [], [], [], None
        for nom, lo, hi in bands:
            p = _S.band_power(sp, lo, hi)
            v = None if ref is None or _db10(p) is None else _db10(p) - _db10(ref)
            bkey = f"sigModNoise:{_k(nom)}"
            blabel = f"Signal modulation noise, third octave at {_W.num(nom, 'Hz')}"
            res.readings.append(_finish(_value(bkey, blabel, v, UNIT_DB, ch, reason="nothing measurable in the band",
                                               notes=notes), "6.4.4", base + ch_deps, own_db=None, kind="noise"))
            xs.append(nom)
            ys.append(v)
            ks.append(bkey)
            if v is not None and (worst is None or v > worst[1]):
                worst = (nom, v)
        hnotes = notes + ((f"largest in the band at {_W.num(worst[0], 'Hz')}",) if worst else ())
        r = _value(key, label, None if worst is None else worst[1], UNIT_DB, ch,
                   reason="nothing measurable in the bands", notes=hnotes)
        res.readings.append(_finish(r, "6.4.4", base + ch_deps, own_db=None, kind="noise"))
        res.series.append(_A17.linked(Series(key=f"{key}:{ch}", label=f"Signal modulation noise ({ch})",
                                             view="sigmod", x=xs, y=ys, x_unit="Hz", y_unit="dB", channel=ch,
                                             kind="line", log_x=True), ks))
        record[ch] = {"toneHz": f0, "envelopeRateHz": fe, "oddMultiples": mult, "reachHz": top}
    res.record = {"signalModNoise": record}
    res.summary = _summary(res, key, "Signal modulation noise, largest band")
    return _with_notes(res)


# ---- [AES17 6.4.5] low-level noise modulation ------------------------------------------------------------------------

def _trigamma(x: float) -> float:
    """psi'(x): the variance of ln(chi-square / 2) with 2x degrees of freedom (recurrence, then the asymptotic series:
    textbook special functions)."""
    s = 0.0
    while x < 8.0:
        s += 1.0 / (x * x)
        x += 1.0
    return s + 1.0 / x + 1.0 / (2 * x ** 2) + 1.0 / (6 * x ** 3) - 1.0 / (30 * x ** 5) + 1.0 / (42 * x ** 7)


@functools.lru_cache(maxsize=32)
def _bin_corr2(window_name: str, n: int) -> np.ndarray:
    """|rho_d|^2: the squared correlation between the complex values of bins d apart, for Gaussian noise through the
    window (the transform of w^2, normalised): for Hann 4/9 at one bin, 1/36 at two, nothing further. The same
    correlation [Heinzel 2002, §10] uses between overlapped blocks, taken here between bins: the program's own use."""
    w = _S.window(window_name, n)
    p = np.fft.fft(w * w)
    return np.abs(p / p[0]) ** 2


def band_dof(sp: _S.Spec, width_hz: float) -> float:
    """The degrees of freedom of a band sum of a power-averaged noise spectrum. One block's sum of M bins has
    2 M / xi of them, xi = sum over |d| < M of (1 - |d| / M) |rho_d|^2 counting how neighbouring bins share their
    noise (1.94 for Hann over a wide band: its bins are not independent, and their noise bandwidth of 1.5 bins
    understates it); the average multiplies that by the effective averages [Heinzel 2002, §10]. A band of one bin or
    less has 2 x the effective averages. About 0.84 of 2 B T for 1.4 s at 192 kHz, the tail past the last block
    unread. The program's own derivation, for the figure [design errata E17] asks to be printed."""
    k = float(sp.effective_averages)
    m = float(width_hz) / float(sp.bin_hz)
    if m <= 1.0:
        return 2.0 * k
    r2 = _bin_corr2(sp.window_name, int(sp.n))
    d = np.arange(1, min(int(math.ceil(m)), len(r2)))
    xi = 1.0 + 2.0 * float(np.sum((1.0 - d / m) * r2[d]))
    return 2.0 * k * m / xi


def spread_sd_db(dof: float) -> float:
    """The standard deviation in dB of a noise band's reading of `dof` degrees of freedom (log of a chi-square, a
    textbook result)."""
    return 10.0 / math.log(10.0) * math.sqrt(_trigamma(dof / 2.0))


_RANGE_STEP = 0.005                         # the normal's density and distribution on this grid, in deviations (the
                                            # range of m normals, below, is textbook order statistics)
_RANGE_X = np.arange(-9.0, 21.0 + _RANGE_STEP / 2, _RANGE_STEP)
_RANGE_PHI = np.exp(-_RANGE_X ** 2 / 2.0) / math.sqrt(2.0 * math.pi)
_RANGE_CDF = 0.5 * (1.0 + np.array([math.erf(v / math.sqrt(2.0)) for v in _RANGE_X]))
_RANGE_LO = int(round(18.0 / _RANGE_STEP)) + 1   # the points from -9 to +9 are integrated over


def _range_cdf(r: float, m: int) -> float:
    """P(range of m standard normals <= r): m times the integral of phi(x) (Phi(x + r) - Phi(x))^(m - 1)."""
    x = _RANGE_X[:_RANGE_LO]
    cdf_r = np.interp(x + r, _RANGE_X, _RANGE_CDF)
    return float(m * np.sum(_RANGE_PHI[:_RANGE_LO] * (cdf_r - _RANGE_CDF[:_RANGE_LO]) ** (m - 1)) * _RANGE_STEP)


@functools.lru_cache(maxsize=256)
def range_quantile(p: float, m: int) -> float:
    """The p quantile of the range of m standard normals (in standard deviations), by bisection."""
    if m < 2:
        return 0.0
    lo, hi = 0.0, 12.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if _range_cdf(mid, m) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def unchanging_spread_db(dof: float, levels: int, frequencies: int = 1, confidence: float = NOISE_MOD_CONFIDENCE) -> float:
    """What unchanging noise reads as highest over lowest across `levels` readings: the figure the largest of
    `frequencies` such ratios stays under `confidence` of the time, each band of `dof` degrees of freedom. The statistic
    [design errata E17] defines ([design 10.1] quoted figures for none in particular)."""
    if levels < 2:
        return 0.0
    p = confidence ** (1.0 / max(1, int(frequencies)))
    return range_quantile(p, int(levels)) * spread_sd_db(dof)


def _lowmod_band(part: Part, ch: str, sp: _S.Spec, lo: float, hi: float, tone_hz: Optional[float]) -> float:
    """One of the bands of [AES17 6.4.5] on a part, V^2: the coherent lines in [lo, hi] (the 41 Hz tone's harmonics
    kept, as both of the clause's filters keep them, [design errata E3]) plus the remainder's power average `sp` over
    the band, the tone's own line alone taken out (the clause's notch at 41 Hz; from 150 Hz up the bands never hold
    it)."""
    rem = float(_S.band_power(sp, lo, hi))
    if part.split.method == "lines":
        coh = 0.0
        for lf in part.split.lines.get(ch, []):
            f = float(lf.line.freq)
            if lo <= f <= hi and not (tone_hz is not None and abs(f - tone_hz) <= max(1e-6, 1e-9 * f)):
                coh += 0.5 * lf.amp_v ** 2
        return coh + rem
    c = np.asarray(part.split.coherent[ch], dtype=float)
    coh = float(_S.band_power(_S.exact(c, _fs(part)), lo, hi)) if np.any(c) else 0.0
    if tone_hz is not None and lo <= tone_hz <= hi:
        a = _fit_amp(part, ch, tone_hz)
        coh = max(coh - (0.0 if a is None else 0.5 * a * a), 0.0)
    return coh + rem


def _tone_dbv_at(part: Part, ch: str) -> Optional[float]:
    """The 41 Hz tone's fitted line on one part, dBV RMS; None when it is not found."""
    tones = _tones(part, ch)
    a = _fit_amp(part, ch, tones[0]) if tones else None
    return None if a is None else _db10(a * a / 2.0)


def _lowmod_stop(inp: MeasInput, ch: str, edge: float, levels: Sequence[float], parts: Dict[float, Part]
                 ) -> Tuple[List[str], List[str], Dict[str, Any], List[float]]:
    """The stop of [AES17 6.4.5; design errata E2]: the idle channel noise of [AES17 6.4.2] measured first (digital
    zero, the part "zero"), and the levels going on down until the tone is below it, and no further. Each level's tone
    is its fitted line, in dBV, against the idle channel noise as [AES17 6.4.2] reads it (dBV CCIR-RMS). (departures,
    notes, record, the levels to read): the levels read go down to and include the first whose tone is under the idle
    noise; a level played after it is not read (the clause's iteration ends there). With no idle noise, or no level
    under it, every level played is read and the reading departs by [AES17 6.4.5]."""
    tone = {d: _tone_dbv_at(parts[d], ch) for d in levels}
    idle, words = _idle_dbv(inp, ch, edge, None)
    first = None if idle is None else next((d for d in levels if tone[d] is not None and tone[d] < idle), None)
    read = list(levels) if first is None else [d for d in levels if d >= first]
    lowest = read[-1]
    tone_dbv = tone[lowest]
    rec = {"idleDbv": idle, "lowestDb": lowest, "lowestToneDbv": tone_dbv,
           "belowIdle": None if idle is None or tone_dbv is None else tone_dbv < idle,
           "levelsPlayedDb": list(levels), "levelsReadDb": read, "firstBelowIdleDb": first,
           "toneDbvByLevel": {_k(d): tone[d] for d in levels}}
    played = ", ".join(_W.db(d) for d in levels)
    if idle is None:
        why = _zero_unread(inp)
        return ([_W.minus(f"AES17 6.4.5: the idle channel noise was not measured first (6.4.2: {why}), so whether "
                          f"the levels go on below it is not shown; the lowest level played is {_W.db(lowest)} re L1")],
                [_W.minus(f"levels played and read: {played} re L1")], rec, read)
    note = _W.minus(f"{words}: {_W.db(idle, 'dBV')}; the tone at the lowest level read, {_W.db(lowest)} re L1, "
                    + ("not found" if tone_dbv is None else f"{_W.db(tone_dbv, 'dBV')}"))
    if first is not None:
        skipped = [d for d in levels if d < first]
        said = _W.minus(f"levels played {played} re L1; read down to {_W.db(first)}, the first whose tone is under "
                        f"the idle channel noise, where 6.4.5 stops"
                        + (f" ({', '.join(_W.db(d) for d in skipped)} played but not read)" if skipped else ""))
        return [], [note, said], rec, read
    said = _W.minus(f"levels played and read: {played} re L1")
    if tone_dbv is None:
        return ([_W.minus(f"AES17 6.4.5: the levels stop at {_W.db(lowest)} re L1, where the tone was not found, so "
                          f"whether it is below the idle channel noise is not shown")], [note, said], rec, read)
    return ([_W.minus(f"AES17 6.4.5: the levels stop at {_W.db(lowest)} re L1, where the tone "
                      f"({_W.db(tone_dbv, 'dBV')}) is not yet below the idle channel noise "
                      f"({_W.db(idle, 'dBV')} CCIR-RMS)")], [note, said], rec, read)


def noise_mod_low(inp: MeasInput) -> Result:
    """[AES17 6.4.5]: 41 Hz from -40 dB re L1 down in 10 dB steps until the tone is below the idle channel noise (the
    part "zero", read as [AES17 6.4.2] reads it, measured first: [design errata E2]); the noise in bands of 100 Hz
    (frequency-domain band-passes, [AES17 5.2.10], no departure: [design errata E4]) at every third-octave frequency
    of [AES17 5.4] from 200 Hz to the band-edge, read from the coherent lines and the remainder alike with only the
    41 Hz line taken out (the tone's harmonics stay in, as the clause's filters leave them: [design errata E3]); at
    each frequency the highest over the lowest. Levels that stop short of the idle noise, or no idle noise measured,
    depart by [AES17 6.4.5]. Beside it, what unchanging noise would read at the averaging used [design 10.1, its review
    K; design errata E17]."""
    res = Result("aes17more.noise_mod_low")
    key, label = "noiseModLow", "Low-level noise modulation, largest"
    parts = {}
    for name, p in inp.parts_like("lowmod:").items():
        d = _num_of(name, "lowmod:")
        if d is not None and _not_ready(p) is None:
            parts[d] = p
    if not parts:
        reason = NOT_MEASURED if not inp.parts_like("lowmod:") else _none_ready("no level could be read on the grid",
                                                                                inp.parts_like("lowmod:"))
        return _absent(res, key, label, UNIT_DB, reason)
    levels = sorted(parts, reverse=True)
    base = _general_departures(inp, *[parts[d] for d in levels], low_level=True)
    if len(levels) < 2:
        base.append("AES17 6.4.5: only one level was read")
    base += _as_asked("6.4.5", "the tone", inp, parts[levels[0]], freq_hz=NOISE_MOD_FREQ_HZ)
    edge = _band_edge(inp)
    first = parts[levels[0]]
    noms = [1000.0 if abs(v - _G.AES17_REF_HZ) < 1e-6 else v for v in _G.aes17_frequencies("third", edge)]
    freqs = [v for v in noms if v >= NOISE_MOD_FROM_HZ - 1e-9
             and v + NOISE_MOD_BAND_HZ / 2.0 <= min(_reach(p) for p in parts.values())]
    record: Dict[str, Any] = {"levelsDb": levels, "bandHz": NOISE_MOD_BAND_HZ, "frequenciesHz": freqs}
    baselines: Dict[str, set] = {}          # the input ranges and capture rates each channel's levels were read on
    any_differ = False                      # a channel's levels were read on ranges of different (known) noise
    for ch in _channels(first):
        per: Dict[float, List[float]] = {f: [] for f in freqs}       # one power for each level of `used`
        dofs: List[float] = []
        owns: List[Optional[float]] = []        # the analyzer's own noise in a band, each level's range and rate
        stop_deps, stop_notes, stop_rec, read = _lowmod_stop(inp, ch, edge, levels, parts)
        used: List[float] = []
        for d in read:
            p = parts[d]
            if ch not in p.split.remainder:
                continue
            used.append(d)
            sp = _rem_spec(p, ch)
            tone = _tones(p, ch)
            for f in freqs:
                lo, hi = f - NOISE_MOD_BAND_HZ / 2.0, f + NOISE_MOD_BAND_HZ / 2.0
                per[f].append(_lowmod_band(p, ch, sp, lo, hi, tone[0] if tone else None))
            dofs.append(band_dof(sp, NOISE_MOD_BAND_HZ))
            owns.append(_own_noise_dbv(inp, p, ch, NOISE_MOD_BAND_HZ))
        # [AES17 6.4.5]: 10 dB steps down to the stop, judged on this channel's levels read; a level played after the
        # stop is no step of the clause
        # (each at the level sent on this channel, never at its name [AES17 5.1.4])
        sent_at = {d: _step_at(inp, parts[d], ch, d, "6.4.5", "level") for d in levels}
        at = {d: v for d, (v, _) in sent_at.items()}
        ch_base = list(base) + ([] if abs(at[levels[0]] - NOISE_MOD_TOP_DB) <= AS_ASKED_LEVEL_DB else [
            f"AES17 6.4.5: the levels start at {_A17._off_db(at[levels[0]], NOISE_MOD_TOP_DB)} re L1, not "
            f"{_W.db(NOISE_MOD_TOP_DB)}"]) + [
            w for d in used if d != levels[0] or at[d] == d for w in sent_at[d][1]]
        ch_base += _steps_departure("6.4.5", [at[d] for d in used], NOISE_MOD_STEP_DB) + stop_deps
        dof = min(dofs) if dofs else 0.0
        m = len(dofs)
        each = unchanging_spread_db(dof, m, 1) if m >= 2 else None
        overall = unchanging_spread_db(dof, m, len(freqs)) if m >= 2 else None
        exp_note = ("" if overall is None else
                    f"unchanging noise would read up to {_W.db(each)} at one frequency and {_W.db(overall)} at the "
                    f"largest of {len(freqs)} ({_W.sig(NOISE_MOD_CONFIDENCE * 100)} % of the time; "
                    f"{_W.num(dof)} degrees of freedom a band)")
        notes = [f"the output through frequency-domain band-passes (AES17 5.2.10) {_W.num(NOISE_MOD_BAND_HZ, 'Hz')} "
                 f"wide, coherent lines and remainder alike: the 41 Hz line alone taken out (the clause's notch at "
                 f"41 Hz), its harmonics left in as 6.4.5's filters leave them",
                 _level_ref_note(inp),
                 "highest over lowest at each frequency", "RMS"] + stop_notes
        known = [o for o in owns if o is not None]
        # ranges of different noise: the figure in the note is the highest of them, and is said to be
        floors_differ = bool(known) and _W.db(max(known), "dBV") != _W.db(min(known), "dBV")
        any_differ = any_differ or floors_differ
        if known and len(known) == len(owns):
            notes.append((f"the analyzer's own noise in a {_W.num(NOISE_MOD_BAND_HZ, 'Hz')} band, the highest of the "
                          f"input ranges used: " if floors_differ else
                          f"the analyzer's own noise in a {_W.num(NOISE_MOD_BAND_HZ, 'Hz')} band: ")
                         + f"{_W.db(max(known), 'dBV')}, from its shorted-input figure taken as white (7.6)")
        xs, ys, ks, worst, stands = [], [], [], None, []
        gap_deps: List[str] = []
        for f in freqs:
            vals = [v for v in per[f] if v > 0]
            # [AES17 6.4.5]: a level that gave this band nothing is no part of its ratio, whatever the other bands read
            gap = [_W.db(d) for d, v in zip(used, per[f]) if not v > 0]
            f_deps = [] if not gap else [_W.minus(
                f"AES17 6.4.5: nothing was measured in the band at {_W.num(f, 'Hz')} at the level{'' if len(gap) == 1 else 's'} "
                f"{', '.join(gap)} re L1, so {'that level is' if len(gap) == 1 else 'those levels are'} not included in the "
                f"ratio of highest to lowest")]
            gap_deps += f_deps
            ratio = (10.0 * math.log10(max(vals) / min(vals))) if len(vals) >= 2 else None
            fkey = f"noiseModLow:{_k(f)}"
            flabel = f"Low-level noise modulation at {_W.num(f, 'Hz')}"
            fnotes = list(notes) + ([] if each is None else
                                    [f"unchanging noise would read up to {_W.db(each)} here "
                                     f"({_W.sig(NOISE_MOD_CONFIDENCE * 100)} % of the time)"])
            r = _value(fkey, flabel, ratio, UNIT_DB, ch, notes=fnotes, reason="fewer than two levels read in the band")
            if not r.is_dash:
                r = _nmod_judged(r, per[f], owns)
                stands.append(r)
            res.readings.append(_finish(r, "6.4.5", ch_base + f_deps))
            xs.append(f)
            ys.append(ratio)
            ks.append(fkey)
            if ratio is not None and (worst is None or ratio > worst[1]):
                worst = (f, ratio)
        hnotes = list(notes) + ([exp_note] if exp_note else []) + (
            [f"largest at {_W.num(worst[0], 'Hz')}"] if worst else [])
        r = _value(key, label, None if worst is None else worst[1], UNIT_DB, ch, notes=hnotes,
                   reason="fewer than two levels read")
        if not r.is_dash:
            r = _nmod_headline(r, stands, one_noise=len(set(owns)) <= 1)
        res.readings.append(_finish(r, "6.4.5", ch_base + gap_deps))
        ekey, elabel = "noiseModLowExpected", "Low-level noise modulation unchanging noise would read (10.1)"
        if overall is None:
            res.readings.append(dash(ekey, elabel, UNIT_DB, "fewer than two levels read", channel=ch))
        else:
            res.readings.append(Reading(key=ekey, label=elabel, value=overall, unit=UNIT_DB, channel=ch,
                                        notes=(exp_note,)))
        res.series.append(_A17.linked(Series(key=f"{key}:{ch}", label=f"Noise modulation ({ch})", view="noisemod",
                                             x=xs, y=ys, x_unit="Hz", y_unit="dB", channel=ch, kind="line",
                                             log_x=True), ks))
        if overall is not None:
            res.series.append(Series(key=f"{ekey}:{ch}", label="Unchanging noise", view="noisemod", x=list(xs),
                                     y=[overall] * len(xs), x_unit="Hz", y_unit="dB", channel=ch, kind="line",
                                     log_x=True, role="reference"))
        record[ch] = {"dof": dof, "expectedDb": overall, "expectedEachDb": each, **stop_rec}
        baselines[ch] = {(parts[d].capture.input_range, parts[d].capture.fs) for d in used}
    res.record = {"noiseModLow": record}
    res.summary = _summary(res, key, "Low-level noise modulation, largest")
    w = [r for r in res.readings if r.key == key and not r.is_dash]
    e = {r.channel: r.value for r in res.readings if r.key == "noiseModLowExpected" and not r.is_dash}
    if w and e:
        over = [r for r in w if r.channel in e and r.value > e[r.channel]]
        # a figure limited by the analyzer with no bound was read on analyzer floors that differ between levels: the
        # change over the expectation may be the analyzer's own [AES17 6.4.5, 5.2.11]
        theirs = [r for r in over if r.standing is not None and r.standing.word == "limited by the analyzer"
                  and r.bound is None]
        # so may one read on more than one input range or capture rate where the analyzer's noise on one of them is not
        # known; on one range throughout its noise is the same at every level, known or not
        unknown = [r for r in over if r.standing is not None and r.standing.word == "not judged"
                   and len(baselines.get(r.channel) or ()) > 1]
        seen = [r.channel for r in over if r not in theirs and r not in unknown]
        words = {r.standing.word for r in w if r.standing is not None}
        if seen:
            # a ">" bound over the expectation is a change with level all the same
            res.summary += " Noise changes with level beyond what unchanging noise would read."
        elif theirs:
            res.summary += (" The measured noise changes with level more than constant noise would. But the levels were "
                            "measured on input ranges with different noise, and the analyzer's own noise changes with "
                            "level too, so the change may not come from the DAC.")
        elif unknown:
            res.summary += (" The measured noise changes with level more than constant noise would. But the levels were "
                            "measured on different input ranges or capture rates, and the analyzer's own noise is not "
                            "known for all of them, so the change may not come from the DAC.")
        elif "limited by the analyzer" in words:
            # the analyzer's unchanging noise can hide a change: never "within" for such a reading
            res.summary += ((" Some readings are" if any_differ else " The lowest readings are")
                            + " within the three-times margin of the analyzer's own noise, which may hide a change with "
                              "level. This result does not show whether the DAC's noise changes with level.")
        elif "not judged" in words:
            res.summary += (" Within what unchanging noise would read; not judged against the analyzer's own noise, "
                            "which is not known here.")
        else:
            res.summary += " Within what unchanging noise would read."
    return _with_notes(res)


def _nmod_judged(r: Reading, powers: Sequence[float], owns: Sequence[Optional[float]]) -> Reading:
    """One frequency's highest over lowest, judged by the margin of its readings over the analyzer's own noise in the
    band [AES17 5.2.11; design 11.2], the smallest margin over the levels counting (the program's own reading).
    Unchanging noise added to every level can only shrink the ratio, so within the margin it is a ">" bound; levels read
    on ranges of different noise, by any amount, get no bound: the analyzer's noise then changes with level too."""
    if not powers or len(owns) != len(powers) or any(o is None for o in owns):
        st = Standing("not judged", None, None, "The analyzer's own noise in this band is not known here, so the "
                      "readings are not judged against it.")
        return dataclasses.replace(r, standing=st)
    pairs = [(10.0 * math.log10(p) - float(o), p, float(o)) for p, o in zip(powers, owns) if p > 0]
    if not pairs:
        return r
    # the smallest margin with its own reading and the analyzer's noise on that reading's range: where the ranges'
    # noise differs, the reading nearest the analyzer's need not be the lowest one
    margin, power, own = min(pairs)
    # a ">" bound only on one analyzer baseline: its noise the same at every level. Noise that differs between levels,
    # by however little, can make highest over lowest by itself with the DAC's unchanging [AES17 6.4.5, 5.2.11]
    same = max(owns) == min(owns)
    lowest = power == min(p for _, p, _ in pairs)
    lead = ("" if lowest else
            f"The reading with the smallest clearance is {_W.db(10.0 * math.log10(power), 'dBV')}. ")
    subj = "The lowest reading" if lowest else "It"
    noise = "the analyzer's own noise in the band" + ("" if same else " on that reading's input range")
    if margin >= _T.THREE_TIMES_DB:
        st = Standing("verified", margin, own, f"{lead}{subj} is {_ST.shown_margin(margin)} clear of {noise}, "
                      f"{_W.db(own, 'dBV')}: verified by the three-times rule.")
        return dataclasses.replace(r, standing=st)
    # a lowest reading under the analyzer's own is below it, never "only -0.3 dB clear" of it (dac.standing._near)
    near, tail = _ST._near(margin, noise, "below", only="only")
    text = f"{lead}{subj} is {near}, {_W.db(own, 'dBV')}, {tail}. "
    if same:
        text += ("The analyzer's constant noise can only reduce the ratio of the highest reading to the lowest, so the "
                 "DAC's noise modulation is at least this figure.")
    else:
        text += ("The levels were measured on input ranges with different noise, so the analyzer's own noise changes "
                 "with level too.")
    return dataclasses.replace(r, standing=Standing("limited by the analyzer", margin, own, text),
                               bound=">" if same else None)


def _nmod_headline(r: Reading, stands: Sequence[Reading], one_noise: bool = True) -> Reading:
    """The largest over the frequencies, judged by the frequencies' own standings: where any is a ">" bound the true
    largest is at least the largest read, so the headline is one too. one_noise: the analyzer's own noise is the same
    at every level, so the smallest clearance is the lowest reading's; where it is not, it may be another's."""
    words = [s.standing.word for s in stands if s.standing is not None]
    limited = [s for s in stands if s.standing is not None and s.standing.word == "limited by the analyzer"]
    if limited:
        bound = ">" if all(s.bound == ">" for s in limited) else None
        least = min(limited, key=lambda s: s.standing.margin_db)
        near = _ST._near(least.standing.margin_db, "that noise", "below", only="only")[0]
        near = (f"The smallest clearance is {_ST.shown_margin(least.standing.margin_db)}" if near.startswith("only")
                else f"The worst case is {near}")
        where = "" if one_noise else " on that reading's input range"
        st = Standing("limited by the analyzer", least.standing.margin_db, least.standing.own_db,
                      f"At {len(limited)} of {len(stands)} frequencies {'the lowest' if one_noise else 'at least one'} "
                      f"reading is within the three-times margin of the analyzer's own noise{where}. {near}. "
                      + ("The largest noise modulation is at least this figure." if bound else
                         "The analyzer's own noise changes with level too."))
        return dataclasses.replace(r, standing=st, bound=bound)
    if "not judged" in words or not words:
        return dataclasses.replace(r, standing=Standing("not judged", None, None, "The analyzer's own noise in "
                                                        "these bands is not known here, so the figure is not judged "
                                                        "against it."))
    least = min(stands, key=lambda s: s.standing.margin_db)
    return dataclasses.replace(r, standing=Standing("verified", least.standing.margin_db, least.standing.own_db,
                                                    f"At every frequency {'the lowest' if one_noise else 'every'} "
                                                    f"reading clears the analyzer's own noise"
                                                    f"{'' if one_noise else ' on its own input range'} by the "
                                                    f"three-times margin or more. The smallest clearance is "
                                                    f"{_ST.shown_margin(least.standing.margin_db)}: verified."))


# ---- [AES17 6.5.1] power-line products -------------------------------------------------------------------------------

def power_line(inp: MeasInput) -> Result:
    """[AES17 6.5.1]: digital zero [AES17 3.14]; the first five multiples of the mains frequency
    (inp.settings['mainsHz']), each in a frequency-domain band-pass [AES17 5.2.10] half the mains frequency wide, the
    widest the clause allows (no departure: [design errata E4]); their RMS sum, read from the remainder ([design 8.3]:
    hum is never part of the coherent part). In dBV, and in dB re L2 when L2 is known. Each judged by
    [AES17 5.2.11] against the analyzer's own figure in the same bands (the characterisation's mains_dbv, the
    program's own addition to [design 7.6]); "not judged" without it."""
    res = Result("aes17more.power_line")
    key, label = "powerLine", "Power-line products"
    if not inp.has("zero"):
        return _absent(res, key, label, UNIT_DBV, NOT_MEASURED)
    part = inp.part("zero")
    why = _not_ready(part)
    if why:
        return _absent(res, key, label, UNIT_DBV, why)
    base = _general_departures(inp, part) + _A17.zero_departures("6.5.1", part)     # [AES17 6.5.1, 3.14]
    mains, assumed = _mains(inp)
    width = POWER_LINE_BAND_SHARE * mains
    centres = [h * mains for h in range(1, POWER_LINE_ORDERS + 1)]
    band_words = (f"a frequency-domain band-pass (AES17 5.2.10) {_W.num(width, 'Hz')} wide, half the mains frequency, "
                  f"the widest 6.5.1 allows")
    notes = [f"mains {_W.num(mains, 'Hz')}: the first {POWER_LINE_ORDERS} multiples, each through {band_words}",
             "from the remainder (8.3)", "RMS sum",
             "digital zero (dither alone)" if _A17.dithered_zero(part.spec) else "not digital zero (dither alone)"]
    if assumed:
        notes.append(assumed)
    record: Dict[str, Any] = {"mainsHz": mains, "bandHz": width, "multiplesHz": centres}
    blocks: Dict[str, Dict[str, List[int]]] = {}
    for ch in _channels(part):
        n = _note_block(blocks, "zero", ch, _block(part, ch, width))
        total, ys = 0.0, []
        # [AES17 5.2.11] against the analyzer's own power-line figure in the same bands, as vectors:
        # its pickup and the DAC's lie at the same multiples of the mains, at phases no one knows [design 11.2]
        own, unknown = _own_mains(inp, part, ch, mains)
        if own is not None:
            own_total = _db10(sum(10.0 ** (o / 10.0) for o in own))
            own_note = [f"the analyzer's own power-line figure in these bands, {_W.db(own_total, 'dBV')}, read with "
                        "its inputs shorted on this input range at this capture rate (7.6)"]
        else:
            own_total = None
            noise = _own_noise_dbv(inp, part, ch, width * len(centres))
            own_note = ([] if noise is None else
                        [f"the analyzer's own noise in these bands, {_W.db(noise, 'dBV')}, from its shorted-input "
                         "figure taken as white; its own power-line figure is not in its characterisation (7.6)"])
        for h, fc in enumerate(centres, start=1):
            _, rem = _C.band_parts(part.split, ch, fc - width / 2.0, fc + width / 2.0, fs=_fs(part), n=n)
            total += rem
            v = _db10(rem)
            ys.append(v)
            own_h = None if own is None else own[h - 1]
            rh = _value(f"powerLine:{h}", f"Power-line product at {_W.num(fc, 'Hz')}", v, UNIT_DBV, ch,
                        reason="nothing measurable in the band",
                        notes=(f"through {band_words}", "from the remainder (8.3)") + (
                            () if own_h is None else (f"the analyzer's own in this band, {_W.db(own_h, 'dBV')}, read with its inputs "
                                                  "shorted (7.6)",)))
            res.readings.append(_finish(rh, "6.5.1", base, own_db=own_h, kind="harmonic", margin_words=unknown))
        v = _db10(total)
        r = _value(key, label, v, UNIT_DBV, ch, reason="nothing measurable in the bands", notes=notes + own_note)
        res.readings.append(_finish(r, "6.5.1", base, own_db=own_total, kind="harmonic", margin_words=unknown))
        l2 = _l2_here(inp, part)
        own_l2 = None if own_total is None or l2[0] is None else own_total - l2[0]
        res.readings.append(_finish(_re_l2(l2, "powerLineReL2", "Power-line products re L2", v, ch,
                                           notes), "6.5.1", base, own_db=own_l2, kind="harmonic",
                                    margin_words=unknown))
        res.series.append(_A17.linked(Series(key=f"{key}:{ch}", label=f"Power-line products ({ch})",
                                             view="spectrum", x=list(centres), y=ys, x_unit="Hz", y_unit="dBV",
                                             channel=ch, kind="stem"),
                                      [f"powerLine:{h}" for h in range(1, len(centres) + 1)]))
        record[ch] = {"block": n, "ownDbv": own}
    res.record = {"powerLine": record, "remainderBlocks": blocks}
    res.summary = _summary(res, key, "Power-line products")
    return _with_notes(res)


# ---- [AES17 6.2.5] gain stability ------------------------------------------------------------------------------------

def gain_stability(inp: MeasInput) -> Result:
    """[AES17 6.2.5]: 997 Hz at -6 dB re L1 for an hour straight after warm-up [AES17 4.5], read at most a minute
    apart; the highest level less the lowest. The hour is judged on the span from first to last reading plus one
    interval, so sixty readings a minute apart meet it [design errata E9]. Each stab part's tone read in a third octave
    about it, a band-pass for a noisy device that is noted, not a departure [AES17 5.2.9; design errata E4]; its time
    from the part's capture meta "atS" (seconds from the first), else the parts' order with a departure saying the
    times are not known."""
    res = Result("aes17more.gain_stability")
    key, label = "gainStability", "Gain stability"
    parts = []
    out: Dict[str, Part] = {}
    for name, p in inp.parts_like("stab:").items():
        n = _num_of(name, "stab:")
        if n is not None and _not_ready(p) is None:
            parts.append((n, name, p))
        elif n is not None:
            out[name] = p
    if not parts:
        reason = NOT_MEASURED if not inp.parts_like("stab:") else _none_ready("no reading could be made on the grid",
                                                                              inp.parts_like("stab:"))
        return _absent(res, key, label, UNIT_DB, reason)
    parts.sort(key=lambda t: t[0])
    base = _general_departures(inp, *[p for _, _, p in parts])
    # every reading's tone, not the first one's alone: the first departure of each kind, with how many depart
    asked = [_as_asked("6.2.5", "the tone", inp, p, freq_hz=LIN_FREQ_HZ, level_db=STAB_LEVEL_DB) for _, _, p in parts]
    some = [ds for ds in asked if ds]
    if some:
        base += some[0] + ([] if len(some) == len(asked) and all(ds == some[0] for ds in some) else [
            f"AES17 6.2.5: {len(some)} of {len(asked)} readings did not use the tone that the clause specifies"])
    # the readings that could not be read, counted, with each reason (an overload before any other)
    why_out = dict.fromkeys(str(_not_ready(p)) for p in sorted(out.values(), key=lambda p: not p.capture.overloaded))
    lost = f"{len(out)} of {len(out) + len(parts)} readings could not be read: {'; '.join(why_out)}" if out else ""
    if lost:
        base.append(f"AES17 6.2.5: {lost}")
    times = [(p.capture.meta or {}).get("atS") for _, _, p in parts]
    covered = None
    if all(t is not None for t in times):
        ts = [float(t) for t in times]
        span = max(ts) - min(ts)
        gaps = [b - a for a, b in zip(ts, ts[1:])]
        # the hour of [AES17 6.2.5] read at most a minute apart [design errata E9]: n readings a minute apart stand for
        # n minutes (each reading the
        # level over its interval), so the span from first to last is given one interval's allowance. An hour at one
        # reading a minute (60 readings, 59 minutes first to last) meets the clause.
        covered = span + (min(max(gaps), STAB_GAP_S) if gaps else 0.0)
        if covered < STAB_HOUR_S * (1.0 - 1e-9):
            base.append(f"AES17 6.2.5: read over {_W.num(covered / 60.0, 'min')} (first to last reading, and one "
                        f"interval), not an hour")
        if gaps and max(gaps) > STAB_GAP_S:
            base.append(f"AES17 6.2.5: readings up to {_W.num(max(gaps), 's')} apart, more than a minute")
        x_unit = "s"
    else:
        ts = [float(n) for n, _, _ in parts]
        base.append("AES17 6.2.5: the readings' times are not recorded, so the hour and the minute apart are not shown")
        x_unit = "reading"
    record: Dict[str, Any] = {"parts": [name for _, name, _ in parts], "times": ts, "coveredS": covered}
    first = parts[0][2]
    for ch in _channels(first):
        tones = _tones(first, ch)
        if not tones:
            res.readings.append(dash(key, label, UNIT_DB, "the tone is not in the signal", channel=ch))
            continue
        f = tones[0]
        lv = [_tone_dbv(p, ch, f) for _, _, p in parts]
        ok = [v for v in lv if v is not None]
        notes = (f"{len(ok)} readings of the {_W.num(f, 'Hz')} tone, each in a third octave about it",
                 f"read through a band-pass about the tone (AES17 5.2.9, noted): {_level_band_words(f)}",
                 "highest less lowest", _level_ref_note(inp), "RMS")
        v = (max(ok) - min(ok)) if len(ok) >= 2 else None
        res.readings.append(_finish(_value(key, label, v, UNIT_DB, ch,
                                           reason="fewer than two readings" + (f": {lost}" if lost else ""),
                                           notes=notes), "6.2.5", base))
        res.series.append(Series(key=f"{key}:{ch}", label=f"Level ({ch})", view="stability", x=list(ts), y=lv,
                                 x_unit=x_unit, y_unit="dBV", channel=ch, kind="line"))
        record[ch] = {"levelsDbv": lv}
    res.record = {"gainStability": record}
    res.summary = _summary(res, key, "Gain stability")
    return _with_notes(res)


# ---- [AES17 6.8.3, 6.8.4] phase and group delay, by method a ---------------------------------------------------------

def _sent_line_phases(part: Part, ch: str) -> List[Tuple[float, float, float, int]]:
    """(freq, amp, phase at grid sample 0, cycles) of the tones sent on a channel. The grid's sample 0 is the sent
    signal's frame round(start_t rate) mod period (dac.clock.resample.to_grid, [design 8.2])."""
    sent = part.sent
    period = int(getattr(sent, "period", 0) or 0)
    rate = int(part.spec.rate)
    m = int(round(float(part.grid.start_t) * rate)) % period if period else 0
    out = []
    for ln in sent.lines:
        if ln.channel == ch and ln.role == "tone" and ln.amp > 0 and ln.cycles > 0:
            ph = float(ln.phase) + 2.0 * math.pi * ((int(ln.cycles) * m) % period) / period if period else ln.phase
            out.append((float(ln.freq), float(ln.amp), ph, int(ln.cycles)))
    out.sort()
    return out


def phase_delay(inp: MeasInput) -> Result:
    """[AES17 6.8.3 and 6.8.4] by method a: the phase against frequency less a straight-line fit, and the group delay.
    From the multitone part: each tone's fitted phase on the grid against the signal as sent. The coarse delay is
    removed first by cross-correlating the coherent part with the signal as sent (the lag of the largest correlation,
    in grid samples, the cross-correlation of [AES17 6.8.2 b] used only to align); the line is fitted from 20 Hz to the
    band-edge with every tone weighted alike [design 10.1]. Method a is the clause's transfer function method, here
    from the multitone's tones (a wideband signal of [AES17 A.3]) with both channels read at once where the clause
    measures each separately. The group delay is -d(phase)/d(omega) in seconds: [AES17 6.8.4] writes -d(phase)/df,
    which in hertz needs the 2 pi this takes in. There is no triggered capture, so the delay itself is not read: a
    reading of [AES17 6.8.1] [design 10.1]. Separate tones (f:*:-20) carry no common time between them without a
    triggered capture, so they can't give the phase across frequency."""
    res = Result("aes17more.phase_delay")
    key_p, label_p = "phaseLinearity", "Phase less a straight line, largest"
    key_g, label_g = "groupDelayVariation", "Group delay variation"
    if not inp.has("multitone"):
        reason = NOT_MEASURED
        if inp.parts_like("f:"):
            reason = ("the multitone part was not played: separate tones carry no common time without a triggered "
                      "capture (clause 6.8.1)")
        res.readings.append(dash(key_p, label_p, "°", reason))
        res.readings.append(dash(key_g, label_g, "µs", reason))
        res.summary = f"Phase and group delay: {reason}."
        return res
    part = inp.part("multitone")
    why = _not_ready(part)
    if why:
        res.readings.append(dash(key_p, label_p, "°", why))
        res.readings.append(dash(key_g, label_g, "µs", why))
        res.summary = f"Phase and group delay: {why}."
        return res
    base = _general_departures(inp, part, lowpass=False)       # fitted lines, as [AES17 6.2.3]'s are
    base.append("AES17 6.8.1: no triggered capture; the coarse delay is found by cross-correlation with the signal as "
                "sent, so the delay itself is not read")
    base += _as_asked("6.8.3", "the multitone", inp, part, level_db=PHASE_LEVEL_DB)
    # [AES17 6.8.3] measures each channel separately (and 6.8.4's group delay is computed from that phase): with the
    # multitone on both at once, leakage from the other channel can move the phase at the common tones
    if all(_sent_line_phases(part, c) for c in ("L", "R")):
        base.append("AES17 6.8.3: both channels carried the multitone at once, where each channel is to be measured "
                    "separately; leakage from the other channel can move the phase at the tones they share")
    edge = _band_edge(inp)
    fs = _fs(part)
    record: Dict[str, Any] = {"fitFromHz": PHASE_FIT_FROM_HZ, "fitToHz": edge, "weights": "equal"}
    period_g = int(part.grid.period or 0)
    for ch in _channels(part):
        sent = _sent_line_phases(part, ch)
        sent = [s for s in sent if PHASE_FIT_FROM_HZ <= s[0] <= edge]
        got = []
        for f, a, ph, cyc in sent:
            for lf in part.split.lines.get(ch, []):
                if abs(float(lf.line.freq) - f) <= 1e-6 and lf.amp_v > 0:
                    got.append((f, cyc, lf.amp_v / a, float(lf.phase) - ph))
                    break
        if len(got) < 3 or not period_g:
            reason = "fewer than three tones in the fit's range" if len(got) < 3 else "the part has no period"
            res.readings.append(dash(key_p, label_p, "°", reason, channel=ch))
            res.readings.append(dash(key_g, label_g, "µs", reason, channel=ch))
            continue
        f = np.array([g[0] for g in got])
        cyc = np.array([g[1] for g in got])
        h = np.array([g[2] * np.exp(1j * g[3]) for g in got])
        # the coarse delay: the cross-correlation of the coherent part with the signal as sent, over one grid period
        # [design 10.1, the row for 6.8.3; design 8.5]
        spec = np.zeros(period_g // 2 + 1, dtype=complex)
        np.add.at(spec, cyc, h)
        xc = np.fft.irfft(spec, period_g)
        # the absolute peak of the correlation [AES17 6.8.2 b]: an inverted path peaks negative, and its largest
        # positive value is a sidelobe. A multitone whose tones all have odd cycle counts correlates as strongly,
        # inverted, half a period away; on such a tie the positive peak is kept. Either way an inverted path shows as
        # half a turn in the line's constant, not its slope
        lag = int(np.argmax(xc)) if float(np.max(xc)) >= -float(np.min(xc)) * (1.0 - 1e-9) else int(np.argmin(xc))
        if lag > period_g // 2:
            lag -= period_g
        w = 2.0 * np.pi * f
        phase = np.unwrap(np.angle(h * np.exp(1j * w * lag / fs)))
        A = np.stack([np.ones_like(w), w], axis=1)
        coef = np.linalg.lstsq(A, phase, rcond=None)[0]
        dev = phase - A @ coef
        dev_deg = np.degrees(dev)
        gd = -np.diff(phase) / np.diff(w)                       # seconds, less the coarse lag
        gd_rel = gd - (-coef[1])
        fm = np.sqrt(f[1:] * f[:-1])
        worst_p = float(dev_deg[np.argmax(np.abs(dev_deg))])
        spread = float(np.max(gd) - np.min(gd)) * 1e6
        # the words [AES17 6.8.3] allows in place of its graph: "+x/-y degrees from f1 to f2", the largest above and
        # below the line
        form = _phase_form(float(np.max(dev_deg)), float(np.min(dev_deg)), float(f[0]), float(f[-1]))
        notes = (f"{len(got)} tones of the multitone from {_W.num(f[0], 'Hz')} to {_W.num(f[-1], 'Hz')}",
                 f"straight line fitted from {_W.num(PHASE_FIT_FROM_HZ, 'Hz')} to {_W.num(edge, 'Hz')}, every tone "
                 "weighted alike",
                 f"coarse delay removed by cross-correlation with the signal as sent: {_W.num(lag)} grid samples",
                 "method a")
        res.readings.append(_finish(Reading(key=key_p, label=label_p, value=worst_p, unit="°", channel=ch,
                                            notes=(form + " (clause 6.8.3's form)",) + notes), "6.8.3", base,
                                    reading_of=True))
        res.readings.append(_finish(Reading(key=key_g, label=label_g, value=spread, unit="µs", channel=ch,
                                            notes=notes + ("largest group delay less the smallest, between adjacent "
                                                           "tones",)), "6.8.4", base, reading_of=True))
        # no point is a reading of its own (the largest is phaseLinearity's figure), so none is taken for one
        res.series.append(_A17.linked(Series(key=f"phaseDeviation:{ch}", label=f"Phase less a straight line ({ch})",
                                             view="phase", x=list(map(float, f)), y=list(map(float, dev_deg)),
                                             x_unit="Hz", y_unit="°", channel=ch, kind="line", log_x=True),
                                      [None] * len(f)))
        # nor is any point of the group delay a reading (the variation is the spread of the curve, not a point of it)
        res.series.append(_A17.linked(Series(key=f"groupDelay:{ch}", label=f"Group delay less the line's ({ch})",
                                             view="delay", x=list(map(float, fm)), y=list(map(float, gd_rel * 1e6)),
                                             x_unit="Hz", y_unit="µs", channel=ch, kind="line", log_x=True),
                                      [None] * len(fm)))
        record[ch] = {"lagSamples": lag, "tones": len(got), "lineDelayUs": float(-coef[1] * 1e6),
                      "phaseForm": form, "phaseAboveDeg": float(np.max(dev_deg)), "phaseBelowDeg": float(np.min(dev_deg))}
    res.record = {"phaseDelay": record}
    forms = [f"{c} {record[c]['phaseForm']}" for c in ("L", "R") if isinstance(record.get(c), dict)]
    res.summary = _summary(res, key_g, "Group delay variation") + (
        " Phase less a straight line: " + "; ".join(forms) + "." if forms else "")
    return _with_notes(res)


def _phase_form(above: float, below: float, f1: float, f2: float) -> str:
    """The words [AES17 6.8.3] gives for its graph, its own example being "+1,0/-2,5 degrees from 20 Hz to 20 kHz"
    (the general form is [AES17 5.5.3]'s): "+1.0/−2.5° from 20 Hz to 20 kHz", the largest above the line, signed, and
    the largest below it."""
    up = max(above, 0.0)
    down = min(below, 0.0)
    return (f"{_W.num(up, signed=True)}/{_W.minus(_W.num(down, signed=True))}° from {_W.num(f1, 'Hz')} to "
            f"{_W.num(f2, 'Hz')}")


# ---- [AES17 6.4.3] out-of-band noise, in part ------------------------------------------------------------------------

def oob_noise(inp: MeasInput) -> Result:
    """[AES17 6.4.3] in part: digital zero [AES17 3.14] through the high-pass, from 26 kHz (1.3 times any other
    band-edge, [AES17 5.2.6]) to the capture's reach (86.4 kHz at 192 kHz capture, 172.8 kHz at 384), never under the
    standard's name: [AES17 5.2.6] asks for 200 kHz [design 10.1, the row for 5.2.6]. The start is
    dac.filters.highpass_lo, 1.3 times the band-edge below 20 kHz too (19.5 kHz for a 15 kHz band-edge)
    [AES17 5.2.6; design errata E10]. Judged by the three-times rule [AES17 5.2.11] against the analyzer's own noise in
    the same band (the characterisation's high_noise_dbv, the program's own addition to [design 7.6]), put at the device as
    the reading is (_own_high_noise); "not judged" without it."""
    res = Result("aes17more.oob_noise")
    key, label = "oobNoise", "Out-of-band noise"
    if not inp.has("zero"):
        return _absent(res, key, label, UNIT_DBV, NOT_MEASURED)
    part = inp.part("zero")
    why = _not_ready(part)
    if why:
        return _absent(res, key, label, UNIT_DBV, why)
    edge = _band_edge(inp)
    lo, top = _F.highpass_lo(edge), _reach(part)
    if top <= lo:
        return _absent(res, key, label, UNIT_DBV,
                       f"the capture reaches {_W.num(top / 1000.0, 'kHz')}, under the high-pass's "
                       f"{_W.num(lo / 1000.0, 'kHz')}: capture at 192 kHz")
    # the high-pass is no low-pass sum: [AES17 5.2.5]'s capture rate is not its concern, its reach is [AES17 5.2.6]
    base = _general_departures(inp, part, lowpass=False) + _F.highpass_departures(part.capture.fs, lo, edge)
    base += _A17.zero_departures("6.4.3", part)                                    # [AES17 6.4.3, 3.14]
    notes = (f"high-pass as a sum of bins from {_W.num(lo / 1000.0, 'kHz')} to {_W.num(top / 1000.0, 'kHz')}",
             "digital zero (dither alone)" if _A17.dithered_zero(part.spec) else "not digital zero (dither alone)",
             "RMS")
    record: Dict[str, Any] = {"fromHz": lo, "toHz": top, "bandEdgeHz": edge, "ownDbv": {}}
    for ch in _channels(part):
        v = _db10(_band(part, ch, lo, top))
        # [AES17 5.2.11] against the analyzer's own noise in the same band, on the level and on the level re L2 alike;
        # without that figure it may supply all of the reading: not judged
        own, unknown = _own_high_noise(inp, part, ch, lo, top)
        record["ownDbv"][ch] = own
        cz = _characterisation(inp)
        before = 0.0 if cz is None else min(cz.before(ch), 0.0)
        own_note = () if own is None else (_W.minus(
            f"the analyzer's own noise in this band, {_W.db(own, 'dBV')}, measured with its inputs shorted at this input "
            f"range and capture rate" + (f", and referred to the device with a Probe / preamp gain of "
                                         f"{_W.db(before, signed=True)}" if before else "")),)
        r = _value(key, label, v, UNIT_DBV, ch, reason="nothing measurable in the band", notes=notes + own_note)
        res.readings.append(_finish(r, "6.4.3", base, in_part=True, own_db=own, kind="noise",
                                    margin_words=unknown))
        l2 = _l2_here(inp, part)
        own_l2 = None if own is None or l2[0] is None else own - l2[0]
        res.readings.append(_finish(_re_l2(l2, "oobNoiseReL2", "Out-of-band noise re L2", v,
                                           ch, notes), "6.4.3", base, in_part=True, own_db=own_l2, kind="noise",
                                    margin_words=unknown))
    res.record = {"oobNoise": record}
    res.summary = _summary(res, key, "Out-of-band noise")
    return _with_notes(res)


# ---- [AES17 6.6.7] attenuation of images, in part --------------------------------------------------------------------

def images_from_hz(edge: float) -> float:
    """Where [AES17 6.6.7]'s high-pass sum starts for an upper band-edge `edge`: IMAGES_HP_FROM_HZ (24 kHz) for 20 kHz,
    and the same share over another band-edge (1.2 times it), so the band itself stays out and an image just above it
    (rate less the highest tone) is counted [design 10.1, its review I]. It lies between the band-edge and
    [AES17 5.2.6]'s 26 kHz, where the clause sets no response, so it is a note, not a departure. Below 20 kHz too
    (18 kHz for a 15 kHz band-edge), as [AES17 5.2.6] scales its own start below 20 kHz [design errata E10]: held at
    24 kHz it would leave out part of the clause's passband."""
    return IMAGES_HP_FROM_HZ * float(edge) / _T.UPPER_BAND_EDGE_HZ


def images(inp: MeasInput) -> Result:
    """[AES17 6.6.7] in part: the reference is 997 Hz at -20 dB re L1 (t20), its level all the standard low-pass passes
    (20 Hz to the band-edge, [AES17 5.2.5]); the tone swept in third-octave steps
    (image:<hz>), 20 Hz to the band-edge [design errata E5]; each output through the notch (second-order, Q at the high
    end of the range of [AES17 5.2.8]) and the high-pass, whose sum starts below the 26 kHz of [AES17 5.2.6] (from
    26 kHz the largest image of a 44.1 kHz DAC can go uncounted, [design 10.1, its review I]): at 24 kHz for a 20 kHz
    band-edge, 1.2 times another one (images_from_hz). Each step is the level after the filters relative to the
    reference, in dB, as [AES17 6.6.7] expresses it (negative: the images lie under the reference); where the image
    lines in the sum do not stand three times clear of the noise in it the level is an upper bound ("<"). The headline
    is the largest relative level over the steps, the worst case [AES17 6.6.7] allows in place of its graph. Beside
    each, the narrow band on its first image (the DAC's rate less the tone): the line fitted there relative to the
    reference, a bound where it does not stand three times clear of the noise in its bin, as the clause's option of a
    frequency-domain band-pass on the image allows [AES17 6.6.7, its "Optional"]."""
    res = Result("aes17more.images")
    key, label = "images", "Image products re the reference, largest"
    sweep = []
    for name, p in inp.parts_like("image:").items():
        f = _num_of(name, "image:")
        if f is not None:
            sweep.append((f, name, p))
    if not sweep:
        return _absent(res, key, label, UNIT_DB, NOT_MEASURED)
    if not inp.has("t20"):
        return _absent(res, key, label, UNIT_DB, "t20, the 997 Hz reference at −20 dB re L1: " + NOT_MEASURED)
    ref_part = inp.part("t20")
    why = _not_ready(ref_part)
    if why:
        return _absent(res, key, label, UNIT_DB, f"the reference: {why}")
    sweep.sort(key=lambda t: t[0])
    edge = _band_edge(inp)
    hp_from = images_from_hz(edge)
    # the reference through the standard low-pass, a sum of bins of the band, so the capture rate of [AES17 5.2.5] is
    # its concern; the sweep through the high-pass, whose reach is its concern [AES17 5.2.6], not the capture rate
    base = _general_departures(inp, ref_part)
    if _reach(ref_part) < edge:
        # the standard low-pass passes to the band-edge [AES17 5.2.5]; the reference's sum stops at the reach
        base.append(f"AES17 5.2.5: the reference is read to {_W.num(_reach(ref_part) / 1000.0, 'kHz')}, short of "
                    f"the band-edge ({_W.num(edge / 1000.0, 'kHz')}) the standard low-pass passes")
    base += [d for d in _general_departures(inp, *[p for _, _, p in sweep], lowpass=False) if d not in base]
    base += _as_asked("6.6.7", "the reference", inp, ref_part, freq_hz=LIN_FREQ_HZ, level_db=IMAGES_LEVEL_DB)
    lv_off = [d for _, _, p in sweep for d in _as_asked("6.6.7", "the sweep", inp, p, level_db=IMAGES_LEVEL_DB)]
    base += lv_off[:1]
    record: Dict[str, Any] = {"highPassFromHz": hp_from, "notchQ": IMAGES_NOTCH_Q, "steps": [],
                              "relativeTo": "the 997 Hz reference at -20 dB re L1"}
    worst: Dict[str, Tuple[float, Reading]] = {}
    for ch in _channels(ref_part):
        rt = _tones(ref_part, ch)
        # the reference level as the clause reads it: all the standard low-pass passes, 20 Hz to the band-edge
        # [AES17 6.6.7, 5.2.5], not the fitted 997 Hz line alone
        ref_p = (_band(ref_part, ch, _G.AES17_LOW_HZ, min(edge, _reach(ref_part)), lowpass=True) if rt else 0.0) or None
        xs, ys, ks = [], [], []
        read_names = set()                  # the parts of the sweep this channel read, each by its own name
        for f_asked, name, p in sweep:
            ikey, ilabel = f"images:{_k(f_asked)}", f"Image products re the reference, tone at {_W.num(f_asked, 'Hz')}"
            nkey, nlabel = (f"imageNarrow:{_k(f_asked)}",
                            f"First image of the {_W.num(f_asked, 'Hz')} tone re the reference, narrow band")
            w = _not_ready(p)
            tones = [] if w else _tones(p, ch)
            if w or not tones or ref_p is None:
                why = w or ("the tone is not in the signal" if ref_p is not None else "the reference was not found")
                res.readings.append(dash(ikey, ilabel, UNIT_DB, why, channel=ch))
                res.readings.append(dash(nkey, nlabel, UNIT_DB, why, channel=ch))
                continue
            f0 = tones[0]
            top = _reach(p)
            deps = list(_F.highpass_departures(p.capture.fs, hp_from, edge))
            # a start between the band-edge and [AES17 5.2.6]'s passband lies where the clause sets nothing: a note
            start = ()
            if float(edge) < hp_from < _F.highpass_lo(edge):
                start = (f"the high-pass sum starts at {_W.num(hp_from / 1000.0, 'kHz')}, between the band-edge and "
                         f"{_W.num(_F.highpass_lo(edge) / 1000.0, 'kHz')}, where AES17 5.2.6 sets no response, so "
                         f"an image just above the band-edge is counted (at 44.1 kHz the largest lies at 24.1 kHz)",)
            notch = _F.Notch(f0=f0, q=IMAGES_NOTCH_Q, shape="second-order")
            notes = (f"high-pass as a sum of bins from {_W.num(hp_from / 1000.0, 'kHz')} to "
                     f"{_W.num(top / 1000.0, 'kHz')}",) + start + (notch.describe() + f" at {_W.num(f0, 'Hz')}",
                     "dB: the level after the notch and high-pass relative to the 997 Hz reference at −20 dB re L1, "
                     "read through the standard low-pass (negative: under it)", "RMS")
            if top <= hp_from:
                res.readings.append(dash(ikey, ilabel, UNIT_DB, f"the capture reaches {_W.num(top / 1000.0, 'kHz')}, "
                                         f"under {_W.num(hp_from / 1000.0, 'kHz')}", channel=ch))
                res.readings.append(dash(nkey, nlabel, UNIT_DB, "the image is beyond the capture's reach", channel=ch))
                continue
            # per tone: where none of this tone's images (the rate's multiples less and plus it) lies in the sum's
            # band, the sum holds only noise, and a bound from it would read as a figure for images it never saw
            beyond = _no_image_in_reach(float(p.spec.rate), f0, hp_from, top)
            if beyond:
                res.readings.append(dash(ikey, ilabel, UNIT_DB, beyond, channel=ch))
                res.readings.append(dash(nkey, nlabel, UNIT_DB, beyond, channel=ch))
                record["steps"].append({"channel": ch, "toneHz": f0, "relativeDb": None, "bound": None,
                                        "why": beyond})
                continue
            coh, rem = _C.band_parts(p.split, ch, hp_from, top, fs=_fs(p), notch=notch)
            rel = _db10((coh + rem) / ref_p) if coh + rem > 0 else None
            bound = None
            if rel is not None and coh < rem * 10.0 ** (_T.THREE_TIMES_DB / 10.0):
                bound = "<"
            r = _value(ikey, ilabel, rel, UNIT_DB, ch, reason="nothing measurable in the band", notes=notes,
                       bound=bound, departures=deps)
            if bound:
                r.notes = r.notes + ("the images do not stand three times clear of the noise in the sum: they lie "
                                     "at most this high",)
            r = _finish(r, "6.6.7", base, in_part=True)
            res.readings.append(r)
            if rel is not None and (ch not in worst or rel > worst[ch][0]):
                worst[ch] = (rel, r)
            xs.append(f0)
            ys.append(rel)
            ks.append(ikey)
            if rel is not None:
                read_names.add(name)
            # the narrow band on the first image, rate - f
            fi = float(p.spec.rate) - f0
            ai = _fit_amp(p, ch, fi)
            if ai is None or fi >= top:
                res.readings.append(dash(nkey, nlabel, UNIT_DB, "the first image is not on the line list or is beyond "
                                         "the capture's reach", channel=ch))
            else:
                sp = _rem_spec(p, ch)
                nb = float(np.interp(fi, sp.f, _S.density(sp))) ** 2 * (_fs(p) / len(p.split.remainder[ch]))
                line_p = ai * ai / 2.0
                floor = nb * 10.0 ** (_T.THREE_TIMES_DB / 10.0)
                if line_p >= floor:
                    rn = Reading(key=nkey, label=nlabel, value=10.0 * math.log10(line_p / ref_p), unit=UNIT_DB,
                                 channel=ch)
                else:
                    rn = Reading(key=nkey, label=nlabel, value=10.0 * math.log10(floor / ref_p), unit=UNIT_DB,
                                 channel=ch, bound="<")
                rn.notes = (f"the line at {_W.num(fi, 'Hz')} (the DAC's rate less the tone), fitted on the grid",
                            "dB relative to the 997 Hz reference, read through the standard low-pass (negative: "
                            "under it)") + (
                    ("the line does not stand three times clear of the noise in its bin: it lies at most this high",)
                    if rn.bound else ())
                res.readings.append(_finish(rn, "6.6.7", base, in_part=True))
            record["steps"].append({"channel": ch, "toneHz": f0, "relativeDb": rel, "bound": bound})
        res.series.append(_A17.linked(Series(key=f"{key}:{ch}", label=f"Image products re the reference ({ch})",
                                             view="images", x=xs, y=ys, x_unit="Hz", y_unit="dB", channel=ch,
                                             kind="points", log_x=True), ks))
        if ch in worst:
            rel, r = worst[ch]
            # [AES17 6.6.7]'s worst case is over the tones read: one that could not be read leaves the whole sweep's
            # worst case unknown, and says so
            unread = [f for f, name, _ in sweep if name not in read_names]
            n_read = len(sweep) - len(unread)
            over = (f"the largest over {len(sweep)} tones" if not unread else
                    f"the largest over {n_read} of {len(sweep)} tones")
            deps = r.departures + ((f"AES17 6.6.7: the worst case is over {n_read} of the {len(sweep)} tones; "
                                    + ", ".join(_W.num(f, "Hz") for f in unread)
                                    + " could not be read, so it is not the whole sweep's",) if unread else ())
            res.readings.append(Reading(key=key, label=label, value=rel, unit=UNIT_DB, channel=ch, bound=r.bound,
                                        notes=r.notes + (over,), departures=deps, named=r.named))
        elif any(s_.get("why") for s_ in record["steps"] if s_["channel"] == ch):
            res.readings.append(dash(key, label, UNIT_DB, "no image of any tone of the sweep lies within the "
                                                          "capture's reach", channel=ch))
        else:
            res.readings.append(dash(key, label, UNIT_DB, "no tone of the sweep could be read", channel=ch))
    # [AES17 6.6.7]: 20 Hz to the band-edge in steps of a third of an octave at most, judged on each channel's tones
    # read (dac.meas.aes17.sweep_coverage_departures)
    res.record = {"images": record, _A17.SWEEP_COVERAGE_RECORD: [
        _A17.coverage_group("6.6.7", ch, {f"images:{_k(f)}": f for f, _, _ in sweep}, step="third", edge=edge,
                            rate=int(sweep[0][2].spec.rate), also=[key] + [f"imageNarrow:{_k(f)}" for f, _, _ in sweep])
        for ch in _channels(ref_part)]}
    _A17.sweep_coverage_departures(res)
    res.summary = _summary(res, key, "Image products re the reference, largest")
    return _with_notes(res)


def _no_image_in_reach(rate: float, f0: float, lo: float, top: float) -> Optional[str]:
    """Why no image of the tone f0 from a DAC at `rate` lies in the sum's band [lo, top) (the capture's reach), in
    words, or None when one does. The first image (rate - f0) is named, and the capture rate whose usable share
    reaches it. Images lie at the rate's multiples less and plus the tone (the image products of [AES17 3.6])."""
    k_most = int(top // rate) + 2
    for k in range(1, k_most + 1):
        for f in (k * rate - f0, k * rate + f0):
            if lo <= f < top:
                return None
    first = rate - f0
    from dac.sink.files import CAPTURE_RATES       # here: dac.sink.files imports the runner, which imports dac.meas
    reach = [fs for fs in sorted(CAPTURE_RATES) if _F.CAPTURE_USABLE_SHARE * fs > first]
    could = (f"; a capture at {_W.num(reach[0] / 1000.0, 'kHz')} reaches it"
             + (" (where the 384 kHz sample rate is allowed)" if reach[0] >= 384000 else "") if reach else "")
    if first < lo:
        return (f"no image of the {_W.num(f0, 'Hz')} tone lies in the sum's band: the first, at "
                f"{_W.num(first / 1000.0, 'kHz', n=4)}, is under its {_W.num(lo / 1000.0, 'kHz')}")
    return (f"no image of the {_W.num(f0, 'Hz')} tone lies within the capture's reach: the first, at "
            f"{_W.num(first / 1000.0, 'kHz', n=4)}, is past the {_W.num(top / 1000.0, 'kHz')} the capture is read to"
            f"{could}")


# ---- [AES17 6.6.8] overload ------------------------------------------------------------------------------------------

def overload(inp: MeasInput) -> Result:
    """[AES17 6.6.8]: 997 Hz at 3 dB over L1, only for a DAC whose L1 is 3 dB or more under full scale (else a dash
    saying why; the design's condition, [design 10.1]). Read: the output level and how far it falls short of L2 plus
    3 dB (the program's own readings beside the clause's, so under no clause's name, [design 0, rule 3]), and the
    unweighted THD+N of [AES17 6.3.1] in 20 Hz to the band-edge (second-order notch of the setting's Q) against the
    total through the same band, over 20 % (-14 dB) being the clause's strong sign of rollover: the one figure named
    by the clause."""
    res = Result("aes17more.overload")
    key, label = "overloadLevel", "Output at 3 dB over L1"
    if inp.l1_dbfs is None:
        return _absent(res, key, label, UNIT_DBV, "L1, the maximum input level, is not known")
    if inp.l1_dbfs > -OVERLOAD_MIN_UNDER_FS_DB + 1e-9:
        return _absent(res, key, label, UNIT_DBV,
                       f"L1 is {_W.db(inp.l1_dbfs, 'dBFS')}, less than {_W.db(OVERLOAD_MIN_UNDER_FS_DB)} under full "
                       f"scale: a tone {_W.db(OVERLOAD_OVER_DB)} over L1 can't be played")
    if not inp.has("over"):
        return _absent(res, key, label, UNIT_DBV, NOT_MEASURED)
    part = inp.part("over")
    why = _not_ready(part)
    if why:
        return _absent(res, key, label, UNIT_DBV, why)
    base = _general_departures(inp, part, notch=True)          # its THD+N reads through the setting's notch
    base += _as_asked("6.6.8", "the tone", inp, part, freq_hz=LIN_FREQ_HZ, level_db=OVERLOAD_OVER_DB)
    rollover: Dict[str, Optional[bool]] = {}
    edge = min(_band_edge(inp), _reach(part))
    q = float(_dac(inp).get("notchQ") or _T.AES17_NOTCH_Q)
    played = _re_l1(inp, part)
    played_hz = _played_freq(part)
    played_words = ("at a level not in the part's description" if played is None else
                    f"at {_W.db(played)} re L1 ({_W.db(played + float(inp.l1_dbfs), 'dBFS')})")
    for ch in _channels(part):
        tones = _tones(part, ch)
        if not tones:
            res.readings.append(dash(key, label, UNIT_DBV, "the tone is not in the signal", channel=ch))
            continue
        f0 = tones[0]
        lvl = _tone_dbv(part, ch, f0)
        # the level and frequency as the part was played, not as the clause asks (departures say where they differ)
        notes = (f"{_W.num(played_hz or f0, 'Hz')} {played_words}", "the tone read in a third octave about it", "RMS")
        res.readings.append(_companion(_value(key, label, lvl, UNIT_DBV, ch, reason="the tone was not found",
                                              notes=notes), base))
        ckey, clabel = "overloadShortfall", "Shortfall from L2 plus 3 dB"
        if inp.l2_v is None or not inp.l2_v > 0 or lvl is None:
            res.readings.append(dash(ckey, clabel, UNIT_DB, "L2, the maximum output level, is not known"
                                     if lvl is not None else "the tone was not found", channel=ch))
        else:
            # L2 put on the range this tone was read on; where that step is not characterised the figure says it is as read
            l2_dbv, words, deps = _l2_here(inp, part, f"L2 ({{l2}}) plus {_W.db(OVERLOAD_OVER_DB)}, minus the output")
            res.readings.append(_companion(Reading(key=ckey, label=clabel, value=l2_dbv + OVERLOAD_OVER_DB - lvl,
                                                   unit=UNIT_DB, channel=ch, notes=(words,), departures=tuple(deps)), base))
        notch = _F.Notch(f0=f0, q=q, shape="second-order")
        # both through the standard low-pass, flat to both ends [AES17 5.2.5]
        resid = _band(part, ch, _G.AES17_LOW_HZ, edge, notch=notch, lowpass=True)
        total = _band(part, ch, _G.AES17_LOW_HZ, edge, lowpass=True)
        v = None if _db10(resid) is None or _db10(total) is None else _db10(resid) - _db10(total)
        # the verdict of [AES17 6.6.8]: THD+N over 20 % (-14 dB) is a strong sign of rollover
        rollover[ch] = None if v is None else v > OVERLOAD_ROLLOVER_DB
        verdict = ([] if v is None else [_W.minus(
            f"over {_W.db(OVERLOAD_ROLLOVER_DB)} (20 %): a strong sign of rollover (clause 6.6.8's sign)" if rollover[ch]
            else f"under {_W.db(OVERLOAD_ROLLOVER_DB)} (20 %): no sign of rollover (clause 6.6.8's sign)")])
        res.readings.append(_finish(_value("overloadThdn", "THD+N at 3 dB over L1", v, UNIT_DB, ch,
                                           reason="nothing measurable in the band",
                                           notes=tuple(verdict) + (f"20 Hz to {_W.num(edge, 'Hz')}", notch.describe(),
                                                                   "residual over the total through the same band",
                                                                   "RMS")),
                                    "6.6.8", base, own_db=None, kind="noise"))
    res.record = {"overload": {"l1Dbfs": inp.l1_dbfs, "overDb": OVERLOAD_OVER_DB, "rollover": rollover,
                               "rolloverOverDb": OVERLOAD_ROLLOVER_DB}}
    res.summary = _summary(res, key, "Output at 3 dB over L1")
    seen = sorted(c for c, v in rollover.items() if v)
    if seen:
        res.summary += f" Rollover strongly indicated on {' and '.join(seen)} (THD+N over 20 %, clause 6.6.8's sign)."
    elif rollover and all(v is False for v in rollover.values()):
        res.summary += " No sign of rollover (THD+N under 20 %, clause 6.6.8's sign)."
    return _with_notes(res)


# ---- summaries -------------------------------------------------------------------------------------------------------

def _summary(res: Result, key: str, words: str) -> str:
    parts = []
    for r in res.readings:
        if r.key == key:
            parts.append(f"{r.channel or 'both'} {r.words()}")
    return f"{words}: " + ("; ".join(parts) if parts else "nothing read") + "."
