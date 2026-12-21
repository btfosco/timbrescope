"""Measurements beyond the standard: [design 10.2] X1 to X5, X9 to X13, X16, X17 and X25, with [design T1],
[design T11] and the ripple echoes of [design Appendix B].

Every procedure is `def name(inp: MeasInput) -> Result` and reads only the parts of [design 7.6] it names; a part not
played gives dashes saying "not measured in this run", and a part that never reached the DAC's grid gives dashes with
the runner's reason (dac.meas.grid_why). None of these figures may be labelled AES17 [design 10.2; design 0, rule 3]:
every reading's `named` is empty, and each says in its label and notes its band, weighting, detector and what its dB
is relative to [design 11.1], since a noise figure means nothing without them [Dunn AN-5 p. 108].

Levels come from the split of [design 8.3] (dac.clock.coherent): a tone, a harmonic, an image or a product is its
fitted line (or, for a signal split by its period average, its bin of the averaged period); a band is
dac.clock.coherent.band_sum, the coherent lines read without a window plus the remainder through one, so noise is
always read from power averages [design 7.3; Dunn AN-5 p. 80] and every band is fixed in hertz. The split is the
program's own method [design 8.3].

Spectra (X1, X9) are drawn the way [design 10.2 X1] asks: the floor from the remainder's power average, each display
cell the power mean of its bins (a plot that keeps the highest bin of each point skews the floor, [Dunn AN-5 p. 58]),
labelled as noise in the window's noise bandwidth (1.5 bins for Hann, [Heinzel 2002, C.4]; [Dunn AN-5 pp. 78-80])
and never as "in one bin"; the lines as stems at their fitted levels (the maximum, not a mean); on a log axis the
first bins, which are the window's spread of DC, are marked.

Choices this module makes where the design leaves room, each a named constant below with its section:
- SINAD, SNR and ENOB (X2) are read from 20 Hz to half the DAC's rate, the band ENOB's formula assumes (a perfect
  N-bit path then reads N - 0.8 bits, from the dithered floor of [Dunn AN-5 p. 109]); the band is printed.
- Excess noise (X2) is the measured noise over the ideal dithered floor of the word length (dithered whether or not
  the part was), in dB: positive when the path adds noise. [design 10.2 X2]'s "the ideal dithered floor less the
  measured floor" reads the other way if the floors are levels in dBFS: one sign is kept, and the reading's words say
  which.
- The pass-band edge (X10) is stated for a deviation of PASS_EDGE_DEV_DB from the 1 kHz response, as
  [Dunn AN-5 p. 88] quotes an edge for a stated deviation; ripple is read up to RIPPLE_REGION_SHARE of the frequency
  where the response first falls RIPPLE_EDGE_DB, after a polynomial of degree RIPPLE_DETREND_DEGREE (the slow slopes,
  which [Dunn AN-5 p. 94] allows for) is taken off.
- A peak's shortfall (X12) is compression when it is more than a re-read moves a level (REREAD_LEVEL_TOL_DB,
  [design 7.2 item 3]). Its products are read [design 10.2 X12; design errata E14]: the products are the change against
  the same tone 3.01 dB lower at the same frequency, the lower copy's lines at the odd multiples scaled up by the tone's
  own ratio between the two copies as read and taken off the full-level ones as vectors, so the tone's own images (which
  fall on those multiples) cancel and what is left is what did not scale. The design's text (products at odd multiples
  of a quarter of the rate) would read the filter's image rejection, which is why the errata replace it. The program's
  own parts of this reading: both copies turned to the phase as sent (so a flat gain or phase step between them, such as
  two ranges, cancels too), the allowance for the two signals' own code rounding, and the clipping rule. The figure is
  that change; clipping [design T11] is called only where the change also stands CLIP_OVER_SMOOTH_DB clear of what a
  smooth third-order law would change those same lines by over the 3.01 dB (the program's own rule), since a DAC's
  ordinary distortion does not scale with the tone either. The lines themselves are readings too, each named for what
  lies there.
- A product of a tone pair (X16) that falls on an image of either tone (j rate +- f1 or f2, within one bin of the
  record) is left out of the products' sum and shown as a dash saying so ([design 8.3] lists images as the filter's;
  [design errata E15]: design 10.2 X16 sums every listed product; the errata leave out those on a tone's image and
  name them).
- A sum of lines read against the noise in their bins (X4's harmonic part, X12's products, X16's products) is a figure
  only where it stands LINE_SEEN_OVER_NOISE_DB clear of that noise; else a "<" bound [design 11.2].
- A wide-band residual that holds the tone's own images (X3 to the capture's reach, X9) names those that weigh in it,
  as X25 marks them (an image not yet attenuated reads as distortion, [Dunn AN-5 p. 98]): they are the filter's, not
  distortion. A THD+N whose band does not hold the tone (X12's 20 kHz band for a tone at a quarter of 88.2 kHz and up)
  is a dash saying so.
- A waveform averaged in step (X11, X12's headroom signals) is refused, with the reason, when its periods disagree with
  their average (PERIODS_DEPART_SHARE): the record then holds more than the repeated signal.

Several measurements here come, through the design, from sources with no key in the program's list: Audio Science
Review's and the SBAF posting standards' DAC measurements (X1, X3, X5, X9, X11, X17), the FADGI linearity figure (X5)
and the design's independent review (X11, X12, X13). Those are cited by their place in the design. Pages of
[Dunn AN-5] and [AP 2700] are the printed page numbers. Corrections in the design's errata, which the code follows
where the design's text differs, are cited as [design errata E14].
"""
from __future__ import annotations

import dataclasses
import functools
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from dac import filters as _F
from dac import levels as _L
from dac import spectra as _S
from dac import standing as _ST
from dac import text as _W
from dac import thresholds as _T
from dac.clock import coherent as _C
from dac.meas import aes17 as _A17
from dac.meas import grid_why
from dac.model import NOT_MEASURED, LineFit, MeasInput, Part, Reading, Result, Series, Split, Standing, dash

# ---------------------------------------------------------------------------------------------------------------------
# Constants of this module, each with its section of the design and its source where it has one. Thresholds shared
# with other modules live in dac.thresholds and are bound here to their own objects. A value marked "a starting
# value" is the build's judgement, for the bench to set [design 15.2]; it has no publication behind it.
# ---------------------------------------------------------------------------------------------------------------------

CHANNELS = ("L", "R")
LOW_HZ = _F.LOWPASS_LO_HZ                   # [design 10.1; AES17 5.2.5]: every band sum starts at 20 Hz, so DC and
                                            # sub-audio hum stay out
GUARD_HZ = _T.GUARD_HZ                      # [design 7.3]: the guard round a tone, fixed in hertz
HARMONICS_MAX = 10                          # [design 8.3]: harmonics 2 to this, as dac.clock.coherent.line_list lists
                                            # them
LINE_SEEN_OVER_NOISE_DB = _A17.LINE_SEEN_OVER_NOISE_DB   # [design 11.2]: a line stands this far over the noise in its
                                            # own bin, or it is a "<" bound there (a starting value, held in
                                            # dac.meas.aes17)
LINE_NOISE_SIDE_HZ = 50.0                   # [design 11.2]: the noise in a line's bin is read from the remainder this
                                            # far either side (the program's own choice)
IMAGE_APART_BINS = 1.0                      # [design 8.3; design 10.2 X16]: a product within this many bins of the
                                            # whole record of a tone's own image is one line with it, and can't be told
                                            # from the filter's image
NOT_ANALYSED = "the part was not analysed onto the DAC's grid"
NOT_BEYOND = "None of these figures is AES17's (10.2)."

# X1: one-tone spectra
X1_PARTS = (("t0", 0.0), ("t1", -1.0), ("t60", -60.0), ("t90", -90.0))   # [design 10.2 X1]: 0, -1, -60, -90 dB re
                                            # L1 ([design 7.6])
X1_LINEAR_HZ = 24000.0                      # [design 10.2 X1]: linear to 24 kHz ...
X1_NEAR_HZ = 1100.0                         # ... linear to 1.1 kHz ...
X1_LOG_FROM_HZ = 1.0                        # ... and a log axis from about here (or the first bin)
DISPLAY_CELLS = 800                         # [design 10.2 X1; Dunn AN-5 p. 58]: a drawn floor is read into this many
                                            # cells, each the power mean of its bins (a plot's pixels); lines are drawn
                                            # apart at their maximum
SPECTRUM_WINDOW = "hann"                    # [design 7.3]: the remainder's window, as band_sum reads it (noise
                                            # bandwidth 1.5 bins, [Heinzel 2002, C.4])

# X2: SINAD, SNR, ENOB, SFDR, excess noise
ENOB_OFFSET_DB = 1.76                       # [design 10.2 X2]: ENOB = (SINAD - 1.76 dB + back-off) / 6.02, an ideal
                                            # undithered converter's 6.02 N + 1.76 dB turned round (textbook; no source
                                            # in the program's list)
ENOB_DB_PER_BIT = 6.02
DITHERED_SHORT_BITS = 0.8                   # [design 10.2 X2]: a perfect N-bit path fed dithered N-bit data reads
                                            # N - 0.8 (its floor, 3.01 - 6.02 N dBFS [Dunn AN-5 p. 109], through ENOB's
                                            # formula)
TPDF_LSB2 = 0.25                            # [design 5.2; AES17 5.1.3]: TPDF of +-1 LSB (LSB^2/6) and rounding
                                            # (LSB^2/12) together, LSB^2/4, as in [Dunn AN-5 p. 109]
ROUNDING_LSB2 = 1.0 / 12.0                  # [design 5.2]: rounding alone, for an undithered signal
BITS_AS_DB_SETTING = "bitsAsDbOver6"        # [design 10.2 X2]: "bits" as dB over 6 only when asked (dac settings; off
                                            # when absent)

# X3: variants
ASR_BAND_HZ = 22400.0                       # [design 10.2 X3]: THD+N in 22.4 kHz (Audio Science Review's band; no key)
FULL_LEVEL_WITHIN_DB = 1.0                  # [design 10.2 X3]: a part within this of L1 counts as at full level (a
                                            # starting value)
QP_WEIGHTING = "468"                        # [design 10.2 X3]: the 468 weighting [BS.468-4 section 1] with the
                                            # quasi-peak detector [BS.468-4 section 2]

# X4: THD+N against level in parts
NOISE_LIMITED_OVER_DB = 10.0                # [design 10.2 X4]: a level whose noise part stands this far over its
                                            # harmonics is noise-limited and joins the fit (a starting value, as
                                            # LINE_SEEN_OVER_NOISE_DB)

# X5: linearity
LIN_REF_DBFS = -20.0                        # [design 10.2 X5]: against -20 dBFS (Audio Science Review's form; no key)
LIN_REF_TOL_DB = 2.5                        # the part nearest -20 dBFS within this is the reference: half of
                                            # [AES17 6.3.7]'s 5 dB steps (aes17more.LIN_STEP_DB), whose levels are re
                                            # L1 and so miss -20 dBFS whenever L1 is not a multiple of 5 dB under full
                                            # scale
LIN_STD_SPAN_DBFS = (-105.0, -5.0)          # [design 10.2 X5]: the standard deviation from -5 to -105 dBFS (FADGI's
                                            # form; no key)
LIN_LOWEST_DBFS = -120.0                    # [design 10.2 X5]: on to -120 dBFS where noise allows

# X9: one high tone seen wide
X9_HZ, X9_DBFS, X9_RATE = 19100.0, -1.0, 44100   # [design 10.2 X9]: 19.1 kHz at -1 dBFS at 44.1 kHz (SBAF's; no
                                                 # key)
AS_ASKED_FREQ_SHARE = 0.01                  # a part played further than this share from its frequency is noted
AS_ASKED_LEVEL_DB = 0.5                     # ... or further than this from its level

# X10: the reconstruction filter
FILTER_LEVEL_DBFS = -20.0                   # [design 10.2 X10]: stepped tones at -20 dBFS
FILTER_TOP_SHARE = 0.47                     # ... to 0.47 of the rate, the range of [Dunn AN-5 p. 93]'s pass-band sweep
FILTER_REF_HZ = 1000.0                      # [design 10.2 X10; Dunn AN-5 p. 88]: deviation against 1 kHz
FILTER_REF_NEAR_OCT = 1.0 / 3.0             # a stepped tone within this many octaves of 1 kHz stands for the response
                                            # there; further off, the pass-band figures from tones alone are dashes
PASS_EDGE_DEV_DB = 0.1                      # [design 10.2 X10]: the pass-band edge for this deviation (a starting
                                            # value: [AES17 5.2.5]'s flatness; the design asks only that it be stated,
                                            # as [Dunn AN-5 p. 88] does)
RIPPLE_EDGE_DB = 1.0                        # [design 10.2 X10]: ripple is read below where the response first falls
                                            # this far ...
RIPPLE_REGION_SHARE = 0.9                   # ... up to this share of that frequency
RIPPLE_FROM_HZ = LOW_HZ
RIPPLE_DETREND_DEGREE = 4                   # [design 10.2 X10]: "ripple apart from slow slopes" ([Dunn AN-5 p. 94]): a
                                            # polynomial of this degree in f (the program's own choice)
RIPPLE_MIN_POINTS = 16                      # fewer response points in the region than this: no ripple figure
RIPPLE_SLOW_CYCLES = 2.0                    # a ripple with fewer cycles than this over the region is a slope, not ripple
IN_MIN_SHARE = 1e-3                         # a noise bin sent this far under the median is not used for the response
FLOOR_MEET_DB = LINE_SEEN_OVER_NOISE_DB     # [design 10.2 X10]: where the response stands within this of the reference
                                            # trace, the attenuation is "more than x dB"
NO_OVERSAMPLING_SETTING = "doesNotOversample"   # [design 10.2 X10]: the sin x / x overlay only when the user says so
                                                # (dac settings)

# X11: impulse and step
IMPULSE_BEFORE_S, IMPULSE_AFTER_S = 0.002, 0.004    # the window drawn round the impulse and the step
FOLD_NEAR_SHARE = 0.8                       # [design 10.2 X11]: energy from this share of the capture's folding
FOLD_ENERGY_DB = -60.0                      # frequency up, this far under the waveform's own, is labelled (starting
                                            # values)
OVERSAMPLE = 16                             # peaks found by oversampling the capture this many times
                                            # (levels.true_peak's least; oversampling for peaks, [Dunn AN-5 p. 41])
PERIODS_DEPART_SHARE = 0.01                 # [design 8.3]: a waveform averaged in step whose periods depart from their
PERIODS_NOISE_TIMES = 8.0                   # average by more than this share of its peak, and more than this many times
                                            # their own robust scatter, holds more than the repeated signal (a starting
                                            # value: X12's 1 % rule, so nothing it could call clipping passes)

# X12: peaks between samples, headroom
COMPRESSION_SEEN_DB = _T.REREAD_LEVEL_TOL_DB   # [design 7.2 item 3]: a shortfall beyond what a re-read moves a level is
                                               # compression
HEADROOM_DEPART_SHARE = 0.01                # [design 10.2 X12]: a waveform departing from its scaled lowest copy by
                                            # this share of its peak is clipped (or wrapped) (a starting value)
X12_THDN_HZ = _T.UPPER_BAND_EDGE_HZ         # [design 10.2 X12]: THD+N in 20 kHz
CLIP_OVER_SMOOTH_DB = LINE_SEEN_OVER_NOISE_DB  # [design 10.2 X12]: products are called clipping only where the change
                                            # stands this far over what a third-order law gives the same lines over
                                            # 3.01 dB (a starting value, as LINE_SEEN_OVER_NOISE_DB: a law ruled by its
                                            # fifth-order term comes to 9.5 dB over it, still inside)

# X13: folding
FOLDING_RATE_SETTING = "foldingRate"        # [design 10.2 X13]: the folding rate, a setting (dac settings; the DAC's
                                            # rate unless given)
X13_PARTS = ("wide", "t0", "t1")

# X16: pairs
PAIR_ORDER_MAX = 4                          # [design 10.2 X16]: products to the fourth order (18 + 20 kHz's 4 kHz,
                                            # which [AES17 6.3.5]'s sum of the second and third orders leaves out)
PRODUCT_HALF_HZ = 20.0                      # [design 10.2 X16]: each product read as the power within this of its
                                            # line ...
PRODUCT_SPACING_SHARE = 0.4                 # ... and never past this share of the way to the nearest other line
BAND_MIN_BINS = 8                           # a narrow band is read with at least this many bins to its width

# X17: multitone, notched noise
NOTCH_PART_PREFIX = "noise:notched"         # [design 10.2 X17]: a notched-noise part ([design 7.6] names none yet; this
                                            # name is the program's own)

# X25: compression against frequency
IMAGE_MARK_DB = 10.0                        # [design 10.2 X25; Dunn AN-5 p. 98]: an image within this of the residual's
                                            # power is marked (a starting value)


class _Dash(Exception):
    """A reading that can't be made, with its reason [design 0, rule 2]."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------------------------------

def _db10(p) -> Optional[float]:
    try:
        p = float(p)
    except (TypeError, ValueError):
        return None
    return 10.0 * math.log10(p) if p > 0 and math.isfinite(p) else None


def _db20(a) -> Optional[float]:
    try:
        a = float(a)
    except (TypeError, ValueError):
        return None
    return 20.0 * math.log10(a) if a > 0 and math.isfinite(a) else None


def _k(v: float) -> str:
    """A number for a machine key: whole numbers without a point (-80, 1000), else up to three decimals."""
    v = float(v)
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.3f}".rstrip("0").rstrip(".")


def _hz(v: float) -> str:
    return _W.num(v, "Hz", n=4)


def _khz(v: float) -> str:
    return _W.num(float(v) / 1000.0, "kHz")


def _num_of(name: str, prefix: str) -> Optional[float]:
    rest = name[len(prefix):].split(":")[0]
    try:
        v = float(rest)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _dac(inp: MeasInput) -> Dict[str, Any]:
    return dict((inp.settings or {}).get("dac") or {})


def _edge(inp: MeasInput) -> float:
    v = _dac(inp).get("bandEdge")
    try:
        return float(v) if v else _T.UPPER_BAND_EDGE_HZ
    except (TypeError, ValueError):
        return _T.UPPER_BAND_EDGE_HZ


def _channels(part: Part) -> List[str]:
    chans = str(getattr(part.spec, "channels", "LR") or "LR")
    return [c for c in CHANNELS if c in chans] or list(CHANNELS)


def _why(part: Part) -> Optional[str]:
    """Why the part can't be read on the grid, or None when it can."""
    if part.capture.overloaded:
        return "the analyzer's input was overloaded on this capture"
    if part.grid is None or part.split is None:
        why = grid_why(part)
        return f"{NOT_ANALYSED}: {why}" if why else NOT_ANALYSED
    return None


def _reach(part: Part) -> float:
    """The highest frequency a reading can go to: 0.45 of the capture rate (dac.filters.highpass_top, [design 2.3]),
    inside the grid."""
    return float(min(_F.highpass_top(part.capture.fs), part.grid.fs / 2.0))


def _fs(part: Part) -> int:
    return int(part.grid.fs)


_SPLITS: List[Tuple[Any, Split]] = []          # the last few local splits, by the split they stand for
_SPLITS_KEPT = 4


def _split_mains(part: Part) -> Tuple[float, ...]:
    """The mains frequencies the part's split was made with: the project's (capture meta "mainsHz", 50 or 60), else
    both, as dac.run.analyse_part passes them to dac.clock.coherent.split."""
    hz = (part.capture.meta or {}).get("mainsHz") if part.capture is not None else None
    if isinstance(hz, (int, float)) and not isinstance(hz, bool) and hz > 0:
        return (float(hz),)
    return tuple(_T.MAINS_HZ)


def _signal_bins(part: Part, ch: str) -> np.ndarray:
    """The bins of the part's period holding a line the channel was sent (dac.clock.coherent.signal_bins over the
    sent lines below half the grid's rate, as the split takes them): never given back to the remainder."""
    fs = _fs(part)
    lines = [ln for ln in getattr(part.sent, "lines", ()) or () if 0.0 < ln.freq < fs / 2.0 and ln.channel == ch]
    return _C.signal_bins(lines, int(part.grid.period), fs)


def kept_bins(part: Part, ch: Optional[str] = None) -> np.ndarray:
    """The bins of a period-averaged part's period that the split gave back to the remainder for lying near the mains or
    a USB frame rate (dac.clock.coherent.mains_bins, [design 8.3]), with the same mains and the same kept set as the
    split (the bins of the lines the channel was sent stay coherent, signal_bins): for one channel, or with ch None
    those of either. Empty for a period clear of them, and for a split of lines."""
    sp = part.split
    if sp is None or part.grid is None or sp.method != "period-average" or part.grid.period <= 0:
        return np.zeros(0, dtype=int)
    g, fs, n = int(part.grid.period), _fs(part), len(sp.remainder["L"])
    mains = _split_mains(part)
    # on the grid's clock, as the split takes them [design 8.3]
    got = [_C.mains_bins(g, fs, n, mains=mains, keep=_signal_bins(part, c), clock=part.grid.fit,
                         start_t=part.grid.start_t) for c in ((ch,) if ch else CHANNELS)]
    return np.unique(np.concatenate(got)) if len(got) > 1 else got[0]


def _split(part: Part) -> Split:
    """The split these readings take. A period average whose period has bins near the mains or a USB frame rate had
    them given back to the remainder [design 8.3], all but those of the lines the signal sends (the split keeps those:
    signal_bins); what the codes carry there beside the listed lines (the quantisation of an undithered tone, a
    product at a sixth of 48 kHz, 8 kHz, a USB frame rate) went with them. Then the whole average is kept as the
    coherent part here, the hum not locked to the period having averaged down with everything else. Otherwise
    (kept_bins empty) the part's own split. The program's own handling [design 8.3]."""
    sp = part.split
    if kept_bins(part).size == 0:
        return sp
    for orig, local in _SPLITS:
        if orig is sp:
            return local
    g = int(part.grid.period)
    coh, rem = {}, {}
    for ch in CHANNELS:
        x = np.asarray(part.grid.left if ch == "L" else part.grid.right, dtype=float)
        coh[ch] = np.resize(_C.period_average(x, g), len(x))
        rem[ch] = x - coh[ch]
    local = Split(method=sp.method, lines=sp.lines, coherent=coh, remainder=rem)
    _SPLITS.insert(0, (sp, local))
    del _SPLITS[_SPLITS_KEPT:]
    return local


def _kept_note(part: Part) -> List[str]:
    k = kept_bins(part)
    if k.size == 0:
        return []
    fs = ", ".join(_hz(float(i) * _fs(part) / part.grid.period) for i in k[:4])
    return [f"the period's bins at {fs} lie near the mains or a USB frame rate: kept in the averaged period here, "
            "not given back to the remainder (8.3)"]


def _bsum(part: Part, ch: str, lo: float, hi: float, *, weight: str = "none", notch=None,
          n: Optional[int] = None, lowpass: bool = False) -> float:
    """The band sum from lo to hi; lowpass True where the band is AES17's standard low-pass from 20 Hz to the
    band-edge, flat through both ends [AES17 5.2.5] (dac.clock.coherent.band_sum's lowpass)."""
    if hi <= lo:
        return 0.0
    return float(_C.band_sum(_split(part), ch, lo, hi, fs=_fs(part), weight=weight, notch=notch, n=n,
                             lowpass=lowpass))


def _bparts(part: Part, ch: str, lo: float, hi: float, n: Optional[int] = None) -> Tuple[float, float]:
    if hi <= lo:
        return 0.0, 0.0
    return _C.band_parts(_split(part), ch, lo, hi, fs=_fs(part), n=n)


def _tones_sent(part: Part, ch: str) -> List[Any]:
    """The lines sent as tones on that channel, strongest first."""
    out = [ln for ln in getattr(part.sent, "lines", ()) or () if ln.channel == ch and ln.role == "tone"
           and ln.amp > 0 and ln.freq > 0]
    return sorted(out, key=lambda ln: -ln.amp)


def _line_fit(part: Part, ch: str, f: float, role: Optional[str] = None) -> Optional[LineFit]:
    for lf in part.split.lines.get(ch, []):
        if abs(float(lf.line.freq) - f) <= max(1e-6, 1e-9 * f) and (role is None or lf.line.role == role):
            return lf
    return None


def _tone(part: Part, ch: str) -> LineFit:
    """The fitted line of the strongest tone sent on ch (a dash when there is none)."""
    why = _why(part)
    if why:
        raise _Dash(why)
    sent = _tones_sent(part, ch)
    if not sent:
        raise _Dash(f"no tone was sent on the {ch} channel")
    lf = _line_fit(part, ch, float(sent[0].freq))
    if lf is None:
        raise _Dash("the tone is not among the split's lines")
    if not lf.amp_v > 0:
        raise _Dash("the tone was not found in the capture")
    return lf


def _vfs(tone: LineFit) -> float:
    """Volts of peak per full-scale peak, from a tone's fitted line and its amplitude as sent."""
    return float(tone.amp_v) / float(tone.line.amp)


def _fs_power(vfs: float) -> float:
    """The power (V^2) of a full-scale sine: the reference of dBFS (an RMS level against a full-scale sine)."""
    return 0.5 * vfs * vfs


def _value(key: str, label: str, value: Optional[float], unit: str, ch: str, *, reason: str,
           notes: Sequence[str] = (), bound: Optional[str] = None) -> Reading:
    """A number, or a dash with the reason when there is no finite figure [design 0, rule 2]; never under AES17's name
    [design 10.2]."""
    if value is None or not math.isfinite(float(value)):
        return dash(key, label, unit, reason, channel=ch, notes=tuple(notes))
    return Reading(key=key, label=label, value=float(value), unit=unit, channel=ch, bound=bound, notes=tuple(notes))


def _absent(key: str, label: str, unit: str, reason: str = NOT_MEASURED, channels: Sequence[str] = CHANNELS
            ) -> List[Reading]:
    return [dash(key, label, unit, reason, channel=c) for c in channels]


@functools.lru_cache(maxsize=None)
def _overlap() -> float:
    """The spectrum window's recommended overlap [Heinzel 2002, section 10], computed once."""
    return _S.recommended_overlap(SPECTRUM_WINDOW)


def _rem_spec(part: Part, ch: str, n: Optional[int] = None) -> _S.Spec:
    """The remainder's power average exactly as band_sum reads it (Hann at its recommended overlap)."""
    r = np.asarray(_split(part).remainder[ch], dtype=float)
    fs = _fs(part)
    nb = _C.remainder_block(len(r), fs) if n is None else int(n)
    return _S.power_average(r, fs, nb, window=SPECTRUM_WINDOW, overlap=_overlap(),
                            detrend="record")


def _band_less_guards(sp: _S.Spec, lo: float, hi: float, centres: Sequence[float]) -> np.ndarray:
    """Each bin's share of its cell inside [lo, hi] and outside the guard round every centre [design 7.3]: the guards'
    union within the band, as disjoint spans, each span's share subtracted (shares of one cell are spans of it, so
    they are subtracted, not multiplied, as dac.spectra.band_power does with removed bins). The program's own method."""
    spans: List[List[float]] = []
    for f in sorted(float(c) for c in centres):
        a, z = max(lo, f - GUARD_HZ), min(hi, f + GUARD_HZ)
        if z <= a:
            continue
        if spans and a <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], z)
        else:
            spans.append([a, z])
    w = _S.bin_weights(sp, lo, hi)
    for a, z in spans:
        w = w - _S.bin_weights(sp, a, z)
    return np.clip(w, 0.0, None)


def _block_for(part: Part, ch: str, width_hz: float) -> Optional[int]:
    """band_sum's block length made longer (a power of two the record still holds) while a bin is wider than the band
    over BAND_MIN_BINS. None keeps band_sum's own."""
    n_rec = len(part.split.remainder[ch])
    fs = _fs(part)
    n = _C.remainder_block(n_rec, fs)
    base = n
    while fs / n > width_hz / BAND_MIN_BINS and 2 * n <= n_rec:
        n *= 2
    return None if n == base else n


def _note_block(blocks: Dict[str, Dict[str, List[int]]], name: str, ch: str, n: Optional[int]) -> Optional[int]:
    """Keep a block length other than band_sum's own for the record's "remainderBlocks" {part: {channel: [blocks]}}, so
    the run's record states the averages a reading rests on [design 11.1]; n passes through."""
    if n is not None:
        got = blocks.setdefault(name, {}).setdefault(ch, [])
        if int(n) not in got:
            got.append(int(n))
    return n


def _bin_noise(part: Part, ch: str, f: float) -> float:
    """The noise power (V^2) in one bin of the record at f, from the remainder either side of it [design 11.2]."""
    lo, hi = max(LOW_HZ, f - LINE_NOISE_SIDE_HZ), min(f + LINE_NOISE_SIDE_HZ, 0.5 * _fs(part))
    if hi <= lo:
        return 0.0
    _, rem = _bparts(part, ch, lo, hi)
    n_rec = len(part.split.remainder[ch])
    return rem / (hi - lo) * (_fs(part) / float(n_rec))


def _line_amp(part: Part, ch: str, f: float) -> Optional[float]:
    """A line's fitted peak volts at f: the split's own fit when it is listed ("lines"), else its bin of the averaged
    period ("period-average"); None when f is on neither."""
    lf = _line_fit(part, ch, f)
    if lf is not None:
        return float(lf.amp_v)
    if part.split.method == "period-average" and part.grid.period > 0:
        g = int(part.grid.period)
        u = f * g / _fs(part)
        k = int(round(u))
        if abs(u - k) > 1e-6 or not 0 < k < g / 2.0:
            return None
        avg = np.asarray(_split(part).coherent[ch][:g], dtype=float)
        return float(2.0 * abs(np.fft.rfft(avg)[k]) / g)
    return None


def _line_vec(part: Part, ch: str, f: float) -> Optional[complex]:
    """A line at f as a vector, peak volts and cosine phase at grid sample 0, read as _line_amp reads its size."""
    lf = _line_fit(part, ch, f)
    if lf is not None:
        return complex(float(lf.amp_v) * np.exp(1j * float(lf.phase)))
    if part.split.method == "period-average" and part.grid.period > 0:
        g = int(part.grid.period)
        u = f * g / _fs(part)
        k = int(round(u))
        if abs(u - k) > 1e-6 or not 0 < k < g / 2.0:
            return None
        avg = np.asarray(_split(part).coherent[ch][:g], dtype=float)
        return complex(2.0 * np.fft.rfft(avg)[k] / g)
    return None


def _line_floor_v2(part: Part, ch: str, f: float) -> float:
    """The noise power (V^2) a line at f is read against: one bin of the record for a fitted line; one bin of the
    averaged period, the remainder's noise there over the periods averaged, for a period average (the program's own,
    [design 11.2])."""
    if _line_fit(part, ch, f) is None and part.split.method == "period-average" and part.grid.period > 0:
        g = int(part.grid.period)
        periods = max(1, int(part.grid.periods) or len(part.split.remainder[ch]) // g)
        lo, hi = max(LOW_HZ, f - LINE_NOISE_SIDE_HZ), min(f + LINE_NOISE_SIDE_HZ, 0.5 * _fs(part))
        _, rem = _bparts(part, ch, lo, hi) if hi > lo else (0.0, 0.0)
        per_hz = rem / (hi - lo) if hi > lo else 0.0
        return per_hz * (_fs(part) / g) / periods * _C.remainder_noise_factor(max(2, periods))
    return _bin_noise(part, ch, f)


def _seen(p: float, floor: float) -> bool:
    return p > floor * 10.0 ** (LINE_SEEN_OVER_NOISE_DB / 10.0)


def _seen_or_bound(p: float, floor: float, ref: float) -> Tuple[Optional[float], Optional[str]]:
    """[design 11.2]: a power p (V^2) read through noise of power floor, in dB re ref: the figure when it stands
    LINE_SEEN_OVER_NOISE_DB clear of that noise, else a "<" bound at the larger of the reading and that margin over the
    noise (never a figure where there is only noise). (dB or None, None or "<")."""
    if _seen(p, floor):
        return _db10(p / ref), None
    return _db10(max(p, floor * 10.0 ** (LINE_SEEN_OVER_NOISE_DB / 10.0)) / ref), "<"


def _tone_images(tones: Sequence[float], rate: float, top: float) -> List[Tuple[float, int, int, float]]:
    """[design 8.3]: the tones' own images below top, (Hz, j, sign, tone Hz) of j rate + sign x tone, j from 1 (the
    images of sampling at the rate, [Dunn AN-5 p. 86])."""
    out = []
    for t in tones:
        j = 1
        while j * rate - t < top:
            for s in (-1, 1):
                f = j * rate + s * t
                if 0.0 < f < top:
                    out.append((f, j, s, float(t)))
            j += 1
    return out


def _image_at(f: float, images: Sequence[Tuple[float, int, int, float]], tol: float
              ) -> Optional[Tuple[float, int, int, float]]:
    """The tone's image within tol of f (the reading's resolution), or None: a line there can't be told from it."""
    best = min(images, key=lambda im: abs(im[0] - f), default=None)
    return best if best is not None and abs(best[0] - f) <= tol else None


def _image_words(im: Tuple[float, int, int, float], rate: float) -> str:
    f, j, s, t = im
    return (f"it coincides with an image of the tone at {_hz(t)} ({'' if j == 1 else f'{j} × '}{_khz(rate)} "
            f"{'−' if s < 0 else '+'} {_khz(t)} = {_khz(f)}): the filter's image and a product there can't be told "
            "apart")


def _image_notes(part: Part, ch: str, tone: LineFit, lo: float, hi: float, resid: float,
                 skip: Sequence[float] = ()) -> List[str]:
    """X25's marking [design 10.2 X25] for any residual whose band holds the tone's own images: those seen over the
    noise in their bins and within IMAGE_MARK_DB of the residual are named, since they read as distortion there
    ([Dunn AN-5 p. 98]; [design 8.3]: they are the filter's). Images at the frequencies in skip are left to the caller,
    which names them already."""
    rate, f0 = float(part.spec.rate), float(tone.line.freq)
    out = []
    for f, j, s, t in _tone_images((f0,), rate, hi + 1.0):
        if not lo <= f <= hi or any(abs(f - x) <= max(1e-6, 1e-9 * f) for x in skip):
            continue
        a = _line_amp(part, ch, f)
        if a is None:
            continue
        p = 0.5 * a * a
        if _seen(p, _line_floor_v2(part, ch, f)) and resid > 0 and p >= resid * 10.0 ** (-IMAGE_MARK_DB / 10.0):
            out.append(_W.minus(f"the tone's image at {_khz(f)} ({_W.db(_db20(a / tone.amp_v), 'dBc')}) is in this "
                                "figure: the filter's, not distortion"))
    return out


def _resolution_hz(part: Part, ch: str) -> float:
    """The reading's resolution: one bin of the whole record on the grid (lines closer than this are one line)."""
    return IMAGE_APART_BINS * _fs(part) / float(max(1, len(part.split.remainder[ch])))


def _level_dbfs(part: Part) -> Optional[float]:
    lvl = getattr(part.spec, "level", None)
    return None if lvl is None else float(lvl)


def _level_words(inp: MeasInput, part: Part) -> str:
    """[design 11.1]: the test level and what it is relative to."""
    lvl = _level_dbfs(part)
    if lvl is None:
        return "no test level (digital zero)"
    if inp.l1_dbfs is None:
        return _W.minus(f"test level {_W.db(lvl, 'dBFS')} (L1 not known in this run)")
    return _W.minus(f"test level {_W.db(lvl - float(inp.l1_dbfs))} re L1 ({_W.db(lvl, 'dBFS')})")


def _record(inp: MeasInput, parts: Dict[str, Part], **extra) -> Dict[str, Any]:
    """[design 11.1]: what the reading rests on, part by part."""
    rec: Dict[str, Any] = {"detector": "RMS", "guardHz": GUARD_HZ, "l1Dbfs": inp.l1_dbfs, "l2V": inp.l2_v,
                           "named": "", "note": NOT_BEYOND}
    rec["parts"] = {n: {"range": int(p.capture.input_range), "captureRate": int(p.capture.fs),
                        "rate": int(p.spec.rate), "bits": int(p.spec.bits), "dither": p.spec.dither,
                        "seed": int(p.spec.seed), "digest": p.capture.digest,
                        "periods": int(p.grid.periods) if p.grid else None,
                        "gridFs": int(p.grid.fs) if p.grid else None,
                        "levelDbfs": _level_dbfs(p)} for n, p in parts.items()}
    rec.update(extra)
    return rec


def _summary(res: Result, key: str, what: str) -> str:
    bits = []
    for ch in CHANNELS:
        r = res.reading(key, ch)
        if r is not None and r.channel == ch:
            bits.append(f"{r.words()} ({ch})")
    if not bits:
        r = res.reading(key)
        if r is not None:
            bits.append(r.words())
    return (f"{what} " + ", ".join(bits) + ".") if bits else f"{what}: no reading."


def _characterisation(inp: MeasInput):
    if not inp.analyzer:
        return None
    from dac.capture import Characterisation
    if isinstance(inp.analyzer, Characterisation):
        return inp.analyzer
    try:
        return Characterisation.from_json(inp.analyzer)
    except (KeyError, TypeError, ValueError):
        return None


def _white_hz(lo: float, hi: float, weight: str = "none") -> float:
    """The width in Hz that white noise keeps in [lo, hi] through the weighting (its power gain integrated)."""
    if hi <= lo:
        return 0.0
    f = np.linspace(lo, hi, 4001)
    g = np.ones_like(f) if weight in (None, "none") else _F.weighting(weight, f)
    return float(np.sum(0.5 * (g[1:] + g[:-1]) * np.diff(f)))


def _own_noise_v2(inp: MeasInput, part: Part, ch: str, lo: float, hi: float, weight: str = "none") -> Optional[float]:
    """The analyzer's own noise (V^2) in [lo, hi] through the weighting, taken as white from its 20 Hz to 20 kHz
    figure on this part's range and capture rate [design 7.6]; None without a characterisation of them."""
    cz = _characterisation(inp)
    if cz is None:
        return None
    try:
        n = cz.own_noise(part.capture.input_range, part.capture.fs, ch)
    except ValueError:
        return None
    if n is None:
        return None
    return 10.0 ** (float(n) / 10.0) * _white_hz(lo, hi, weight) / (_T.UPPER_BAND_EDGE_HZ - LOW_HZ)


# ---- drawing a spectrum -------------------------------------------------------------------------------------------------

def _cells(f: np.ndarray, p: np.ndarray, lo: float, hi: float, n_cells: int, log: bool) -> Tuple[List[float], List[float]]:
    """The bins from lo to hi read into display cells, each the power mean of its bins ([design 10.2 X1]: a floor drawn
    from the highest bin per pixel overstates it, [Dunn AN-5 p. 58]). Fewer bins than cells: each bin its own point."""
    sel = (f >= lo) & (f <= hi)
    fb, pb = f[sel], p[sel]
    if fb.size == 0:
        return [], []
    if fb.size <= n_cells:
        return [float(x) for x in fb], [float(x) for x in pb]
    if log:
        edges = np.geomspace(max(lo, fb[0]), hi, n_cells + 1)
    else:
        edges = np.linspace(lo, hi, n_cells + 1)
    idx = np.clip(np.searchsorted(edges, fb, side="right") - 1, 0, n_cells - 1)
    count = np.bincount(idx, minlength=n_cells)
    sums = np.bincount(idx, weights=pb, minlength=n_cells)
    fsum = np.bincount(idx, weights=fb, minlength=n_cells)
    keep = count > 0
    return [float(x) for x in fsum[keep] / count[keep]], [float(x) for x in sums[keep] / count[keep]]


def _to_db(p: Sequence[float], ref: float) -> List[Optional[float]]:
    out = []
    for v in p:
        d = _db10(v / ref) if ref > 0 else None
        out.append(None if d is None else round(d, 4))
    return out


def _spec_words(sp: _S.Spec) -> str:
    return (f"Hann window, {sp.n} points, {sp.averages} averages ({_W.num(sp.effective_averages)} effective); floor as "
            f"noise in the window's noise bandwidth, {_W.num(sp.nbw_bins)} bins ({_W.num(sp.nbw_hz, 'Hz')}), not in "
            f"one bin")


def _nbw_note(sp: _S.Spec) -> str:
    return (f"noise in the window's noise bandwidth: {_W.num(sp.nbw_bins)} bins of {_W.num(sp.bin_hz, 'Hz')} "
            f"({_W.num(sp.nbw_hz, 'Hz')}) of a Hann window, not in one bin; {sp.n} points, {sp.averages} averages "
            f"({_W.num(sp.effective_averages)} effective)")


def _stems(part: Part, ch: str, lo: float, hi: float, ref: float) -> Tuple[List[float], List[Optional[float]]]:
    """The fitted lines from lo to hi standing over the noise in their bins, as (Hz, dB re ref)."""
    xs, ys = [], []
    for lf in part.split.lines.get(ch, []):
        f = float(lf.line.freq)
        if not (lo <= f <= hi) or not lf.amp_v > 0:
            continue
        p = 0.5 * lf.amp_v ** 2
        if not _seen(p, _bin_noise(part, ch, f)):
            continue
        xs.append(f)
        ys.append(_to_db([p], ref)[0])
    order = np.argsort(xs) if xs else []
    return [xs[i] for i in order], [ys[i] for i in order]


def _spectrum_series(part: Part, ch: str, name: str, sp: _S.Spec, ref: float, unit: str, *, view: str, lo: float,
                     hi: float, log: bool, what: str) -> List[Series]:
    """A spectrum as two traces: the floor (the remainder's bins, each cell their power mean, scaled as noise in the
    window's noise bandwidth: amp^2 = pwr x nbw [Heinzel 2002, section 9; Dunn AN-5 p. 79]) and the lines as stems at
    their fitted levels."""
    out: List[Series] = []
    amp2 = sp.pwr * sp.nbw_bins
    x, p = _cells(sp.f, amp2, lo, hi, DISPLAY_CELLS, log)
    if x:
        out.append(Series(key=f"{view}:{name}:{ch}:floor", label=f"{what}, floor ({_spec_words(sp)})", view=view,
                          x=x, y=_to_db(p, ref), x_unit="Hz", y_unit=unit, channel=ch, log_x=log))
    sx, sy = _stems(part, ch, lo, hi, ref)
    if sx:
        out.append(Series(key=f"{view}:{name}:{ch}:lines", label=f"{what}, lines (each its fitted level)",
                          view=view, x=sx, y=sy, x_unit="Hz", y_unit=unit, channel=ch, kind="stem", log_x=log))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# X1: one-tone spectra [design 10.2 X1]
# ---------------------------------------------------------------------------------------------------------------------

def _x1_parts(inp: MeasInput) -> List[Tuple[str, float, Part]]:
    return [(n, d, inp.part(n)) for n, d in X1_PARTS if inp.has(n)]


def x1_spectra(inp: MeasInput) -> Result:
    """[design 10.2 X1]: one-tone spectra at 0, -1, -60 and -90 dB re L1 (parts t0, t1, t60, t90), as Series linear to
    24 kHz, linear to 1.1 kHz, on a log axis and as noise density per root hertz; each spectrum states its points,
    averages and window, and its floor is labelled as noise in the window's noise bandwidth
    [Dunn AN-5 pp. 78-80; Heinzel 2002, C.4]. The levels and views are the design's (after Audio Science Review and the
    SBAF posting standards, which have no key). Readings: the floor from 20 Hz to the band-edge as noise in that
    bandwidth (dBFS) and as a density (nV per root hertz)."""
    res = Result(procedure="spectra.x1_spectra")
    parts = _x1_parts(inp)
    if not parts:
        res.readings = _absent("floor", "Spectrum floor", "dBFS")
        res.summary = f"One-tone spectra: {NOT_MEASURED}."
        return res
    edge = _edge(inp)
    record: Dict[str, Any] = {}
    nbw_seen = None
    for name, db, part in parts:
        for ch in _channels(part):
            key, label = f"floor:{_k(db)}", f"Spectrum floor, {_W.db(db)} re L1 tone"
            dkey, dlabel = f"floorDensity:{_k(db)}", f"Spectrum floor as a density, {_W.db(db)} re L1 tone"
            try:
                tone = _tone(part, ch)
            except _Dash as e:
                res.readings += [dash(key, label, "dBFS", e.reason, channel=ch),
                                 dash(dkey, dlabel, "nV/√Hz", e.reason, channel=ch)]
                continue
            vfs = _vfs(tone)
            ref = _fs_power(vfs)
            sp = _rem_spec(part, ch)
            nbw_seen = sp
            reach = _reach(part)
            hi = min(edge, reach)
            sel = (sp.f >= LOW_HZ) & (sp.f <= hi)
            mean_pwr = float(np.mean(sp.pwr[sel])) if np.any(sel) else 0.0
            notes = [_nbw_note(sp), f"power mean of the remainder's bins from {_hz(LOW_HZ)} to {_hz(hi)}",
                     "dBFS: against a full-scale sine, the DAC's full scale from the tone's own line",
                     _level_words(inp, part), NOT_BEYOND]
            res.readings.append(_value(key, label, _db10(mean_pwr * sp.nbw_bins / ref), "dBFS", ch,
                                       reason="nothing was read under the tone", notes=notes))
            dens = math.sqrt(mean_pwr / sp.bin_hz) * 1e9 if mean_pwr > 0 else None
            res.readings.append(_value(dkey, dlabel, dens, "nV/√Hz", ch, reason="nothing was read under the tone",
                                       notes=[f"from {_hz(LOW_HZ)} to {_hz(hi)}, the window's noise bandwidth taken out",
                                              _level_words(inp, part), NOT_BEYOND]))
            what = f"{_W.db(db)} re L1 ({_W.db(_level_dbfs(part) or 0.0, 'dBFS')}), {ch}"
            res.series += _spectrum_series(part, ch, name, sp, ref, "dBFS", view="spectrum", lo=0.0,
                                           hi=min(X1_LINEAR_HZ, reach), log=False, what=f"Spectrum to 24 kHz, {what}")
            res.series += _spectrum_series(part, ch, name, sp, ref, "dBFS", view="spectrum-near", lo=0.0,
                                           hi=min(X1_NEAR_HZ, reach), log=False, what=f"Spectrum to 1.1 kHz, {what}")
            lo_log = max(X1_LOG_FROM_HZ, sp.bin_hz)
            res.series += _spectrum_series(part, ch, name, sp, ref, "dBFS", view="spectrum-log", lo=lo_log,
                                           hi=min(X1_LINEAR_HZ, reach), log=True, what=f"Spectrum, log axis, {what}")
            # [design 10.2 X1]: the first bins on a log axis are the window's spread of DC, marked
            spread = (_S.LOBE_BINS[SPECTRUM_WINDOW] + 0.5) * sp.bin_hz
            res.series.append(Series(key=f"spectrum-log:{name}:{ch}:dc", label=(
                f"the window's spread of DC (the first {_S.LOBE_BINS[SPECTRUM_WINDOW]} bins): not the signal"),
                view="spectrum-log", x=[lo_log, spread], y=[None, None], x_unit="Hz", y_unit="dBFS", channel=ch,
                kind="band", log_x=True, role="reference"))
            dens_all = _S.density(sp)
            x, p = _cells(sp.f, dens_all ** 2, lo_log, reach, DISPLAY_CELLS, True)
            if x:
                res.series.append(Series(key=f"density:{name}:{ch}", label=(
                    f"Noise density, {what} ({_spec_words(sp)}; a line here reads low by the noise bandwidth)"),
                    view="density", x=x, y=_to_db(p, 1.0), x_unit="Hz", y_unit="dBV/√Hz", channel=ch, log_x=True))
            record.setdefault(name, {})[ch] = dict(sp.to_json(), nbwHz=sp.nbw_hz, toneHz=float(tone.line.freq))
    res.record = _record(inp, {n: p for n, _, p in parts}, spectra=record, window=SPECTRUM_WINDOW)
    if nbw_seen is not None:
        res.summary = (f"One-tone spectra at {len(parts)} level(s); floors as noise in "
                       f"{_W.num(nbw_seen.nbw_bins)} bins of a Hann window, not in one bin.")
    else:
        res.summary = "One-tone spectra: no part could be read."
    return res


# ---------------------------------------------------------------------------------------------------------------------
# X2: SINAD, SNR, ENOB, SFDR, excess noise [design 10.2 X2]
# ---------------------------------------------------------------------------------------------------------------------

def ideal_floor_dbfs(bits: int, dithered: bool, lo: float, hi: float, rate: float) -> float:
    """The ideal floor of an N-bit path (dBFS) in [lo, hi]: TPDF dither and rounding, LSB^2/4, white to half the rate
    (rounding alone, LSB^2/12, when undithered), against a full-scale sine of peak 2^(N-1) LSB ([design 5.2]:
    3.01 - 6.02 N to half the rate when dithered, [Dunn AN-5 p. 109], which also scales it to a 20 kHz band; the dither
    is [AES17 5.1.3]'s)."""
    var = TPDF_LSB2 if dithered else ROUNDING_LSB2
    share = max(0.0, min(hi, rate / 2.0) - lo) / (rate / 2.0)
    fs_power = 0.5 * (2.0 ** (int(bits) - 1)) ** 2
    return 10.0 * math.log10(var * share / fs_power)


def enob_bits(sinad_db: float, backoff_db: float) -> float:
    """[design 10.2 X2]: ENOB = (SINAD - 1.76 dB + back-off) / 6.02, back-off the tone's distance under full scale
    (positive). The formula is the textbook one for an ideal undithered converter; it has no source in the program's
    list."""
    return (float(sinad_db) - ENOB_OFFSET_DB + float(backoff_db)) / ENOB_DB_PER_BIT


def _judged_sinad(inp: MeasInput, part: Part, ch: str, r: Reading, tone: LineFit, lo: float, hi: float) -> Reading:
    """SINAD with its standing [design 11.2, 12.7]. Its residual is noise and harmonics together, so it is judged
    against the analyzer's own noise in the band and its loopback harmonics in band, as powers [design 7.6], as
    THD+N is [AES17 5.2.11]: without the noise, not judged; with a harmonic in band of the orders characterised whose
    loopback figure is not known, no bound, since that harmonic may cancel the DAC's, and "limited by the analyzer"
    within the three-times margin of what is known, else not judged (dac.standing's rule for THD+N; the program's own
    rule). Within the three-times margin the analyzer's harmonics add
    to the DAC's as vectors and may cancel them, so the DAC's residual is below the reading and those harmonics summed
    as amplitudes, and its SINAD above the tone over that ([design 11.2]; the residual judged as a level, as
    dac.standing does with coherent_db, turned into SINAD)."""
    if r.is_dash:
        return r
    p_tone = 0.5 * tone.amp_v ** 2
    f0 = float(tone.line.freq)
    own_noise = _own_noise_v2(inp, part, ch, lo, hi)
    own_harm, unknown, held, beyond = 0.0, [], False, []
    cz = _characterisation(inp)
    tone_dbv = _db20(tone.amp_v / math.sqrt(2.0))
    # [AES17 5.2.11, Table 2]: every harmonic of the analyzer's own in the band counts, beyond the tenth too
    # ([design 2.2]), as for THD+N; those above the orders characterised are taken as negligible and said in a note
    # (aes17.own_harm_needed [design 2.2, 7.6])
    for h in range(2, int(hi // f0) + 2):
        if not lo <= h * f0 <= hi:
            continue
        lb = None
        if cz is not None:
            try:
                lb = cz.loopback(part.capture.input_range, float(part.capture.input_range) - tone_dbv, h, ch, f0)
            except ValueError:
                lb = None
        if lb is None or lb.get("heldNearerTop"):
            if not _A17.own_harm_needed(h):
                beyond.append(h)
                continue
            # one held from a quieter tone is no limit on the analyzer's own here [design 2.2, 11.2]
            unknown.append(h)
            held = held or lb is not None
        else:
            own_harm += p_tone * 10.0 ** (float(lb["dbc"]) / 10.0)
    if own_noise is not None and beyond:
        r = dataclasses.replace(r, notes=tuple(r.notes) + tuple(_A17.beyond_char_note(beyond)))
    own_db = None if own_noise is None else _db10(p_tone / (own_noise + own_harm))
    if own_db is not None and unknown:
        # the analyzer's noise is known but not every harmonic of its own in the band: those add to the DAC's as
        # vectors and may cancel them, so the residual may sit under the DAC's and no bound rests on the noise alone
        # [design X2, 11.2, 12.7]. As dac.standing has it for THD+N of the same residual: within the three-times
        # margin of what is known, "limited by the analyzer" with no bound; clear of it, not judged
        hs = ", ".join(str(h) for h in unknown)
        why = (f"the analyzer's own harmonic{'s' if len(unknown) > 1 else ''} {hs} in this band "
               f"{'are' if len(unknown) > 1 else 'is'} not characterised"
               f"{' (or known only from a quieter tone, no limit nearer the range top)' if held else ''}: "
               f"{'they add' if len(unknown) > 1 else 'it adds'} to the DAC's as vectors and may cancel them")
        margin = own_db - float(r.value)
        if margin < _T.THREE_TIMES_DB:
            lead, tail = _ST._near(margin, "the analyzer's noise and the harmonics of its own that are characterised",
                                   "above")
            return dataclasses.replace(r, standing=Standing("limited by the analyzer", margin, own_db, _W.minus(
                f"{lead}, {_W.db(own_db)}, {tail}: {why}, so no bound on the DAC's is given.")))
        return dataclasses.replace(r, standing=Standing("not judged", None, None, (
            f"{why[0].upper()}{why[1:]}, so this figure is not judged and no bound is given.")))
    j = _ST.judged(r, own_db, kind="noise", larger_is_better=True)
    if own_harm > 0 and j.standing is not None and j.standing.word == "limited by the analyzer":
        coh = _db10(own_harm / p_tone)
        floor = -_db20(10.0 ** (-float(r.value) / 20.0) + 10.0 ** (coh / 20.0))
        st = j.standing
        # a SINAD past the analyzer's own lies above it, never "Only -0.3 dB clear" of it (dac.standing._near)
        lead, tail = _ST._near(st.margin_db, "the analyzer's own", "above")
        j = dataclasses.replace(j, value=floor, bound=">", standing=dataclasses.replace(st, text=_W.minus(
            f"{lead}, {_W.db(st.own_db)}, {tail}: the analyzer's noise and harmonics are part of this figure, and its "
            f"harmonics, {_W.db(coh, 'dBc')}, add to the DAC's as vectors and may cancel them, so the DAC's SINAD is "
            f"above {_W.num(floor, 'dB', toward=_W.DOWN)}, its residual and those harmonics summed as amplitudes.")))
    return j


def _enob_from(sinad: Reading, enob: Reading, backoff: float, judged_notes: Tuple[str, ...] = ()) -> Reading:
    """ENOB with SINAD's standing, its value or bound taken through enob_bits [design 10.2 X2, 11.2], and the notes
    SINAD's judgement added (judged_notes: the analyzer's own harmonics above the characterised orders taken as
    negligible, aes17.beyond_char_note [design 2.2, 7.6]), since ENOB is judged as SINAD is."""
    if enob.is_dash or sinad.is_dash or sinad.standing is None:
        return enob
    st = sinad.standing
    return dataclasses.replace(enob, value=enob_bits(sinad.value, backoff), bound=sinad.bound,
                               notes=tuple(enob.notes) + tuple(n for n in judged_notes if n not in enob.notes),
                               standing=dataclasses.replace(st, text=f"Taken from SINAD: {st.text}"))


def _x2_one(inp: MeasInput, part: Part, ch: str, sfx: str) -> List[Reading]:
    labels = {"sinad": ("SINAD", "dB"), "snr": ("SNR", "dB"), "enob": ("ENOB", "bits"), "sfdr": ("SFDR", "dB"),
              "excessNoise": ("Excess noise over the ideal dithered floor", "dB")}
    # [design 10.2 X2]: the excess noise is against "the ideal dithered floor for the word length", whether or not
    # the part itself was dithered (an undithered part may then read under it)
    try:
        tone = _tone(part, ch)
    except _Dash as e:
        return [dash(k + sfx, lab, u, e.reason, channel=ch) for k, (lab, u) in labels.items()]
    rate = float(part.spec.rate)
    lo, hi = LOW_HZ, min(rate / 2.0, _reach(part))
    f0 = float(tone.line.freq)
    p_tone = 0.5 * tone.amp_v ** 2
    total = _bsum(part, ch, lo, hi)
    harm = 0.0
    for lf in part.split.lines.get(ch, []):
        if lf.line.role == "harmonic" and 2 <= lf.line.order <= HARMONICS_MAX and lo <= lf.line.freq <= hi:
            harm += 0.5 * lf.amp_v ** 2
    noise = max(total - p_tone - harm, 0.0)
    band = f"band {_hz(lo)} to {_hz(hi)} (half the DAC's rate, as ENOB's formula assumes)" if hi >= rate / 2.0 - 1e-6 \
        else f"band {_hz(lo)} to {_hz(hi)} (the capture's reach, under half the DAC's rate)"
    common = [band, "unweighted", "detector RMS", _level_words(inp, part), NOT_BEYOND]
    out: List[Reading] = []
    rest = total - p_tone
    sinad = _db10(p_tone / rest) if rest > 0 else None
    sinad_v = _value("sinad" + sfx, "SINAD (signal over noise and distortion)", sinad, "dB", ch,
                     reason="nothing was read beside the tone", notes=common + ["dB: the tone over everything else"])
    sinad_r = _judged_sinad(inp, part, ch, sinad_v, tone, lo, hi)
    out.append(sinad_r)
    snr = _db10(p_tone / noise) if noise > 0 else None
    r = _value("snr" + sfx, "SNR (signal over noise, harmonics 2 to 10 left out)", snr, "dB", ch,
               reason="nothing was read beside the tone and its harmonics", notes=common + ["dB: the tone over the noise"])
    own = _own_noise_v2(inp, part, ch, lo, hi)
    if not r.is_dash:
        r = _ST.judged(r, None if own is None else _db10(p_tone / own), kind="noise", larger_is_better=True)
    out.append(r)
    backoff = -20.0 * math.log10(float(tone.line.amp))
    bits = int(part.spec.bits)
    enob = enob_bits(sinad, backoff) if sinad is not None else None
    out.append(_value("enob" + sfx, "ENOB (effective number of bits)", enob, "bits", ch,
                      reason="no SINAD to take it from", notes=common + [
                          _W.minus(f"ENOB = (SINAD − 1.76 dB + back-off) / 6.02, the back-off {_W.db(backoff)} (the "
                                   f"tone's peak under full scale)"),
                          _W.minus(f"the formula assumes an undithered ideal converter: a perfect {bits}-bit path fed "
                                   f"properly dithered {bits}-bit data reads about {_W.num(bits - DITHERED_SHORT_BITS)} "
                                   f"bits (N − 0.8) [Dunn p.109]")]))
    out[-1] = _enob_from(sinad_r, out[-1], backoff, tuple(sinad_r.notes)[len(sinad_v.notes):])
    # SFDR: the largest spur in band, a fitted line or a bin of the remainder (amplitude-scaled), outside the guard
    # [design 7.3] (the program's own reading)
    spur, spur_what, from_line = 0.0, "", False
    for lf in part.split.lines.get(ch, []):
        f = float(lf.line.freq)
        if abs(f - f0) <= GUARD_HZ or not (lo <= f <= hi):
            continue
        p = 0.5 * lf.amp_v ** 2
        if p > spur and _seen(p, _bin_noise(part, ch, f)):
            spur, spur_what, from_line = p, f"a line at {_hz(f)}", True
    sp = _rem_spec(part, ch)
    sel = (sp.f >= lo) & (sp.f <= hi) & (np.abs(sp.f - f0) > GUARD_HZ)
    if np.any(sel):
        a2 = sp.pwr[sel] * sp.nbw_bins
        i = int(np.argmax(a2))
        if a2[i] > spur:
            spur, spur_what, from_line = float(a2[i]), f"a bin of the remainder at {_hz(float(sp.f[sel][i]))}", False
    sfdr = _db10(p_tone / spur) if spur > 0 else None
    snotes = common + [f"the largest spur: {spur_what}" if spur_what else "no spur",
                       f"outside ±{_W.num(GUARD_HZ, 'Hz')} of the tone", "dB: the tone over the largest spur"]
    if not from_line and spur > 0:
        snotes.append("the largest spur is a bin of noise: every spur is under it, so the figure is a bound")
    out.append(_value("sfdr" + sfx, "SFDR (spurious-free dynamic range)", sfdr, "dB", ch, reason="no spur was read",
                      notes=snotes, bound=None if from_line else ">"))
    dithered = part.spec.dither == "tpdf"
    ideal = ideal_floor_dbfs(bits, True, lo, hi, rate)
    meas = _db10(noise / _fs_power(_vfs(tone))) if noise > 0 else None
    exc = None if meas is None else meas - ideal
    out.append(_value("excessNoise" + sfx, "Excess noise over the ideal dithered floor", exc, "dB", ch,
                      reason="no noise was read", notes=common + [
                          _W.minus(f"the measured noise, {_W.db(meas, 'dBFS')}, over the ideal floor of a {bits}-bit "
                                   f"TPDF-dithered path in the same band, {_W.db(ideal, 'dBFS')}: positive when the "
                                   f"path adds noise") if meas is not None else "no noise"]
                      + ([] if dithered else ["the part was played undithered: it may read under the dithered "
                                              "floor"])))
    if _dac(inp).get(BITS_AS_DB_SETTING) and snr is not None:
        out.append(_value("snrBits" + sfx, "SNR as bits (dB over 6.02; not ENOB)", snr / ENOB_DB_PER_BIT, "bits", ch,
                          reason="no SNR", notes=common + ["shown because it was asked for: SNR over 6.02 dB a bit"]))
    return out


def x2_figures(inp: MeasInput) -> Result:
    """[design 10.2 X2] from X1's recordings: SINAD, SNR, ENOB (with the back-off, and the note that a perfect N-bit
    path fed dithered N-bit data reads about N - 0.8 bits, from the floor of [Dunn AN-5 p. 109]), SFDR and the excess
    noise over the ideal dithered floor of the word length; "bits" as dB over 6 only when the setting asks. The headline
    keys (sinad, snr, enob, sfdr, excessNoise) are the highest-level part's; every part's are keyed with its level
    (sinad:-60)."""
    res = Result(procedure="spectra.x2_figures")
    parts = _x1_parts(inp)
    if not parts:
        for k, lab, u in (("sinad", "SINAD", "dB"), ("snr", "SNR", "dB"), ("enob", "ENOB", "bits"),
                          ("sfdr", "SFDR", "dB"), ("excessNoise", "Excess noise", "dB")):
            res.readings += _absent(k, lab, u)
        res.summary = f"SINAD, SNR and ENOB: {NOT_MEASURED}."
        return res
    # the headline keys: each from the highest-level part that gave it a number (a dash only when none did)
    heads: Dict[Tuple[str, str], Tuple[float, Reading]] = {}
    for name, db, part in sorted(parts, key=lambda x: -x[1]):
        for ch in _channels(part):
            # each level's readings say their level: a row per level, and labels alike would not tell them apart
            rs = [dataclasses.replace(r, label=f"{r.label}, at {_W.db(db)} re L1")
                  for r in _x2_one(inp, part, ch, f":{_k(db)}")]
            for r in rs:
                base = r.key.split(":")[0]
                if (base, ch) not in heads or (heads[(base, ch)][1].is_dash and not r.is_dash):
                    heads[(base, ch)] = (db, r)
            res.readings += rs
    res.readings = [dataclasses.replace(r, key=base, notes=list(r.notes) + [
        _W.minus(f"the headline is the part at {_W.db(db)} re L1, the highest level that gave a number")]
        if not r.is_dash else r.notes) for (base, ch), (db, r) in heads.items()] + res.readings
    res.record = _record(inp, {n: p for n, _, p in parts})
    res.summary = _summary(res, "enob", "ENOB")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# X3: common variants of AES17's figures [design 10.2 X3]
# ---------------------------------------------------------------------------------------------------------------------

def _thdn_narrow(part: Part, ch: str, lo: float, hi: float) -> Tuple[float, float, LineFit]:
    """(residual, total) in V^2 from lo to hi with the narrow notch: the tone's fitted line and the guard round it
    [design 7.3] taken out, nothing else."""
    tone = _tone(part, ch)
    f0 = float(tone.line.freq)
    if not lo <= f0 <= hi:
        # the tone is not in the band, so nothing in it is "the rest": a THD+N there would be a guess
        raise _Dash(f"the tone at {_W.num(f0 / 1000.0, 'kHz', n=4)} lies {'above' if f0 > hi else 'below'} the band "
                    f"the THD+N is taken in, "
                    f"{_hz(lo)} to {_khz(hi)}")
    total = _bsum(part, ch, lo, hi)
    if not total > 0:
        raise _Dash("nothing was read in the band")
    coh_g, rem_g = _bparts(part, ch, max(lo, f0 - GUARD_HZ), min(hi, f0 + GUARD_HZ))
    fund = 0.5 * tone.amp_v ** 2
    close = max(coh_g - fund, 0.0) + rem_g
    return max(total - fund - close, 0.0), total, tone


def _l2_v(inp: MeasInput, part: Part, ch: str, tone: LineFit) -> Tuple[float, str]:
    """L2 in volts RMS for a dynamic range [design 9.1; AES17 6.2.6]: the channel's own (record l2VByChannel), the
    run's (inp.l2_v), each put on the basis of the tone's range as aes17.dynamic_range puts it [design 7.2 item 7],
    else the tone scaled up by its level re L1 (said so)."""
    by = (inp.record or {}).get("l2VByChannel") or {}
    try:
        own = float(by.get(ch)) if isinstance(by, dict) and by.get(ch) is not None else None
    except (TypeError, ValueError):
        own = None
    if own is not None and own > 0:
        return _A17.l2_on_range(inp, _characterisation(inp), part, ch, own, f"L2 of the {ch} channel itself")
    if inp.l2_v is not None and inp.l2_v > 0:
        return _A17.l2_on_range(inp, _characterisation(inp), part, "", float(inp.l2_v),
                                "L2 of the run (the lower of the two channels)")
    lvl = _level_dbfs(part)
    down = -(lvl - float(inp.l1_dbfs or 0.0)) if lvl is not None else _T.DR_DOWN_DB
    return (tone.amp_v / math.sqrt(2.0) * 10.0 ** (down / 20.0),
            _W.minus(f"L2 not measured in this run: taken as the tone's level scaled up {_W.db(down)}"))


def x3_variants(inp: MeasInput) -> Result:
    """[design 10.2 X3], beside the standard's figures and never under its name, each named with its band, weighting and
    detector, without which a noise figure is useless [Dunn AN-5 p. 108]: THD+N of t1 with the narrow notch (the tone's
    line and guard out) to the band-edge, in 22.4 kHz and to the capture's real reach (printed, 86.4 kHz at 192 kHz,
    never "90 kHz"); THD+N at full level (t0, the second-order notch, [AES17 6.3.1]); the dynamic range of t60
    A-weighted, unweighted and with the 468 weighting and the quasi-peak detector [BS.468-4 sections 1 and 2], the
    variants [Dunn AN-5 p. 108] lists beside AES17's (A-weighting has no source in the program's list)
    (qa403.measure.quasi_peak; the thd run plays t60 for 2 s at least, as the meter needs); crosstalk at full level (the
    xtalk run's xt:<hz>:<ch>:0 parts, or any xt part played within 1 dB of L1; [AES17 6.5.2]'s ratio at full level
    instead of -20 dB re L1). The 22.4 kHz band is Audio Science Review's, which has no key."""
    res = Result(procedure="spectra.x3_variants")
    dac_s = _dac(inp)
    edge = _edge(inp)
    q = float(dac_s.get("notchQ", _T.AES17_NOTCH_Q) or _T.AES17_NOTCH_Q)
    used: Dict[str, Part] = {}
    # THD+N variants of t1
    variants = (("thdnNarrow", "THD+N, narrow notch", lambda p: edge),
                ("thdn22k4", "THD+N in 22.4 kHz, narrow notch", lambda p: ASR_BAND_HZ),
                ("thdnReach", "THD+N to the capture's reach, narrow notch", lambda p: _reach(p)))
    if inp.has("t1"):
        part = inp.part("t1")
        used["t1"] = part
        for ch in _channels(part):
            for key, label, top in variants:
                try:
                    why = _why(part)
                    if why:
                        raise _Dash(why)
                    hi = top(part)
                    reach = _reach(part)
                    if hi > reach + 1e-6:
                        raise _Dash(f"the capture reaches only {_khz(reach)}, under {_khz(hi)}")
                    resid, total, _ = _thdn_narrow(part, ch, LOW_HZ, hi)
                except _Dash as e:
                    res.readings.append(dash(key, label, "dB", e.reason, channel=ch))
                    continue
                notes = [f"band {_hz(LOW_HZ)} to {_khz(hi)}" + (" (0.45 of the capture rate: the capture's real "
                                                              "reach)" if key == "thdnReach" else ""),
                         "unweighted", "detector RMS",
                         f"narrow notch: the tone's fitted line and ±{_W.num(GUARD_HZ, 'Hz')} round it taken out",
                         "dB re the total signal through the same band", _level_words(inp, part), NOT_BEYOND]
                lab = f"{label}, {_hz(LOW_HZ)} to {_khz(hi)}"
                notes += _image_notes(part, ch, _tone(part, ch), LOW_HZ, hi, resid)
                res.readings.append(_value(key, lab, _db10(resid / total), "dB", ch, reason="the residual is empty",
                                           notes=notes))
    else:
        for key, label, _ in variants:
            res.readings += _absent(key, label, "dB")
    # THD+N at full level
    key, label = "thdnFull", "THD+N at full level (0 dB re L1)"
    if inp.has("t0"):
        part = inp.part("t0")
        used["t0"] = part
        for ch in _channels(part):
            try:
                tone = _tone(part, ch)
                hi = min(edge, _reach(part))
                notch = _F.Notch(float(tone.line.freq), q)
                total = _bsum(part, ch, LOW_HZ, hi, lowpass=True)
                resid = _bsum(part, ch, LOW_HZ, hi, notch=notch, lowpass=True)
                if not total > 0:
                    raise _Dash("nothing was read in the band")
            except _Dash as e:
                res.readings.append(dash(key, label, "dB", e.reason, channel=ch))
                continue
            res.readings.append(_value(key, label, _db10(resid / total), "dB", ch, reason="the residual is empty",
                                       notes=[f"band {_hz(LOW_HZ)} to {_hz(hi)}", "unweighted", "detector RMS",
                                              notch.describe(), "dB re the total signal through the same band",
                                              _level_words(inp, part), NOT_BEYOND]))
    else:
        res.readings += _absent(key, label, "dB")
    # dynamic range variants of t60
    dr = (("drA", "Dynamic range, A-weighted, RMS", "A", "RMS"),
          ("drUnweighted", "Dynamic range, unweighted, RMS", "none", "RMS"),
          ("dr468Qp", "Dynamic range, 468-weighted, quasi-peak", QP_WEIGHTING, "quasi-peak"))
    if inp.has("t60"):
        part = inp.part("t60")
        used["t60"] = part
        for ch in _channels(part):
            try:
                tone = _tone(part, ch)
            except _Dash as e:
                res.readings += [dash(k, lab, "dB", e.reason, channel=ch) for k, lab, _, _ in dr]
                continue
            l2, l2_words = _l2_v(inp, part, ch, tone)
            hi = min(edge, _reach(part))
            for k, lab, weight, det in dr:
                notes = [f"band {_hz(LOW_HZ)} to {_hz(hi)}",
                         {"A": "A-weighting", "none": "unweighted", "468": "ITU-R BS.468-4 weighting (against 1 kHz)"}[weight],
                         f"detector {det}", "the tone's fitted line taken out, no notch",
                         _W.minus(f"dB: L2 ({_W.num(l2, 'V')}) over the noise; positive, one name and sign"), l2_words,
                         _level_words(inp, part), NOT_BEYOND]
                try:
                    if det == "RMS":
                        p = _bsum(part, ch, LOW_HZ, hi, weight=weight, lowpass=True) - 0.5 * tone.amp_v ** 2 * float(
                            _F.weighting(weight, np.array([float(tone.line.freq)]))[0])
                        if not p > 0:
                            raise _Dash("nothing was read under the tone")
                        n_dbv = _db10(p)
                    else:
                        n_dbv = _qp_noise_dbv(part, ch, tone, hi, weight)
                except _Dash as e:
                    res.readings.append(dash(k, lab, "dB", e.reason, channel=ch))
                    continue
                r = _value(k, lab, _db20(l2) - n_dbv, "dB", ch, reason="no noise was read", notes=notes)
                if det == "RMS" and not r.is_dash:
                    own = _own_noise_v2(inp, part, ch, LOW_HZ, hi, weight)
                    own_dr = None if own is None else _ST.dr_limits(l2, _db10(own))[0]
                    r = _ST.judged(r, own_dr, kind="noise", larger_is_better=True)
                elif not r.is_dash:
                    # the analyzer's own quasi-peak noise is not characterised: "not judged", in words like its neighbours'
                    r = _ST.judged(r, None, kind="noise", larger_is_better=True)
                res.readings.append(r)
    else:
        for k, lab, _, _ in dr:
            res.readings += _absent(k, lab, "dB")
    # crosstalk at full level
    res.readings += _x3_crosstalk(inp, used)
    res.record = _record(inp, used, band={"loHz": LOW_HZ, "hiHz": edge}, notchQ=q)
    res.summary = _summary(res, "thdnNarrow", "THD+N with the narrow notch")
    return res


def _qp_noise_dbv(part: Part, ch: str, tone: LineFit, hi: float, weight: str) -> float:
    """The noise under the tone as the quasi-peak meter reads it (qa403.measure: band, weighting [BS.468-4 section 1],
    detector [BS.468-4 section 2]), dBV: the grid's record less the tone's fitted line."""
    from qa403 import measure as _QM
    fs = _fs(part)
    x = np.asarray(part.grid.left if ch == "L" else part.grid.right, dtype=float)
    x = x - _C.synthesise([tone], fs, len(x))
    need = 2.0 * _QM.QP_SETTLE_S
    if len(x) < need * fs:
        raise _Dash(_W.minus(f"the quasi-peak reading needs {_W.num(need, 's')} of record; this one holds "
                             f"{_W.num(len(x) / fs, 's')}"))
    y = _QM.band_signal(x, fs, LOW_HZ, hi, weight)   # the 468 curve is qa403's own "468"
    v = _QM.detector_level(y, fs, "Quasi-peak", "Mean")
    if v is None or not math.isfinite(v):
        raise _Dash("the quasi-peak meter gave no reading")
    return float(v)


def _x3_crosstalk(inp: MeasInput, used: Dict[str, Part]) -> List[Reading]:
    key, label = "crosstalkFull", "Crosstalk at full level"
    # xt:<hz>:<ch> ([AES17 6.5.2]'s, at -20 dB re L1) and xt:<hz>:<ch>:<db re L1> ([design 7.6]; the xtalk plan
    # plays :0 for X3)
    found: Dict[Tuple[float, str], List[Tuple[str, Part, Optional[float]]]] = {}
    for n, p in inp.parts_like("xt:").items():
        bits = n.split(":")
        f = _num_of(n, "xt:")
        if len(bits) in (3, 4) and f is not None and bits[2] in CHANNELS:
            found.setdefault((f, bits[2]), []).append((n, p, _level_dbfs(p)))
    if not found:
        return _absent(key, label, "dB")
    out: List[Reading] = []
    l1 = float(inp.l1_dbfs or 0.0)
    for (f, drv), cands in sorted(found.items()):
        other = "R" if drv == "L" else "L"
        # one label for both channels (the views give a row one label); the notes name the driven channel
        k, lab = f"crosstalkFull:{_k(f)}", f"Crosstalk at full level, {_hz(f)}, from the other channel"
        full = [c for c in cands if c[2] is None or c[2] - l1 >= -FULL_LEVEL_WITHIN_DB]
        if not full:
            top = max(c[2] for c in cands)
            out.append(dash(k, lab, "dB", _W.minus(f"played at {_W.db(top - l1)} re L1, not at full level"),
                            channel=other))
            continue
        name, part, _ = max(full, key=lambda c: -1e9 if c[2] is None else c[2])
        used[name] = part
        try:
            tone = _tone(part, drv)
            lf = _line_fit(part, other, float(tone.line.freq))
            if lf is None:
                raise _Dash("the undriven channel's line is not among the split's lines")
        except _Dash as e:
            out.append(dash(k, lab, "dB", e.reason, channel=other))
            continue
        p = 0.5 * lf.amp_v ** 2
        floor = _bin_noise(part, other, float(tone.line.freq))
        notes = [f"the {other} channel's line at the tone over the {drv} channel's tone", "single bin of the record",
                 _level_words(inp, part), NOT_BEYOND]
        if _seen(p, floor):
            out.append(_value(k, lab, _db20(lf.amp_v / tone.amp_v), "dB", other, reason="no line", notes=notes))
        else:
            v = _db10(floor * 10.0 ** (LINE_SEEN_OVER_NOISE_DB / 10.0) / (0.5 * tone.amp_v ** 2))
            out.append(_value(k, lab, v, "dB", other, reason="no line", bound="<", notes=notes + [
                f"not {_W.db(LINE_SEEN_OVER_NOISE_DB)} over the noise in its bin: a bound there"]))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# X4: THD+N against level, in parts [design 10.2 X4; TI SLAA114 pp. 11-12; AP 2700 p. 136]
# ---------------------------------------------------------------------------------------------------------------------

def x4_parts(inp: MeasInput) -> Result:
    """[design 10.2 X4] on the lvl:<db> parts (as [AES17 6.3.3]): at each level THD+N (second-order notch of Q
    dac.notchQ [AES17 5.2.8], 20 Hz to the band-edge) and its parts, the harmonics 2 to 10 and the noise, each re the
    total; the residual as an absolute level (dBV), which shows the noise part constant [AP 2700 p. 136]; and the
    noise-limited part fitted (the levels whose noise stands NOISE_LIMITED_OVER_DB over their harmonics, a flat
    residual) and carried to full scale, a check on the dynamic range: [TI SLAA114 pp. 11-12] carries the constant
    noise to the clip level, where it reads the dynamic range. The fit's rule is the program's own."""
    res = Result(procedure="spectra.x4_parts")
    parts = sorted(((_num_of(n, "lvl:"), n, p) for n, p in inp.parts_like("lvl:").items()
                    if _num_of(n, "lvl:") is not None), key=lambda x: -x[0])
    if not parts:
        res.readings = _absent("noiseLimitedFs", "THD+N's noise-limited part carried to full scale", "dB")
        res.summary = f"THD+N against level in parts: {NOT_MEASURED}."
        return res
    edge = _edge(inp)
    q = float(_dac(inp).get("notchQ", _T.AES17_NOTCH_Q) or _T.AES17_NOTCH_Q)
    for ch in CHANNELS:
        xs, ys_t, ys_h, ys_n, ys_r = [], [], [], [], []
        fit_pts: List[Tuple[float, float, float]] = []      # (level dBFS, noise V^2, tone V^2 at full scale)
        for db, name, part in parts:
            if ch not in _channels(part):
                continue
            sfx = f":{_k(db)}"
            keys = (("thdnInParts", "THD+N", "dB"), ("thdPart", "THD+N's harmonic part", "dB"),
                    ("noisePart", "THD+N's noise part", "dB"), ("residualDbv", "THD+N's residual level", "dBV"))
            try:
                tone = _tone(part, ch)
                hi = min(edge, _reach(part))
                notch = _F.Notch(float(tone.line.freq), q)
                total = _bsum(part, ch, LOW_HZ, hi, lowpass=True)
                resid = _bsum(part, ch, LOW_HZ, hi, notch=notch, lowpass=True)
                if not total > 0:
                    raise _Dash("nothing was read in the band")
            except _Dash as e:
                res.readings += [dash(k + sfx, f"{lab} at {_W.db(db)} re L1", u, e.reason, channel=ch)
                                 for k, lab, u in keys]
                continue
            harm, harm_floor = 0.0, 0.0
            for lf in part.split.lines.get(ch, []):
                if lf.line.role == "harmonic" and 2 <= lf.line.order <= HARMONICS_MAX and LOW_HZ <= lf.line.freq <= hi:
                    g = float(_F.notch_response(notch, np.array([float(lf.line.freq)]))[0])
                    harm += 0.5 * lf.amp_v ** 2 * g
                    # [design 11.2]: the sum is read against the noise in each harmonic's bin, through the same notch
                    harm_floor += _line_floor_v2(part, ch, float(lf.line.freq)) * g
            noise = max(resid - harm, 0.0)
            notes = [f"band {_hz(LOW_HZ)} to {_hz(hi)}", "unweighted", "detector RMS", notch.describe(),
                     _level_words(inp, part), NOT_BEYOND]
            # the harmonic part is a figure only where the harmonics stand clear of the noise in their bins (X16's rule)
            h_db, h_bound = _seen_or_bound(harm, harm_floor, total)
            vals = (_db10(resid / total), h_db, _db10(noise / total), _db10(resid))
            for (k, lab, u), v in zip(keys, vals):
                b = h_bound if k == "thdPart" else None
                extra = [_W.minus(f"the harmonics do not stand {_W.db(LINE_SEEN_OVER_NOISE_DB)} over the noise in "
                                  "their bins: a bound")] if b else []
                res.readings.append(_value(k + sfx, f"{lab} at {_W.db(db)} re L1", v, u, ch, bound=b,
                                           reason="nothing in this part of the residual", notes=notes + [
                                               "dB re 1 V" if u == "dBV" else "dB re the total through the same band"]
                                           + extra))
            xs.append(db)
            ys_t.append(vals[0])
            ys_h.append(vals[1] if h_bound is None else None)    # a bound is not drawn as a level
            ys_n.append(vals[2])
            ys_r.append(vals[3])
            lvl = _level_dbfs(part)
            if lvl is not None and noise > 0 and (harm <= 0 or noise >= harm * 10.0 ** (NOISE_LIMITED_OVER_DB / 10.0)):
                fit_pts.append((lvl, noise, _fs_power(_vfs(tone))))   # the tone carried to full scale
        if xs:
            for key, lab, ys, unit in (("thdnInParts", "THD+N", ys_t, "dB"), ("thdPart", "harmonic part", ys_h, "dB"),
                                       ("noisePart", "noise part", ys_n, "dB"),
                                       ("residualDbv", "residual level", ys_r, "dBV")):
                res.series.append(_A17.linked(Series(key=f"x4:{key}:{ch}", label=f"THD+N against level, {lab}",
                                                     view="thdn-level", x=xs, y=ys, x_unit="dB re L1", y_unit=unit,
                                                     channel=ch), [f"{key}:{_k(db)}" for db in xs]))
        key, label = "noiseLimitedFs", "THD+N's noise-limited part carried to full scale"
        if not fit_pts:
            res.readings.append(dash(key, label, "dB", "no level was noise-limited", channel=ch))
            continue
        nv = np.array([p[1] for p in fit_pts])
        noise_mean = float(np.mean(nv))
        spread = max(_db10(float(nv.max())) - _db10(float(nv.min())), 0.0)
        full = float(np.mean([p[2] for p in fit_pts]))
        res.readings.append(_value(key, label, _db10(noise_mean / full), "dB", ch, reason="no noise", notes=[
            f"fitted on {len(fit_pts)} level(s) whose noise stands {_W.db(NOISE_LIMITED_OVER_DB)} or more over their "
            f"harmonics: the residual's noise is flat at {_W.db(_db10(noise_mean), 'dBV')} (spread {_W.db(spread)})",
            "carried to full scale: dB re a full-scale sine, unweighted, detector RMS, through the notch",
            "a check on the dynamic range [TI; AP p.136]", NOT_BEYOND]))
    res.record = _record(inp, {n: p for _, n, p in parts}, notchQ=q)
    res.summary = _summary(res, "noiseLimitedFs", "THD+N's noise-limited part at full scale")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# X5: linearity [design 10.2 X5; AES17 6.3.7]
# ---------------------------------------------------------------------------------------------------------------------

def x5_linearity(inp: MeasInput) -> Result:
    """[design 10.2 X5] on the lin:<db> parts ([AES17 6.3.7]'s; lvl:<db> when there are none), as levels in dBFS as
    played: each tone's fitted line against the -20 dBFS part's (the departure from a slope of one through it;
    Audio Science Review's form, no key), or, as the lin parts are re L1, the level read nearest -20 dBFS within
    LIN_REF_TOL_DB (the notes say which); their standard deviation from -5 to -105 dBFS (FADGI's form, no key); the
    largest departure from a straight line fitted to every level read [AP 2700 p. 474]; read on to -120 dBFS while the
    tone stands over the noise in its bin."""
    res = Result(procedure="spectra.x5_linearity")
    fam = inp.parts_like("lin:") or inp.parts_like("lvl:")
    prefix = "lin:" if inp.parts_like("lin:") else "lvl:"
    parts = []
    for n, p in fam.items():
        lvl = _level_dbfs(p)
        if lvl is None:
            v = _num_of(n, prefix)
            lvl = None if v is None else v + float(inp.l1_dbfs or 0.0)
        if lvl is not None and lvl >= LIN_LOWEST_DBFS - 1e-9:
            parts.append((lvl, n, p))
    parts.sort(key=lambda x: -x[0])
    heads = (("linearity", "Linearity against −20 dBFS, largest departure"),
             ("linearityStd", "Linearity as a standard deviation, −5 to −105 dBFS"),
             ("linearityFitted", "Linearity against a fitted line, largest departure"))
    if not parts:
        for k, lab in heads:
            res.readings += _absent(k, lab, "dB")
        res.summary = f"Linearity: {NOT_MEASURED}."
        return res
    for ch in CHANNELS:
        pts: List[Tuple[float, float, float]] = []     # (dBFS as played, measured dBV, sent dB FS peak)
        for lvl, name, part in parts:
            k, lab = f"linearity:{_k(lvl)}", f"Linearity at {_W.db(lvl, 'dBFS')}"
            try:
                tone = _tone(part, ch)
                p = 0.5 * tone.amp_v ** 2
                if not _seen(p, _bin_noise(part, ch, float(tone.line.freq))):
                    raise _Dash(f"the tone does not stand {_W.db(LINE_SEEN_OVER_NOISE_DB)} over the noise in its bin")
            except _Dash as e:
                res.readings.append(dash(k, lab, "dB", e.reason, channel=ch))
                continue
            pts.append((lvl, _db20(tone.amp_v), _db20(tone.line.amp)))
        if not pts:
            for k, lab in heads:
                res.readings.append(dash(k, lab, "dB", "no level could be read", channel=ch))
            continue
        common = ["each tone's fitted line in its own bin (8.3), averaged over the record's periods",
                  "dB: the departure of the output's level from the level sent", NOT_BEYOND]
        # the reference: the level read nearest -20 dBFS, within half a step of it ([AES17 6.3.7]'s 5 dB step)
        near = min(pts, key=lambda p: (abs(p[0] - LIN_REF_DBFS), -p[0]))
        ref_pt = near if abs(near[0] - LIN_REF_DBFS) <= LIN_REF_TOL_DB + 1e-9 else None
        no_ref = _W.minus(f"no level read within {_W.db(LIN_REF_TOL_DB)} of −20 dBFS to read against")
        through = _W.minus(f"against the {_W.db(ref_pt[0], 'dBFS')} tone: a line of slope one through it "
                           "(Audio Science Review's form)"
                           + ("" if ref_pt is None or abs(ref_pt[0] - LIN_REF_DBFS) < 0.05 else
                              ", the level read nearest −20 dBFS")) if ref_pt is not None else ""
        devs: List[Tuple[float, float]] = []
        if ref_pt is None:
            res.readings += [dash(f"linearity:{_k(lv)}", f"Linearity at {_W.db(lv, 'dBFS')}", "dB", no_ref,
                                  channel=ch) for lv, _, _ in pts]
        else:
            for lv, m, s in pts:
                d = (m - ref_pt[1]) - (s - ref_pt[2])
                devs.append((lv, d))
                res.readings.append(_value(f"linearity:{_k(lv)}", f"Linearity at {_W.db(lv, 'dBFS')}", d, "dB", ch,
                                           reason="no level", notes=common + [through]))
            res.series.append(_A17.linked(Series(key=f"x5:ref:{ch}", label="Linearity against −20 dBFS",
                                                 view="linearity", x=[d[0] for d in devs], y=[d[1] for d in devs],
                                                 x_unit="dBFS", y_unit="dB", channel=ch, kind="points"),
                                          [f"linearity:{_k(d[0])}" for d in devs]))
        if devs:
            worst = max(devs, key=lambda d: abs(d[1]))
            res.readings.append(_value("linearity", heads[0][1], worst[1], "dB", ch, reason="no level", notes=common + [
                through, _W.minus(f"largest at {_W.db(worst[0], 'dBFS')}"),
                _W.minus(f"read from {_W.db(devs[0][0], 'dBFS')} to {_W.db(devs[-1][0], 'dBFS')}")]))
            span = [d[1] for d in devs if LIN_STD_SPAN_DBFS[0] - 1e-9 <= d[0] <= LIN_STD_SPAN_DBFS[1] + 1e-9]
            if len(span) >= 2:
                missing = []
                lows = [d[0] for d in devs]
                if min(lows) > LIN_STD_SPAN_DBFS[0] + 1.0:
                    missing.append(_W.minus(f"the levels read stop at {_W.db(min(lows), 'dBFS')}, short of −105 dBFS"))
                res.readings.append(_value("linearityStd", heads[1][1], float(np.std(span, ddof=1)), "dB", ch,
                                           reason="too few levels", notes=common + [
                                               f"standard deviation of {len(span)} departures (the "
                                               "Federal Agencies Digital Guidelines Initiative's form)", through]
                                           + missing))
            else:
                res.readings.append(dash("linearityStd", heads[1][1], "dB",
                                         "fewer than two levels read from −5 to −105 dBFS", channel=ch))
        else:
            res.readings.append(dash("linearity", heads[0][1], "dB", no_ref, channel=ch))
            res.readings.append(dash("linearityStd", heads[1][1], "dB", no_ref, channel=ch))
        if len(pts) >= 3:
            x = np.array([p[2] for p in pts])
            y = np.array([p[1] for p in pts])
            slope, icpt = np.polyfit(x, y, 1)
            dev = y - (slope * x + icpt)
            i = int(np.argmax(np.abs(dev)))
            res.readings.append(_value("linearityFitted", heads[2][1], float(dev[i]), "dB", ch, reason="no fit",
                                       notes=common + [_W.minus(f"against a straight line fitted to {len(pts)} levels "
                                                                f"(slope {_W.num(slope, n=5)}) [AP 2700 p. 474]; "
                                                                f"largest at {_W.db(pts[i][0], 'dBFS')}")]))
            # no point is a reading of its own (the largest is linearityFitted's figure), so none is taken for one
            res.series.append(_A17.linked(Series(key=f"x5:fit:{ch}", label="Linearity against a fitted line",
                                                 view="linearity", x=[p[0] for p in pts], y=[float(v) for v in dev],
                                                 x_unit="dBFS", y_unit="dB", channel=ch, kind="points"),
                                          [None] * len(pts)))
        else:
            res.readings.append(dash("linearityFitted", heads[2][1], "dB", "fewer than three levels read",
                                     channel=ch))
    res.record = _record(inp, {n: p for _, n, p in parts})
    res.summary = _summary(res, "linearity", "Linearity against −20 dBFS, largest departure")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# X9: one high tone seen wide [design 10.2 X9]
# ---------------------------------------------------------------------------------------------------------------------

def _as_asked(part: Part, freq: float, level: float, rate: int) -> List[str]:
    out = []
    f = getattr(part.spec, "freq", None)
    if f and abs(float(f) / freq - 1.0) > AS_ASKED_FREQ_SHARE:
        out.append(f"played at {_hz(float(f))}, not {_hz(freq)}")
    lvl = _level_dbfs(part)
    if lvl is not None and abs(lvl - level) > AS_ASKED_LEVEL_DB:
        out.append(_W.minus(f"played at {_W.db(lvl, 'dBFS')}, not {_W.db(level, 'dBFS')}"))
    if int(part.spec.rate) != rate:
        out.append(f"at a rate of {_khz(part.spec.rate)}, not {_khz(rate)} (the Super Best Audio Friends "
                   "posting standards' rate)")
    return out


def x9_wide(inp: MeasInput) -> Result:
    """[design 10.2 X9] (from the SBAF posting standards, which have no key): 19.1 kHz at -1 dBFS (at 44.1 kHz; part
    "wide") seen to the capture's reach, 0.45 of its rate (86.4 kHz at 192 kHz, printed so, never "90 kHz",
    [design 2.3]): the reach; the largest image and harmonic within it; everything
    but the tone from 20 Hz to the reach; and the spectrum as a Series."""
    res = Result(procedure="spectra.x9_wide")
    keys = (("wideReach", "Seen to (the capture's reach)", "kHz"), ("wideImage", "Largest image within reach", "dBc"),
            ("wideHarmonic", "Largest harmonic within reach", "dBc"),
            ("wideResidual", "Everything but the tone, to the reach", "dB"))
    if not inp.has("wide"):
        for k, lab, u in keys:
            res.readings += _absent(k, lab, u)
        res.summary = f"One high tone seen wide: {NOT_MEASURED}."
        return res
    part = inp.part("wide")
    asked = _as_asked(part, X9_HZ, X9_DBFS, X9_RATE)
    for ch in _channels(part):
        try:
            tone = _tone(part, ch)
        except _Dash as e:
            res.readings += [dash(k, lab, u, e.reason, channel=ch) for k, lab, u in keys]
            continue
        reach = _reach(part)
        f0 = float(tone.line.freq)
        p0 = 0.5 * tone.amp_v ** 2
        common = [_W.minus(f"the {_hz(f0)} tone at {_W.db(_level_dbfs(part) or 0.0, 'dBFS')}, rate "
                           f"{_khz(part.spec.rate)}")] + asked + [NOT_BEYOND]
        res.readings.append(Reading(key="wideReach", label="Seen to (the capture's reach)", value=reach / 1000.0,
                                    unit="kHz", channel=ch, notes=tuple([
                                        f"0.45 of the capture rate of {_khz(part.capture.fs)}: the real reach, printed "
                                        "as it is"] + common)))
        for key, label, role in (("wideImage", "Largest image within reach", "image"),
                                 ("wideHarmonic", "Largest harmonic within reach", "harmonic")):
            best = None
            for lf in part.split.lines.get(ch, []):
                f = float(lf.line.freq)
                if lf.line.role != role or not (LOW_HZ <= f <= reach):
                    continue
                if best is None or lf.amp_v > best.amp_v:
                    best = lf
            if best is None:
                res.readings.append(dash(key, label, "dBc", f"no {role} lies within the reach", channel=ch))
                continue
            f = float(best.line.freq)
            p = 0.5 * best.amp_v ** 2
            floor = _bin_noise(part, ch, f)
            notes = [f"at {_hz(f)}" + (f" (order {best.line.order})" if best.line.order else ""),
                     "dBc re the tone's fitted line", "single bin of the record"] + common
            if _seen(p, floor):
                res.readings.append(_value(key, label, _db20(best.amp_v / tone.amp_v), "dBc", ch, reason="none",
                                           notes=notes))
            else:
                res.readings.append(_value(key, label, _db10(floor * 10.0 ** (LINE_SEEN_OVER_NOISE_DB / 10.0) / p0),
                                           "dBc", ch, reason="none", bound="<", notes=notes + [
                                               "under the noise in its bin: a bound there"]))
        try:
            resid, total, _ = _thdn_narrow(part, ch, LOW_HZ, reach)
            v = _db10(resid / total)
        except _Dash as e:
            res.readings.append(dash("wideResidual", "Everything but the tone, to the reach", "dB", e.reason,
                                     channel=ch))
        else:
            res.readings.append(_value("wideResidual", "Everything but the tone, to the reach", v, "dB", ch,
                                       reason="the residual is empty", notes=[
                                           f"band {_hz(LOW_HZ)} to {_khz(reach)}", "unweighted", "detector RMS",
                                           f"the tone's line and ±{_W.num(GUARD_HZ, 'Hz')} taken out",
                                           "dB re the total through the same band"] + common
                                       + _image_notes(part, ch, tone, LOW_HZ, reach, resid)))
        sp = _rem_spec(part, ch)
        res.series += _spectrum_series(part, ch, "wide", sp, _fs_power(_vfs(tone)), "dBFS", view="spectrum",
                                       lo=0.0, hi=reach, log=False,
                                       what=f"{_hz(f0)} seen to {_khz(reach)}, {ch}")
    res.record = _record(inp, {"wide": part}, reachHz=_reach(part) if part.grid else None)
    res.summary = _summary(res, "wideImage", "One high tone seen wide: the largest image")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# X10: the reconstruction filter [design 10.2 X10; Dunn AN-5 pp. 86-94]
# ---------------------------------------------------------------------------------------------------------------------

def ripple_echo_db(ripple_pp_db: float) -> Tuple[float, float]:
    """[design 10.2 X10; design Appendix B]: the echoes a pass-band ripple of this peak-to-peak size implies: (each of
    the pair a linear-phase filter makes, one before and one after, 20 log10(10^(ripple/80) - 1) [Dunn AN-5 p. 94],
    the energy divided between the pre- and post-echo [Dunn AN-5 p. 48]; one alone, as a minimum-phase filter makes,
    6 dB larger, the design's own step [design 10.2 X10]). 0.05 dB gives -56.8 and -50.8 dB (Dunn rounds the pair
    to -57 dB)."""
    r = float(ripple_pp_db)
    if not r > 0:
        raise ValueError("a ripple of more than 0 dB peak to peak has echoes")
    pair = 20.0 * math.log10(10.0 ** (r / 80.0) - 1.0)
    return pair, pair + 20.0 * math.log10(2.0)


def _sent_period(part: Part, ch: str) -> np.ndarray:
    """One period of the signal as sent on a channel, in LSBs: the ideal for a dithered signal (its dither averages
    away over the periods), else the codes."""
    sig = part.sent
    c = CHANNELS.index(ch)
    if getattr(part.spec, "dither", "off") == "tpdf" and not getattr(sig, "looped", True):
        return np.asarray(sig.ideal[:, c], dtype=float)
    return np.asarray(sig.codes[:, c], dtype=float)


def noise_response(part: Part, ch: str) -> Dict[str, np.ndarray]:
    """[design 10.2 X10] from periodic noise averaged in step (the stop band by a wide-band signal and an FFT as in
    [Dunn AN-5 pp. 89-90]; periodic and averaged in step is the design's): the response |H| at every bin of the period
    up to the capture's reach, the output's averaged period over the signal as sent (above half the DAC's rate, an image
    over the sent bin it comes from), and the floor (the remainder's noise in the averaged period over the same sent
    bin). Arrays "f" (Hz), "h" and "floor" (volts per LSB). A dash when the part was not averaged in step."""
    why = _why(part)
    if why:
        raise _Dash(why)
    if part.split.method != "period-average" or part.grid.period <= 0 or not hasattr(part.sent, "codes"):
        raise _Dash("the noise was not averaged in step (no period average)")
    g = int(part.grid.period)
    sent = _sent_period(part, ch)
    p = len(sent)
    fs = _fs(part)
    avg = np.asarray(_split(part).coherent[ch][:g], dtype=float)
    out = np.fft.rfft(avg) / g
    inn = np.fft.fft(sent) / p
    k = np.arange(len(out))
    fk = k * fs / float(g)
    kp = k % p
    mag_in = np.abs(inn[kp])
    # every bin but DC and the sent period's own half-rate bin, each a multiple of the rate away (its images included)
    inband = (kp > 0) & (2 * kp != p)
    med = float(np.median(mag_in[inband & (k < p / 2.0)])) if np.any(inband & (k < p / 2.0)) else 0.0
    ok = inband & (mag_in > IN_MIN_SHARE * med) & (fk <= _reach(part)) & (fk > 0)
    # the bins the split gave back to the remainder (the same mains and kept lines as the split): hum may be there
    mains = kept_bins(part, ch)
    ok[mains[mains < len(ok)]] = False
    periods = max(2, len(part.split.remainder[ch]) // g)
    rem = np.asarray(_split(part).remainder[ch], dtype=float)
    sp = _S.power_average(rem, fs, g, window=SPECTRUM_WINDOW, overlap=_overlap(),
                          detrend="record")
    floor_rms = np.sqrt(sp.pwr[: len(out)] * _C.remainder_noise_factor(periods) / periods)
    with np.errstate(divide="ignore", invalid="ignore"):
        h = np.abs(out) / mag_in
        floor = floor_rms / (math.sqrt(2.0) * mag_in)
    ok &= np.isfinite(h) & (h > 0)
    return {"f": fk[ok], "h": h[ok], "floor": floor[ok]}


def _interp_db(f: np.ndarray, db: np.ndarray, at: float) -> Optional[float]:
    if f.size == 0 or at < f[0] or at > f[-1]:
        return None
    return float(np.interp(at, f, db))


def _pass_edge(f: np.ndarray, dev: np.ndarray, limit: float, start: float) -> Optional[float]:
    """The highest frequency, going up from `start`, before the response first departs by more than `limit`: the
    pass-band edge for a stated deviation [Dunn AN-5 p. 88]."""
    sel = f >= start
    fu, du = f[sel], dev[sel]
    bad = np.nonzero(np.abs(du) > limit)[0]
    if fu.size == 0:
        return None
    if bad.size == 0:
        return float(fu[-1])
    i = int(bad[0])
    if i == 0:
        return float(fu[0])
    # where it crosses the limit, between the last point within and the first beyond
    a, b = abs(du[i - 1]), abs(du[i])
    t = (limit - a) / (b - a) if b != a else 0.0
    return float(fu[i - 1] + t * (fu[i] - fu[i - 1]))


def ripple(f: np.ndarray, db: np.ndarray, lo: float, hi: float) -> Optional[Dict[str, float]]:
    """[design 10.2 X10]: the ripple of a response (dB at f) from lo to hi apart from its slow slopes (a polynomial of
    degree RIPPLE_DETREND_DEGREE taken off): its peak to peak (dB), its period (Hz, the strongest periodicity of what
    remains, at least RIPPLE_SLOW_CYCLES across the span) and the echo time (s, one over the period, [Dunn AN-5 p. 94]).
    The detrending and the search for the period are the program's own. None with too few points."""
    sel = (f >= lo) & (f <= hi)
    if int(np.sum(sel)) < RIPPLE_MIN_POINTS:
        return None
    fu, du = f[sel], db[sel]
    df = float(np.min(np.diff(fu))) if fu.size > 1 else 0.0
    if not df > 0:
        return None
    grid = np.arange(fu[0], fu[-1], df)
    if grid.size < RIPPLE_MIN_POINTS:
        return None
    y = np.interp(grid, fu, du)
    x = (grid - grid.mean()) / max(1e-9, (grid[-1] - grid[0]) / 2.0)
    coef = np.polyfit(x, y, RIPPLE_DETREND_DEGREE)
    r = y - np.polyval(coef, x)
    n = grid.size
    nfft = 1 << int(math.ceil(math.log2(8 * n)))
    spec = np.abs(np.fft.rfft(r * np.hanning(n), nfft))
    q = np.fft.rfftfreq(nfft, df)                      # cycles per hertz: seconds
    span = grid[-1] - grid[0]
    ok = q >= RIPPLE_SLOW_CYCLES / span
    if not np.any(ok) or not float(r.max() - r.min()) > 0:
        return {"pp": float(r.max() - r.min()), "period": float("nan"), "time": float("nan")}
    i = int(np.argmax(np.where(ok, spec, -1.0)))
    tau = float(q[i])
    # The slopes taken off again as a moving average one ripple period long (it passes the slopes and holds no
    # ripple of that period), read away from the ends it can't reach: the polynomial alone bends at the ends and
    # adds to the peak to peak.
    m = int(round(1.0 / (tau * df)))
    if 2 <= m < n // 2:
        csum = np.concatenate([[0.0], np.cumsum(y)])
        mov = (csum[m:] - csum[:-m]) / m                 # mean of y[j : j + m], centred at j + (m - 1) / 2
        centre = np.arange(len(mov)) + (m - 1) / 2.0
        slow = np.interp(np.arange(n), centre, mov)
        r = (y - slow)[m: n - m]
    pp = float(r.max() - r.min())
    return {"pp": pp, "period": 1.0 / tau if tau > 0 else float("nan"), "time": tau}


def _tone_points(inp: MeasInput, ch: str) -> Tuple[List[Tuple[float, float, float]], List[Tuple[float, float, bool]],
                                                    List[Part]]:
    """From the filter:<hz> parts: pass-band points (Hz, |H| volts per full-scale peak, floor), image points (Hz,
    |H|, seen), and the parts read. Stepped tones and their images as [Dunn AN-5 pp. 92-93] reads a filter."""
    pts, imgs, used = [], [], []
    for name, part in inp.parts_like("filter:").items():
        try:
            tone = _tone(part, ch)
        except _Dash:
            continue
        used.append(part)
        h = _vfs(tone)
        pts.append((float(tone.line.freq), h, 0.0))
        for lf in part.split.lines.get(ch, []):
            if lf.line.role != "image" or lf.line.order < 1:
                continue
            f = float(lf.line.freq)
            if f > _reach(part):
                continue
            # an image of the tone itself (|j rate +- f0|), not of a harmonic
            j = lf.line.order
            if not any(abs(f - abs(j * part.spec.rate + s * tone.line.freq)) < 1e-6 for s in (-1, 1)):
                continue
            p = 0.5 * lf.amp_v ** 2
            floor = _bin_noise(part, ch, f)
            seen = _seen(p, floor)
            amp = lf.amp_v if seen else math.sqrt(2.0 * floor * 10.0 ** (LINE_SEEN_OVER_NOISE_DB / 10.0))
            imgs.append((f, amp / float(tone.line.amp), seen))
    pts.sort()
    imgs.sort()
    return pts, imgs, used


def x10_filter(inp: MeasInput) -> Result:
    """[design 10.2 X10], the reconstruction filter, read with the figures of [Dunn AN-5 pp. 86-94]: pass-band deviation
    against 1 kHz and its edge (p. 88), ripple and its echoes (p. 94), attenuation at the folding frequency, least
    stop-band attenuation and the stop band's edge as the lowest frequency with that attenuation (pp. 87, 90). The pass
    band from periodic noise averaged in step (part noise:periodic: every bin of its period, the output over the signal
    as sent) and from stepped tones at -20 dBFS to 0.47 of the rate (filter:<hz> parts); the stop band from the noise's
    images and the tones' images. Readings, against the response at 1 kHz: the pass-band edge for a deviation of
    PASS_EDGE_DEV_DB; the largest deviation to the band-edge; the ripple apart from slow slopes, its period and the
    echoes it implies (time one over the period; a pair each 20 log10(10^(ripple/80) - 1), one alone 6 dB larger); the
    attenuation at half the rate; the stop-band edge; the least stop-band attenuation round each multiple of the rate in
    reach, "more than x dB" where the response meets the reference trace (the floor a tone of the same peak would show).
    The analyzer's own input ripple is not known ([design 7.6] has no response by frequency; [design 7.5]), so it is
    stated, not taken out. The sin x / x overlay only when the user says the DAC does not oversample (dac setting
    doesNotOversample)."""
    res = Result(procedure="spectra.x10_filter")
    keys = (("passEdge", "Pass-band edge", "kHz"), ("passDeviation", "Pass-band deviation against 1 kHz", "dB"),
            ("ripple", "Pass-band ripple, peak to peak, apart from slow slopes", "dB"),
            ("ripplePeriod", "Ripple period", "Hz"), ("echoTime", "Echo time (one over the ripple period)", "ms"),
            ("echoPair", "Echoes the ripple implies, each of a pair (linear phase)", "dB"),
            ("echoSingle", "Echo the ripple implies, one alone (minimum phase)", "dB"),
            ("atHalfRate", "Attenuation at half the rate", "dB"), ("stopEdge", "Stop-band edge", "kHz"))
    noise = inp.part("noise:periodic") if inp.has("noise:periodic") else None
    has_tones = bool(inp.parts_like("filter:"))
    if noise is None and not has_tones:
        for k, lab, u in keys:
            res.readings += _absent(k, lab, u)
        res.summary = f"The reconstruction filter: {NOT_MEASURED}."
        return res
    edge = _edge(inp)
    analyzer_note = ("the analyzer's own input ripple is not known here (7.6 does not measure its response by "
                     "frequency): neither taken out nor included in the figure")
    used: Dict[str, Part] = {}
    any_part = noise if noise is not None else next(iter(inp.parts_like("filter:").values()))
    rate = float(any_part.spec.rate)
    for ch in CHANNELS:
        f_all = np.array([])
        db_all = np.array([])
        floor_all = np.array([])
        how = ""
        nr_why = None
        if noise is not None:
            try:
                nr = noise_response(noise, ch)
                used["noise:periodic"] = noise
                if nr["f"].size:
                    href = float(np.interp(FILTER_REF_HZ, nr["f"], nr["h"]))
                    f_all, db_all = nr["f"], 20.0 * np.log10(np.maximum(nr["h"], 1e-300) / href)
                    floor_all = 20.0 * np.log10(np.maximum(nr["floor"], 1e-300) / href)
                    how = (f"periodic noise averaged in step over {int(noise.grid.periods or 0)} periods of "
                           f"{int(noise.sent.period)} frames ({_W.num(rate / noise.sent.period, 'Hz')} a bin)")
            except _Dash as e:
                nr_why = e.reason
        pts, imgs, tparts = _tone_points(inp, ch)
        for p in tparts:
            used[p.name] = p
        # the tones' scale: a tone near 1 kHz; else, with the noise's response, the nearest tone put on its scale
        # through the response at its frequency; else the nearest tone, and the pass-band figures are dashes
        t_ref, ref_words, pass_why = None, "dB re the response at 1 kHz", None
        if pts:
            near = min(pts, key=lambda x: abs(math.log(x[0] / FILTER_REF_HZ)))
            if abs(math.log2(near[0] / FILTER_REF_HZ)) <= FILTER_REF_NEAR_OCT + 1e-9:
                t_ref = near[1]
            elif f_all.size:
                at = _interp_db(f_all, db_all, near[0])
                if at is not None:
                    t_ref = near[1] / 10.0 ** (at / 20.0)
                    ref_words = (f"dB re the response at 1 kHz (the tones put on the noise's scale through its "
                                 f"response at {_hz(near[0])})")
            else:
                t_ref = near[1]
                pass_why = _W.minus(f"no stepped tone within a third of an octave of 1 kHz (the nearest is at "
                                    f"{_hz(near[0])})")
                ref_words = f"dB re the tone at {_hz(near[0])}: no tone near 1 kHz"
        if f_all.size == 0 and pts:
            fa = np.array([p[0] for p in pts] + [i[0] for i in imgs])
            ha = np.array([p[1] for p in pts] + [i[1] for i in imgs])
            o = np.argsort(fa)
            f_all, db_all = fa[o], 20.0 * np.log10(np.maximum(ha[o], 1e-300) / t_ref)
            floor_all = np.full(f_all.size, -np.inf)
            for j, (fi, hi_, seen) in enumerate(imgs):
                if not seen:
                    floor_all[np.searchsorted(f_all, fi)] = 20.0 * math.log10(hi_ / t_ref)
            how = f"{len(pts)} stepped tones at {_W.db(FILTER_LEVEL_DBFS, 'dBFS')} and their images"
        if f_all.size == 0:
            reason = nr_why or "no response point could be read"
            res.readings += [dash(k, lab, u, reason, channel=ch) for k, lab, u in keys]
            continue
        common = [f"from {how}", ref_words, analyzer_note, NOT_BEYOND]
        half = rate / 2.0
        # The stop band: the tones' images count beside the noise's response ([design 10.2 X10], "for the deepest,
        # tones"; [Dunn AN-5 p. 92]):
        # each region's least attenuation is the largest level of either, an image seen a figure, the noise where it
        # meets its floor a bound. With tones alone they are in the response already.
        sf, sdb, sfl, simg = f_all, db_all, floor_all, np.zeros(f_all.size, dtype=bool)
        st_common = common
        # Only the images seen count beside the noise: one under the noise in its bin is a bound the noise's own
        # response at that bin already gives, and mostly more tightly.
        seen_imgs = [i for i in imgs if i[2]]
        if noise is not None and nr_why is None and f_all.size and seen_imgs and t_ref:
            fi = np.array([i[0] for i in seen_imgs])
            di = np.array([20.0 * math.log10(max(i[1], 1e-300) / t_ref) for i in seen_imgs])
            fli = np.full(fi.size, -np.inf)
            o = np.argsort(np.concatenate([f_all, fi]), kind="stable")
            sf = np.concatenate([f_all, fi])[o]
            sdb = np.concatenate([db_all, di])[o]
            sfl = np.concatenate([floor_all, fli])[o]
            simg = np.concatenate([np.zeros(f_all.size, dtype=bool), np.ones(fi.size, dtype=bool)])[o]
            st_common = [f"from {how}, and {len(seen_imgs)} images of the stepped tones at "
                         f"{_W.db(FILTER_LEVEL_DBFS, 'dBFS')} seen over the noise"] + common[1:]
        pf, pdb = f_all[f_all < half], db_all[f_all < half]
        pe = _pass_edge(pf, pdb, PASS_EDGE_DEV_DB, FILTER_REF_HZ) if pass_why is None else None
        res.readings.append(_value("passEdge", "Pass-band edge", None if pe is None else pe / 1000.0, "kHz", ch,
                                   reason=pass_why or "no pass-band point", notes=common + [
                                       f"the highest frequency within ±{_W.db(PASS_EDGE_DEV_DB)} of 1 kHz, going up "
                                       f"from 1 kHz"]))
        in_band = (pf >= LOW_HZ) & (pf <= edge)
        if pass_why is not None:
            res.readings.append(dash("passDeviation", "Pass-band deviation against 1 kHz", "dB", pass_why,
                                     channel=ch))
        elif np.any(in_band):
            i = int(np.argmax(np.abs(pdb[in_band])))
            res.readings.append(_value("passDeviation", "Pass-band deviation against 1 kHz", float(pdb[in_band][i]),
                                       "dB", ch, reason="none", notes=common + [
                                           f"the largest from {_hz(LOW_HZ)} to {_hz(edge)}, at "
                                           f"{_hz(float(pf[in_band][i]))}"]))
        else:
            res.readings.append(dash("passDeviation", "Pass-band deviation against 1 kHz", "dB",
                                     "no point in the band", channel=ch))
        # ripple, below where the response first falls RIPPLE_EDGE_DB
        down = np.nonzero((pf >= FILTER_REF_HZ) & (pdb < -RIPPLE_EDGE_DB))[0]
        f_top = float(pf[down[0]]) if down.size else float(pf[-1]) if pf.size else 0.0
        rp = ripple(pf, pdb, RIPPLE_FROM_HZ, RIPPLE_REGION_SHARE * f_top) if pass_why is None else None
        rnotes = common + [f"from {_hz(RIPPLE_FROM_HZ)} to {_hz(RIPPLE_REGION_SHARE * f_top)}, a polynomial of degree "
                           f"{RIPPLE_DETREND_DEGREE} in frequency (the slow slopes) taken off"]
        if pass_why is not None:
            res.readings += [dash(k, lab, u, pass_why, channel=ch) for k, lab, u in keys[2:7]]
        elif rp is None:
            for k, lab, u in keys[2:7]:
                res.readings.append(dash(k, lab, u, "too few pass-band points to read a ripple", channel=ch))
        else:
            res.readings.append(_value("ripple", keys[2][1], rp["pp"], "dB", ch, reason="none", notes=rnotes))
            ok_period = math.isfinite(rp["period"])
            res.readings.append(_value("ripplePeriod", keys[3][1], rp["period"] if ok_period else None, "Hz", ch,
                                       reason="no periodic ripple", notes=rnotes))
            res.readings.append(_value("echoTime", keys[4][1], rp["time"] * 1000.0 if ok_period else None, "ms", ch,
                                       reason="no periodic ripple", notes=rnotes))
            if rp["pp"] > 0:
                pair, single = ripple_echo_db(rp["pp"])
                enotes = rnotes + ["20 log10(10^(ripple/80) − 1) each, re the impulse's main peak; one alone is "
                                   "6 dB larger [Dunn pp.86-93]"]
                res.readings.append(_value("echoPair", keys[5][1], pair, "dB", ch, reason="none", notes=enotes))
                res.readings.append(_value("echoSingle", keys[6][1], single, "dB", ch, reason="none", notes=enotes))
            else:
                res.readings += [dash(k, lab, u, "no ripple", channel=ch) for k, lab, u in keys[5:7]]
        # attenuation at half the rate
        below = sf[sf < half]
        above = sf[sf > half]
        if below.size and above.size:
            fb, fa = float(below[-1]), float(above[0])
            db_b = float(sdb[sf < half][-1])
            db_a = float(sdb[sf > half][0])
            t = (half - fb) / (fa - fb) if fa > fb else 0.0
            att = -(db_b + t * (db_a - db_b))
            res.readings.append(_value("atHalfRate", keys[7][1], att, "dB", ch, reason="none", notes=st_common + [
                f"interpolated between {_hz(fb)} and {_hz(fa)}", "attenuation: positive dB under 1 kHz"]))
        else:
            res.readings.append(dash("atHalfRate", keys[7][1], "dB", "no point either side of half the rate",
                                     channel=ch))
        # the stop band: least attenuation round each multiple of the rate in reach
        reach = _reach(any_part)
        width = pe if pe is not None else half
        j = 1
        a1 = None
        while j * rate - width < reach:
            lo_j, hi_j = max(half, j * rate - width), min(reach, j * rate + width)
            sel = (sf > lo_j) & (sf <= hi_j)
            k, lab = f"stopAtten:{j}", f"Least stop-band attenuation round {_khz(j * rate)}"
            if not np.any(sel):
                res.readings.append(dash(k, lab, "dB", "no point read in this region", channel=ch))
                j += 1
                continue
            i = int(np.argmax(sdb[sel]))
            worst, fw = float(sdb[sel][i]), float(sf[sel][i])
            met = worst <= float(sfl[sel][i]) + FLOOR_MEET_DB
            notes = st_common + [f"from {_khz(lo_j)} to {_khz(hi_j)}",
                                 f"least at {_hz(fw)}" + (", an image of a stepped tone" if simg[sel][i] else ""),
                                 "attenuation: positive dB under 1 kHz"]
            if met:
                notes.append("the response meets the reference trace (the floor a tone of the same peak shows): "
                             "more than this")
            seen_img = simg[sel] & ~np.isfinite(sfl[sel])
            if met and np.any(seen_img):
                deep = sdb[sel][seen_img]
                notes.append(_W.minus(f"the tones' images in this region read {_W.db(float(-deep.max()))} to "
                                      f"{_W.db(float(-deep.min()))} at their own frequencies"))
            res.readings.append(_value(k, lab, -worst, "dB", ch, reason="none", bound=">" if met else None,
                                       notes=notes))
            if j == 1:
                a1 = -worst
            j += 1
        if a1 is not None:
            stop = sf > (pe if pe is not None else half)     # a filter may stop below half the rate
            fs_, ds_ = sf[stop], sdb[stop]
            okp = -ds_ >= a1 - 1e-9
            # the lowest frequency from which the attenuation stays at the least of the first region
            idx = None
            for i in range(len(fs_) - 1, -1, -1):
                if fs_[i] > rate + width:
                    continue
                if okp[i]:
                    idx = i
                else:
                    break
            res.readings.append(_value("stopEdge", keys[8][1], None if idx is None else float(fs_[idx]) / 1000.0,
                                       "kHz", ch, reason="the stop band was not reached", notes=st_common + [
                                           _W.minus(f"where the attenuation first reaches the least round the rate, "
                                                    f"{_W.db(a1)}")]))
        else:
            res.readings.append(dash("stopEdge", keys[8][1], "kHz", "no stop-band point was read", channel=ch))
        # Series: the response, the reference trace, the tones and images, the sin x / x overlay when asked
        x, y = _cells(f_all, 10.0 ** (db_all / 10.0), float(f_all[0]), float(f_all[-1]), DISPLAY_CELLS, False)
        res.series.append(Series(key=f"filter:{ch}", label=f"Response, {how}", view="filter", x=x,
                                 y=_to_db(y, 1.0), x_unit="Hz", y_unit="dB", channel=ch))
        fin = np.isfinite(floor_all)
        if np.any(fin):
            x, y = _cells(f_all[fin], 10.0 ** (floor_all[fin] / 10.0), float(f_all[fin][0]), float(f_all[fin][-1]),
                          DISPLAY_CELLS, False)
            res.series.append(Series(key=f"filter:{ch}:reference", label=(
                "Reference: the floor a tone of the same peak shows (where the response meets it, the attenuation "
                "is more than that)"), view="filter", x=x, y=_to_db(y, 1.0), x_unit="Hz", y_unit="dB", channel=ch,
                role="reference"))
        if pts and t_ref:
            res.series.append(Series(key=f"filter:{ch}:tones", label="Stepped tones", view="filter",
                                     x=[p[0] for p in pts], y=[20.0 * math.log10(p[1] / t_ref) for p in pts],
                                     x_unit="Hz", y_unit="dB", channel=ch, kind="points"))
            if imgs:
                res.series.append(Series(key=f"filter:{ch}:images", label="The tones' images", view="filter",
                                         x=[i[0] for i in imgs], y=[20.0 * math.log10(i[1] / t_ref) for i in imgs],
                                         x_unit="Hz", y_unit="dB", channel=ch, kind="points"))
        if _dac(inp).get(NO_OVERSAMPLING_SETTING):
            fx = np.linspace(LOW_HZ, reach, DISPLAY_CELLS)
            s = np.abs(np.sinc(fx / rate)) / abs(np.sinc(FILTER_REF_HZ / rate))
            res.series.append(Series(key=f"filter:{ch}:sinc", label=(
                "sin x / x: a DAC that holds each sample (the user says it does not oversample)"), view="filter",
                x=[float(v) for v in fx], y=_to_db(list(s ** 2), 1.0), x_unit="Hz", y_unit="dB", channel=ch,
                role="reference"))
    res.record = _record(inp, used, passEdgeDevDb=PASS_EDGE_DEV_DB, analyzerRipple="not known (7.6)")
    res.summary = _summary(res, "passEdge", "The reconstruction filter: pass-band edge")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# X11: impulse and step [design 10.2 X11]
# ---------------------------------------------------------------------------------------------------------------------

def _oversampled(x: np.ndarray, up: int = OVERSAMPLE) -> np.ndarray:
    """One period, band-limited and oversampled by FFT zero-padding (the period is the loop: no ends). Oversampling to
    find a peak between samples, as [Dunn AN-5 p. 41] suggests; zero-padding a whole period is the program's own."""
    n = len(x)
    X = np.fft.rfft(x)
    m = n * up
    Y = np.zeros(m // 2 + 1, dtype=complex)
    Y[: len(X)] = X
    if n % 2 == 0:
        Y[n // 2] *= 0.5                     # the Nyquist bin shared by its two sides
    return np.fft.irfft(Y, m) * up


def _run_vfs(inp: MeasInput, parts: Iterable[Part], ch: str) -> Tuple[Optional[float], str]:
    """Volts of peak per full-scale peak for a waveform with no tone of its own: a square's or a tone's fitted line in
    this run; else the DAC's full scale as the user gives it (dac.fullScaleV, volts RMS); else L2 and L1
    [design 9.1]."""
    for p in parts:
        if p is None or _why(p):
            continue
        for ln in _tones_sent(p, ch):
            f = float(ln.freq)
            if p.split.method == "lines":
                a = _line_amp(p, ch, f)
            else:
                # from the grid's own period average: the split's gives bins near the mains back to the remainder
                try:
                    w = _period_wave(p, ch)
                except _Dash:
                    continue                    # a part whose periods disagree gives no scale
                u = f * len(w) / _fs(p)
                k = int(round(u))
                a = float(2.0 * abs(np.fft.rfft(w)[k]) / len(w)) if abs(u - k) < 1e-6 and 0 < k < len(w) / 2 else None
            if a and a > 0:
                return a / float(ln.amp), f"full scale from the fitted line of {p.name}"
    fsv = _dac(inp).get("fullScaleV")
    try:
        if fsv and float(fsv) > 0:
            return float(fsv) * math.sqrt(2.0), "full scale as the user gives it (dac.fullScaleV)"
    except (TypeError, ValueError):
        pass
    if inp.l2_v and inp.l2_v > 0:
        l1 = float(inp.l1_dbfs or 0.0)
        return float(inp.l2_v) * math.sqrt(2.0) * 10.0 ** (-l1 / 20.0), "full scale from L2 and L1"
    return None, "the DAC's full scale is not known in this run"


def _period_wave(part: Part, ch: str) -> np.ndarray:
    """The waveform averaged in step: the grid's own period average. Not the split's coherent part, which gives the bins
    near the mains list back to the remainder [design 8.3]: a square of 100 Hz would lose its fundamental there. Hum not
    locked to the period averages down here, as everything else not locked to it does."""
    why = _why(part)
    if why:
        raise _Dash(why)
    g = int(part.grid.period)
    x = np.asarray(part.grid.left if ch == "L" else part.grid.right, dtype=float)
    if g <= 0 or len(x) < g:
        raise _Dash("the waveform was not averaged in step (the signal has no period on the grid)")
    avg = _C.period_average(x, g)
    # [design 8.3]: the average stands for the signal only if every period holds it. A grid placed partly outside the
    # signal (a part whose pilots were not found, timed by the session's clock and placed by correlation) mixes in what
    # was played before it, and a waveform compared at 1 % of its peak (X12) then reads that as clipping.
    m = len(x) // g
    if m >= 2:
        per = x[: m * g].reshape(m, g) - avg[None, :]
        worst = np.max(np.abs(per), axis=1)
        sigma = 1.4826 * float(np.median(np.abs(per - np.median(per))))
        peak = float(np.max(np.abs(avg)))
        allowed = max(PERIODS_DEPART_SHARE * peak, PERIODS_NOISE_TIMES * sigma)
        i = int(np.argmax(worst))
        if peak > 0 and float(worst[i]) > allowed:
            raise _Dash(f"its periods disagree: period {i + 1} of {m} departs from their average by "
                        f"{_W.num(100.0 * float(worst[i]) / peak, '%')} of the peak, so the record holds more than "
                        "the repeated signal (8.3)")
    return avg


def _fold_energy_db(part: Part, avg: np.ndarray) -> Optional[float]:
    """The averaged period's power from FOLD_NEAR_SHARE of the capture's folding frequency up, over its whole (dB):
    the label of [design 10.2 X11]."""
    sp = _S.exact(avg - avg.mean(), _fs(part))
    tot = float(np.sum(sp.pwr))
    nyq = part.capture.fs / 2.0
    near = float(np.sum(sp.pwr[(sp.f >= FOLD_NEAR_SHARE * nyq) & (sp.f <= nyq)]))
    return _db10(near / tot) if tot > 0 and near > 0 else None


def x11_impulse(inp: MeasInput) -> Result:
    """[design 10.2 X11] (from Audio Science Review and the SBAF posting standards, which have no key): the impulse
    and the step (parts impulse and square), each the waveform averaged in step; peaks found by oversampling the
    averaged period (a peak from samples can read low, [Dunn AN-5 pp. 39-41]; 3.01 dB at a quarter of the rate,
    [design Appendix B]), in dB FS peak; the step's overshoot; a picture with real energy near the capture's folding
    frequency labelled: its ringing may be the analyzer's [design 10.2 X11]."""
    res = Result(procedure="spectra.x11_impulse")
    keys = (("impulsePeak", "Impulse peak, oversampled", "dB FS peak", "impulse"),
            ("impulsePeakSamples", "Impulse peak from the samples alone", "dB FS peak", "impulse"),
            ("stepPeak", "Step peak, oversampled", "dB FS peak", "square"),
            ("stepOvershoot", "Step overshoot", "%", "square"))
    if not inp.has("impulse") and not inp.has("square"):
        for k, lab, u, _ in keys:
            res.readings += _absent(k, lab, u)
        res.summary = f"Impulse and step: {NOT_MEASURED}."
        return res
    used = {n: inp.part(n) for n in ("impulse", "square") if inp.has(n)}
    folded: Dict[str, List[str]] = {}
    for ch in CHANNELS:
        vfs, vfs_words = _run_vfs(inp, [used.get("square")] + list(inp.parts_like("peaks:").values()), ch)
        for name in ("impulse", "square"):
            mine = [k for k in keys if k[3] == name]
            if name not in used:
                res.readings += [dash(k, lab, u, NOT_MEASURED, channel=ch) for k, lab, u, _ in mine]
                continue
            part = used[name]
            if ch not in _channels(part):
                continue
            try:
                avg = _period_wave(part, ch)
                if vfs is None:
                    raise _Dash(vfs_words)
            except _Dash as e:
                res.readings += [dash(k, lab, u, e.reason, channel=ch) for k, lab, u, _ in mine]
                continue
            fs = _fs(part)
            up = _oversampled(avg)
            fe = _fold_energy_db(part, avg)
            notes = [f"the waveform averaged in step over {int(part.grid.periods or 0)} periods", vfs_words,
                     f"oversampled {OVERSAMPLE} times (band-limited, the period as a loop)", NOT_BEYOND]
            label_fold = ""
            if fe is not None and fe >= FOLD_ENERGY_DB:
                label_fold = (f"real energy near the capture's folding frequency ({_W.db(fe)} from "
                              f"{_khz(FOLD_NEAR_SHARE * part.capture.fs / 2.0)} up): its ringing may be the analyzer's")
                notes.append(label_fold)
                folded.setdefault(name, []).append(ch)
            i_pk = int(np.argmax(np.abs(up)))
            centre = i_pk // OVERSAMPLE
            if name == "impulse":
                res.readings.append(_value("impulsePeak", keys[0][1], _db20(float(np.max(np.abs(up))) / vfs),
                                           "dB FS peak", ch, reason="no peak", notes=notes))
                res.readings.append(_value("impulsePeakSamples", keys[1][1], _db20(float(np.max(np.abs(avg))) / vfs),
                                           "dB FS peak", ch, reason="no peak", notes=notes[:2] + [
                                               "the largest grid sample: may read low [Dunn pp.39-41]", NOT_BEYOND]))
            else:
                d = np.diff(np.concatenate([avg, avg[:1]]))
                centre = int(np.argmax(d))                       # the rising edge
                g = len(avg)
                high = np.roll(avg, -centre)[g // 4: g // 2]     # the second quarter: settled high
                low = np.roll(avg, -centre)[3 * g // 4:]          # the last quarter: settled low
                hi_lvl, lo_lvl = float(np.median(high)), float(np.median(low))
                step = hi_lvl - lo_lvl
                upr = np.roll(up, -centre * OVERSAMPLE)[: g * OVERSAMPLE // 2]
                over = (float(np.max(upr)) - hi_lvl) / step * 100.0 if step > 0 else None
                res.readings.append(_value("stepPeak", keys[2][1], _db20(float(np.max(np.abs(up))) / vfs),
                                           "dB FS peak", ch, reason="no peak", notes=notes))
                res.readings.append(_value("stepOvershoot", keys[3][1], over, "%", ch, reason="no step was found",
                                           notes=notes + ["the highest point after the rising edge over the settled "
                                                          "step, in per cent of the step"]))
            # the waveform drawn round the peak or the edge
            b, a = int(IMPULSE_BEFORE_S * fs), int(IMPULSE_AFTER_S * fs)
            idx = (np.arange(-b, a) + centre) % len(avg)
            res.series.append(Series(key=f"{name}:{ch}", label=(
                f"{'Impulse' if name == 'impulse' else 'Step'}, averaged in step"
                + (f" ({label_fold})" if label_fold else "")), view="impulse",
                x=[float(v) for v in np.arange(-b, a) / fs * 1000.0], y=[float(v) for v in avg[idx] / vfs],
                x_unit="ms", y_unit=_L.FRACTION_OF_PEAK, channel=ch))
    res.record = _record(inp, used, oversample=OVERSAMPLE, foldedNearNyquist=folded)
    res.summary = _summary(res, "impulsePeak", "Impulse peak")
    return res


# ---------------------------------------------------------------------------------------------------------------------
# X12: peaks between samples; headroom [design 10.2 X12; Dunn AN-5 pp. 98-101]
# ---------------------------------------------------------------------------------------------------------------------

def _peak_parts(inp: MeasInput) -> Tuple[Dict[int, Part], Dict[int, Part]]:
    """(peaks:<d> by divisor, references by divisor): peaks:ref under its own divisor, peaks:ref:<d> under d."""
    forms, refs = {}, {}
    for name, part in inp.parts_like("peaks:").items():
        bits = name.split(":")
        if bits[1] == "ref":
            d = int(float(bits[2])) if len(bits) > 2 else int(part.spec.p("divisor", 4) or 4)
            refs[d] = part
        else:
            try:
                forms[int(float(bits[1]))] = part
            except ValueError:
                continue
    return forms, refs


def _odd_lines(part: Part, f0: float) -> List[Tuple[int, float]]:
    """(h, Hz) of the odd multiples 3, 5, 7 ... of the tone up to the capture's reach."""
    reach = _reach(part)
    out, h = [], 3
    while h * f0 <= reach:
        out.append((h, h * f0))
        h += 2
    return out


def _odd_what(h: int, d: int, f0: float, rate: float) -> str:
    """What lies at h times a d-th of the rate on a linear DAC: the tone's own image (h = j d +- 1), or a harmonic
    (the program's own arithmetic of [design 10.2 X12])."""
    if h % d in (1, d - 1):
        j = (h + 1) // d if h % d == d - 1 else (h - 1) // d
        return (f"the tone's own image falls here ({'' if j == 1 else f'{j} × '}{_khz(rate)} "
                f"{'−' if h % d == d - 1 else '+'} {_khz(f0)}): on a linear DAC this line is the filter's")
    half = rate / 2.0
    where = "" if h * f0 < half - 1e-6 * rate else (", at half the rate" if h * f0 <= half + 1e-6 * rate
                                                     else ", above half the rate")
    return f"the tone's harmonic {h}{where}"


def _vec_at_sent(part: Part, ch: str, tone: LineFit, f: float, h: int) -> Optional[complex]:
    """The line at h times the tone, turned so that the tone has its phase as sent: two copies of one signal then
    share a time origin, whatever frame their grids start on (a time shift turns line h by h times the tone's turn)."""
    v, t = _line_vec(part, ch, f), _line_vec(part, ch, float(tone.line.freq))
    if v is None or t is None or not abs(t) > 0:
        return None
    turn = np.angle(t) - float(tone.line.phase)
    return complex(v * np.exp(-1j * h * turn))


def _sent_lines(part: Part, ch: str) -> Optional[np.ndarray]:
    """The signal as sent, one period, as line vectors in fractions of full scale by bin (bin 1 the tone of a period
    one cycle long, as the peaks-between forms are), turned so that the tone has its phase as sent."""
    try:
        x = _sent_period(part, ch)
    except (AttributeError, IndexError, TypeError):
        return None
    n = len(x)
    if n < 2:
        return None
    v = 2.0 * np.fft.rfft(x) / n / (2.0 ** (int(part.spec.bits) - 1))
    t = _tones_sent(part, ch)
    if not t or not abs(v[1]) > 0:
        return None
    turn = np.angle(v[1]) - float(t[0].phase)
    return v * np.exp(-1j * np.arange(len(v)) * turn)


@dataclasses.dataclass
class _Change:
    """X12's products as the change between the two copies (V^2 unless said; [design 10.2 X12; design errata E14]; the
    clipping verdict [design T11]): what is left, the noise of that difference, the test signals' own change, what a
    smooth third-order law would change the same lines by, the frequencies read, the multiples not read on both copies,
    the multiples whose change stands clear of all three, and the ratio the lower copy was scaled by (the tone's, as
    read)."""
    left: float = 0.0
    noise: float = 0.0
    own: float = 0.0
    smooth: float = 0.0
    fl: List[float] = dataclasses.field(default_factory=list)
    missed: List[int] = dataclasses.field(default_factory=list)
    clear: List[int] = dataclasses.field(default_factory=list)
    ratio: float = 1.0


def _change_products(part: Part, ref: Part, ch: str, tone: LineFit, rtone: LineFit) -> _Change:
    """[design 10.2 X12; design errata E14]: the products are the change against the same tone 3.01 dB lower, the lower
    copy's lines scaled up and taken off as vectors so the tone's images cancel; the design's text (products at odd
    multiples of a quarter of the rate) would read the filter's image rejection. At each odd multiple the lower copy's
    line, scaled up by the tone's own ratio between the copies as read (both turned to the phase as sent, the program's
    own step, so a flat gain or phase step between the two captures, such as two ranges, cancels with the images), taken
    from the full-level line as vectors. The tone's images scale with it and cancel; clipping and overload products
    don't. Neither does the rounding of the two signals' own codes (undithered, a different pattern at each level): that
    change as sent is worked out from the codes, at the size the line was read at (the filter's response there, an upper
    estimate as it holds the noise too), never more than at the DAC's full scale with no filter (the program's own
    allowance). Nor does a smooth law: a third-order term grows by the ratio cubed, so its change on a line is (ratio^3
    - ratio) times the lower copy's line; that is held beside each line for the clipping verdict [design T11] (the rule
    against that law is the program's own)."""
    out = _Change()
    f0 = float(tone.line.freq)
    tv, rv = _vec_at_sent(part, ch, tone, f0, 1), _vec_at_sent(ref, ch, rtone, f0, 1)
    if tv is not None and rv is not None and abs(rv) > 0:
        r: complex = tv / rv
    else:
        r = complex(float(tone.amp_v) / float(rtone.amp_v))
    out.ratio = abs(r)
    cubic = abs(r) ** 3 - abs(r)
    d = int(round(float(part.spec.rate) / f0)) if f0 > 0 else 0
    sf, sr = _sent_lines(part, ch), _sent_lines(ref, ch)
    # the codes' own ratio at the tone: what the scaling by the tone as read amounts to in the codes
    rc = sf[1] / sr[1] if sf is not None and sr is not None and len(sf) > 1 and abs(sr[1]) > 0 else None
    vfs2 = _vfs(tone) ** 2
    for h, f in _odd_lines(part, f0):
        a = _vec_at_sent(part, ch, tone, f, h)
        b = _vec_at_sent(ref, ch, rtone, f, h)
        if a is None or b is None:
            out.missed.append(h)
            continue
        left = 0.5 * abs(a - r * b) ** 2
        noise = _line_floor_v2(part, ch, f) + abs(r) ** 2 * _line_floor_v2(ref, ch, f)
        own = 0.0
        if rc is not None and d >= 2 and len(sf) == len(sr):
            k = h % d
            k = min(k, d - k)                  # a line above half the rate is an image of the one at bin k
            if 0 < k < len(sf):
                dk = abs(sf[k] - rc * sr[k])
                size = max(abs(sf[k]), abs(rc * sr[k]))
                full = 0.5 * dk * dk * vfs2    # at full scale with no filter
                own = full if not size > 0 else min(full, 0.5 * (dk / size) ** 2 * max(abs(a), abs(r * b)) ** 2)
        smooth = 0.5 * (cubic * abs(b)) ** 2
        out.left += left
        out.noise += noise
        out.own += own
        out.smooth += smooth
        if left > (noise + own + smooth) * 10.0 ** (CLIP_OVER_SMOOTH_DB / 10.0):
            out.clear.append(h)
        out.fl.append(f)
    return out


def x12_peaks(inp: MeasInput) -> Result:
    """[design 10.2 X12; design errata E14; Dunn AN-5 pp. 98-101; design T11]. The quarter-rate tone at 45 degrees and
    the +1.25 and +0.69 dB forms ([design Appendix B]) (peaks:4, peaks:6, peaks:8), each against the same tone 3.01 dB
    lower at the same frequency (peaks:ref:<d>, or peaks:ref when its divisor is d): the tone's level less the
    reference's, less the difference as sent (a shortfall is compression). The lines at odd multiples of the tone to the
    capture's reach, each re the tone and named for what lies there: for a tone at a d-th of the rate the tone's own
    images fall on h = j d +- 1, so on a linear DAC those lines are the filter's image rejection, not products. The
    products are therefore read as the change between the two levels: the lower copy's lines scaled up by the tone's own
    ratio as read and taken from the full-level ones as vectors, what is left re the tone, a "<" bound at the noise of
    that difference when nothing stands clear of it [design 11.2]. They are called clipping only where they also stand
    CLIP_OVER_SMOOTH_DB clear of what a smooth third-order law changes the same lines by (a DAC's ordinary distortion
    doesn't scale with the tone either). THD+N in 20 kHz. Without a reference at the same frequency the shortfall and
    the products are dashes (a reference at another frequency would put the DAC's response between the two into them)
    and no verdict is drawn for that form (record notJudged). From the square wave and the sequence
    (headroom:square:<f>, headroom:mls:<f>): where the ringing clips, in dB FS peak, and whether it clips or wraps (the
    sign inverts), the two behaviours of [Dunn AN-5 pp. 98-101]."""
    res = Result(procedure="spectra.x12_peaks")
    forms, refs = _peak_parts(inp)
    heads = inp.parts_like("headroom:")
    if not forms and not heads:
        res.readings = _absent("peaksCompression:4", "Peaks between samples, compression", "dB")
        res.summary = f"Peaks between samples and headroom: {NOT_MEASURED}."
        return res
    used: Dict[str, Part] = {}
    clipping: Dict[str, bool] = {}
    unjudged: Dict[str, List[int]] = {}
    verdicts: Dict[str, Dict[str, Any]] = {}
    for d, part in sorted(forms.items()):
        used[part.name] = part
        # [design 10.2 X12]: "against the same tone 3.01 dB lower": only a reference at this divisor (the same
        # frequency) will do. A reference at another frequency puts the DAC's response between the two into the figure.
        ref = refs.get(d)
        if ref is not None:
            used[ref.name] = ref
        for ch in _channels(part):
            kc, lc = f"peaksCompression:{d}", f"Peaks between samples at a {d}th of the rate, against the lower copy"
            kp, lp = (f"peaksProducts:{d}", f"Products at odd multiples of a {d}th of the rate, the change from the "
                                            f"lower copy")
            kt, lt = f"peaksThdn:{d}", f"THD+N in 20 kHz, the tone at a {d}th of the rate"
            try:
                tone = _tone(part, ch)
            except _Dash as e:
                res.readings += [dash(k, lab, "dB", e.reason, channel=ch) for k, lab in ((kc, lc), (kp, lp), (kt, lt))]
                continue
            f0 = float(tone.line.freq)
            rate = float(part.spec.rate)
            p_tone = 0.5 * tone.amp_v ** 2
            # the lines themselves, at full level, each named for what lies there
            for h, f in _odd_lines(part, f0):
                a = _line_amp(part, ch, f)
                kl, ll = f"peaksLine:{d}:{h}", f"Level at {h} times a {d}th of the rate ({_khz(f)})"
                if a is None:
                    res.readings.append(dash(kl, ll, "dBc", "the line is not on the signal's period", channel=ch))
                    continue
                v, b = _seen_or_bound(0.5 * a * a, _line_floor_v2(part, ch, f), p_tone)
                res.readings.append(_value(kl, ll, v, "dBc", ch, reason="nothing read there", bound=b, notes=[
                    _odd_what(h, d, f0, rate), "dBc re the tone, the full-level form's line", NOT_BEYOND]
                    + (["under the noise in its bin: a bound"] if b else [])))
            rtone, no_ref = None, None
            if ref is None:
                no_ref = (f"no reference at the same frequency: the same tone 3.01 dB lower (peaks:ref:{d}) was not "
                          "measured in this run")
            else:
                try:
                    rtone = _tone(ref, ch)
                    if abs(f0 - float(rtone.line.freq)) > 1e-6 * f0:
                        raise _Dash(f"no reference at the same frequency: {ref.name} is at "
                                    f"{_hz(float(rtone.line.freq))}, not {_hz(f0)}")
                except _Dash as e:
                    rtone, no_ref = None, e.reason
            prod_db, prod_bound, fl, prods, seen = None, None, [], False, False
            if rtone is not None:
                sent_diff = 20.0 * math.log10(float(tone.line.amp) / float(rtone.line.amp))
                got = 20.0 * math.log10(tone.amp_v / rtone.amp_v)
                short: Optional[float] = got - sent_diff
                notes = [_W.minus(f"the tone at {_hz(f0)} sent {_W.db(sent_diff)} over the reference; its peak "
                                  f"between samples {_W.db(20 * math.log10(float(tone.line.amp)), 'dB FS peak')}"),
                         "each tone's fitted line", "dB: negative is a shortfall (compression)", NOT_BEYOND] + \
                    _kept_note(part)
                comp = short < -COMPRESSION_SEEN_DB
                chg = _change_products(part, ref, ch, tone, rtone)
                fl, own = chg.fl, chg.own
                prod_db, prod_bound = _seen_or_bound(chg.left, chg.noise + own, p_tone)
                seen = prod_bound is None and prod_db is not None
                # a DAC's ordinary distortion doesn't scale with the tone either: clipping only where the change
                # stands clear of what a smooth law gives the same lines
                prods = seen and bool(chg.clear)
                pwords = [_W.minus(f"the lower copy's lines scaled up {_W.db(20.0 * math.log10(chg.ratio))} (the "
                                   f"tone's own ratio between the copies as read; {_W.db(sent_diff)} as sent) and "
                                   "taken from the full-level lines as vectors: the tone's images scale with it and "
                                   "cancel, as does a flat gain step between the two captures; clipping, overload "
                                   "and the DAC's ordinary distortion do not"),
                          "dBc re the tone"]
                r_full, r_low = int(part.capture.input_range), int(ref.capture.input_range)
                if r_full != r_low:
                    pwords.append(f"the copies were read on different ranges ({r_full} and {r_low} dBV): a difference "
                                  "between the two ranges' responses at these lines, beyond a flat step, is not taken "
                                  "out and would be left in this figure")
                if chg.missed:
                    pwords.append("not read on both copies at " + ", ".join(f"{h} times" for h in chg.missed))
                if own > 0:
                    pwords.append(_W.minus(f"the test signals' own codes change by {_W.db(_db10(own / p_tone), 'dBc')} "
                                           "at those lines (their rounding, as sent): read beside the noise"))
                if prod_bound:
                    pwords.append(f"nothing stands {_W.db(LINE_SEEN_OVER_NOISE_DB)} clear of the noise of the "
                                  "difference" + (" and the test signals' own change" if own > 0 else "")
                                  + ": a bound")
                elif not prods:
                    pwords.append(_W.minus(
                        f"no line's change stands {_W.db(CLIP_OVER_SMOOTH_DB)} clear of what a smooth third-order law "
                        f"gives the same lines over the {_W.db(sent_diff)}: the DAC's ordinary distortion, not called "
                        "clipping"))
            else:
                # Without the lower copy no verdict is drawn: the images can't be taken out, and the DAC's ordinary
                # distortion at those lines can't be told from clipping.
                short, comp, pwords = None, False, []
                notes = []
            clips: Optional[bool] = bool(comp or prods) if rtone is not None else None
            clipping[ch] = clipping.get(ch, False) or bool(clips)
            if rtone is None:
                unjudged.setdefault(ch, []).append(d)
                words = ("not judged: no lower copy at the same frequency to compare the shortfall and the products "
                         "with")
            elif clips:
                words = "clips between samples: " + ", ".join(
                    w for w, on in ((_W.minus(f"a shortfall of {_W.db(-short)}"), comp),
                                    ("products at odd multiples of the tone that do not scale with it, beyond what "
                                     "ordinary distortion gives", prods)) if on)
            elif seen:
                words = ("no clipping seen between samples: the products that do not scale with the tone are within "
                         "what ordinary distortion gives")
            else:
                words = "no clipping seen between samples"
            verdicts.setdefault(ch, {})[str(d)] = {"clips": clips, "shortfallDb": short, "productsDbc": prod_db,
                                                   "productsBound": prod_bound, "productsSeen": seen,
                                                   "productsClipping": prods, "words": words,
                                                   "sameFrequencyReference": rtone is not None}
            if rtone is not None:
                res.readings.append(_value(kc, lc, short, "dB", ch, reason="none", notes=notes + [words]))
                res.readings.append(_value(kp, lp, prod_db, "dBc", ch, bound=prod_bound, reason=(
                    "no odd multiple of the tone lies within the capture's reach" if not fl else
                    "nothing was left"), notes=[f"at {', '.join(_hz(f) for f in fl)}" if fl else "none within the reach"]
                    + pwords + [words, NOT_BEYOND]))
            else:
                res.readings.append(dash(kc, lc, "dB", no_ref, channel=ch))
                res.readings.append(dash(kp, lp, "dBc", no_ref + ": the tone's own images can't be taken out, so a "
                                                         "product can't be told from them", channel=ch))
            try:
                resid, total, _ = _thdn_narrow(part, ch, LOW_HZ, min(X12_THDN_HZ, _reach(part)))
                tv = _db10(resid / total)
            except _Dash as e:
                res.readings.append(dash(kt, lt, "dB", e.reason, channel=ch))
            else:
                res.readings.append(_value(kt, lt, tv, "dB", ch, reason="nothing beside the tone was read in the band",
                                           notes=[
                    f"band {_hz(LOW_HZ)} to {_hz(X12_THDN_HZ)}", "unweighted", "detector RMS",
                    "narrow notch: the tone's line and the guard out", "it sees only clipping that spreads into the "
                    "band [review A]", NOT_BEYOND] + _kept_note(part)))
            if short is not None:
                res.series.append(_A17.linked(Series(key=f"peaks:{d}:{ch}",
                                                     label=f"Shortfall against the lower copy, 1/{d} of the rate",
                                                     view="peaks", x=[float(d)], y=[short], x_unit="divisor",
                                                     y_unit="dB", channel=ch, kind="points"),
                                              [kc if rtone is not None else None]))
    hr, hrec = _headroom(inp, heads, used)
    res.readings += hr
    res.record = _record(inp, used, clipping=clipping, peaks=verdicts, headroom=hrec,
                         notJudged={c: v for c, v in unjudged.items()})
    any_clip = any(clipping.values())
    bits = [("Peaks between samples: clipping seen (" + ", ".join(c for c in CHANNELS if clipping.get(c)) + ")."
             if any_clip else "Peaks between samples: no clipping seen.") if clipping else ""]
    nj = sorted({d for ds in unjudged.values() for d in ds})
    if nj:
        bits.append("Not judged at " + ", ".join(f"1/{d}" for d in nj) + " of the rate: no reference at the same "
                    "frequency.")
    for fam, by in sorted(hrec.items()):
        seen = [c for c in CHANNELS if (by.get(c) or {}).get("clips")]
        what = "square wave" if fam == "square" else "sequence"
        bits.append(f"The {what}'s ringing " + (("wraps" if any(by[c].get("wraps") for c in seen) else "clips")
                                                + f" ({', '.join(seen)})." if seen else "is not clipped."))
    res.summary = " ".join(b for b in bits if b) or "Peaks between samples and headroom: no reading."
    return res


def _limit_from_area(obs: np.ndarray, pred: np.ndarray, wraps: bool) -> float:
    """The limit L (volts) at which holding the scaled copy (or wrapping it, the sign inverting: a change of 2 L) takes
    off the area the capture shows (the program's own estimate). The analyzer's band-limiting spreads the change but
    keeps its area, so the area is read, not the waveform at one instant (a wrap's jump rings far past the limit). Each
    excursion is weighed by the copy's sign there, so the positive and negative peaks add."""
    ap = np.abs(pred)
    target = -float(np.sum((obs - pred) * np.sign(pred)))

    def removed(lim: float) -> float:
        over = ap > lim
        return float(np.sum(over)) * 2.0 * lim if wraps else float(np.sum(ap[over] - lim))

    top = float(ap.max())
    lo, hi = 0.5 * top, top                     # removed() falls from lo to hi (nothing is removed at the top)
    if not target > 0 or removed(lo) <= target:
        return lo if target > 0 else top
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if removed(mid) > target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _align(x: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """x rotated to line up with ref (the largest positive circular correlation; the program's own)."""
    c = np.fft.irfft(np.fft.rfft(ref) * np.conj(np.fft.rfft(x)), len(x))
    return np.roll(x, int(np.argmax(c)))


def _headroom(inp: MeasInput, heads: Dict[str, Part], used: Dict[str, Part]
              ) -> Tuple[List[Reading], Dict[str, Any]]:
    """[design 10.2 X12] from the square wave and the sequence (a full-scale square wave and a maximum-length sequence
    raised by fractions of full scale, as [Dunn AN-5 pp. 98-101] probes a DAC's headroom): each family's waveforms by
    fraction of full scale, against the lowest fraction scaled up (the comparison is the program's own); the first that
    departs by HEADROOM_DEPART_SHARE of its peak clips there (its largest excursion, dB FS peak), and wraps when the
    sign inverts where the scaled copy goes beyond it."""
    out: List[Reading] = []
    rec: Dict[str, Any] = {}
    fams: Dict[str, List[Tuple[float, Part]]] = {}
    for name, part in heads.items():
        bits = name.split(":")
        if len(bits) != 3:
            continue
        try:
            fams.setdefault(bits[1], []).append((float(bits[2]), part))
        except ValueError:
            continue
    for fam, lst in sorted(fams.items()):
        lst.sort(key=lambda x: x[0])
        for _, p in lst:
            used[p.name] = p
        key, label = f"headroomClip:{fam}", f"Where the {'square wave' if fam == 'square' else 'sequence'}'s ringing clips"
        # full scale from the square's lowest fraction first (the least likely to be clipped), then the peaks' tones
        squares = sorted(fams.get("square", []), key=lambda x: x[0])
        for ch in CHANNELS:
            vfs, vw = _run_vfs(inp, [p for _, p in squares] + list(inp.parts_like("peaks:").values()), ch)
            try:
                if vfs is None:
                    raise _Dash(vw)
                waves = []
                for fr, p in lst:
                    try:
                        waves.append((fr, _period_wave(p, ch)))
                    except _Dash as e:
                        raise _Dash(f"{p.name}: {e.reason}")
            except _Dash as e:
                out.append(dash(key, label, "dB FS peak", e.reason, channel=ch))
                continue
            f0, w0 = waves[0]
            base = _oversampled(w0)
            found = None
            top_db = None
            for fr, w in waves:
                obs = _oversampled(_align(w, w0))
                pred = base * (fr / f0)
                top_db = _db20(float(np.max(np.abs(obs))) / vfs)
                gap = np.abs(obs - pred)
                i = int(np.argmax(gap))
                if float(gap[i]) > HEADROOM_DEPART_SHARE * float(np.max(np.abs(pred))):
                    # At the greatest departure a held waveform sits at the limit on the copy's side; a wrapped one
                    # has come round to the other side, the copy less twice the limit (wrapping:
                    # [Dunn AN-5 pp. 98-99]). Its jumps ring past the limit elsewhere, so the largest excursion is not
                    # the limit.
                    wraps = bool(np.sign(obs[i]) != np.sign(pred[i]))
                    found = (fr, _db20(_limit_from_area(obs, pred, wraps) / vfs), wraps)
                    break
            notes = [f"{len(waves)} fraction(s) of full scale, each averaged in step and oversampled "
                     f"{OVERSAMPLE} times, against the lowest ({_W.num(f0)}) scaled up", vw, NOT_BEYOND]
            if found is None:
                out.append(_value(key, label, top_db, "dB FS peak", ch, reason="no peak", bound=">", notes=notes + [
                    "no clipping up to the highest fraction played: a bound"]))
                rec.setdefault(fam, {})[ch] = {"clips": False, "wraps": False, "reachedDb": top_db}
            else:
                fr, lim_db, wraps = found
                how = "wraps (the sign inverts) [Dunn p.98]" if wraps else "clips (the waveform is held)"
                out.append(_value(key, label, lim_db, "dB FS peak", ch, reason="no peak", notes=notes + [
                    f"departs at a fraction of {_W.num(fr)}: it {how}"]))
                rec.setdefault(fam, {})[ch] = {"clips": True, "wraps": wraps, "atFraction": fr, "limitDb": lim_db,
                                               "words": how}
    return out, rec


# ---------------------------------------------------------------------------------------------------------------------
# X13: where harmonics fold [design 10.2 X13]
# ---------------------------------------------------------------------------------------------------------------------

def x13_folding(inp: MeasInput) -> Result:
    """[design 10.2 X13] (from the design's independent review; the program's own reading): for each tone part (wide,
    t0, t1), the harmonics 2 to 10 above half the folding rate (a setting, dac.foldingRate; the DAC's rate unless given:
    an oversampling DAC folds round its conversion rate) are marked as candidates where they fold to, with the level
    found there: a candidate, never a verdict (the DAC may have a line of its own there)."""
    res = Result(procedure="spectra.x13_folding")
    parts = [(n, inp.part(n)) for n in X13_PARTS if inp.has(n)]
    if not parts:
        res.readings = _absent("foldCandidates", "Harmonics that may fold", "")
        res.summary = f"Where harmonics fold: {NOT_MEASURED}."
        return res
    fold_set = _dac(inp).get(FOLDING_RATE_SETTING)
    blocks: Dict[str, Dict[str, List[int]]] = {}
    for name, part in parts:
        try:
            fold = float(fold_set) if fold_set else float(part.spec.rate)
        except (TypeError, ValueError):
            fold = float(part.spec.rate)
        fwords = (f"folding rate {_khz(fold)} as set" if fold_set else
                  f"folding rate {_khz(fold)}, the DAC's rate (set dac.foldingRate for an oversampling DAC)")
        for ch in _channels(part):
            try:
                tone = _tone(part, ch)
            except _Dash as e:
                res.readings.append(dash(f"foldCandidates:{name}", f"Harmonics that may fold, {name}", "", e.reason,
                                         channel=ch))
                continue
            f0 = float(tone.line.freq)
            reach = _reach(part)
            xs, ys, count = [], [], 0
            for h in range(2, HARMONICS_MAX + 1):
                fh = h * f0
                if fh <= fold / 2.0:
                    continue
                alias = abs(fh - round(fh / fold) * fold)
                if not (LOW_HZ <= alias <= reach):
                    continue
                count += 1
                k, lab = f"fold:{name}:{h}", f"Harmonic {h} of {_hz(f0)} folded to {_hz(alias)} ({name})"
                notes = [f"candidate: harmonic {h} ({_hz(fh)}) above half the folding rate folds to {_hz(alias)}",
                         fwords, "dBc re the tone", "a candidate, not a verdict: the DAC may have a line there",
                         NOT_BEYOND]
                if any(abs(alias - j * f0) < GUARD_HZ for j in range(1, HARMONICS_MAX + 1)):
                    res.readings.append(dash(k, lab, "dBc", f"it lands on the tone or a harmonic at {_hz(alias)}",
                                             channel=ch, notes=tuple(notes)))
                    continue
                a = _line_amp(part, ch, alias)
                if a is None:
                    half = PRODUCT_HALF_HZ
                    p = _bsum(part, ch, alias - half, alias + half,
                              n=_note_block(blocks, name, ch, _block_for(part, ch, 2 * half)))
                    floor = _neighbour_noise(part, ch, alias, half)
                else:
                    p, floor = 0.5 * a * a, _line_floor_v2(part, ch, alias)
                p0 = 0.5 * tone.amp_v ** 2
                v, b = _seen_or_bound(p, floor, p0)
                if b:
                    notes.append("under the noise there: a bound")
                res.readings.append(_value(k, lab, v, "dBc", ch, reason="nothing read there", bound=b, notes=notes))
                xs.append(alias)
                ys.append(v)
            res.readings.append(Reading(key=f"foldCandidates:{name}", label=f"Harmonics that may fold, {name}",
                                        value=float(count), unit="", channel=ch, notes=(
                                            f"harmonics 2 to {HARMONICS_MAX} of {_hz(f0)} above half the folding rate "
                                            f"landing from {_hz(LOW_HZ)} to the reach", fwords, NOT_BEYOND)))
            if xs:
                res.series.append(Series(key=f"fold:{name}:{ch}", label="Where harmonics may fold (candidates)",
                                         view="spectrum", x=xs, y=ys, x_unit="Hz", y_unit="dBc", channel=ch,
                                         kind="points", role="reference"))
    res.record = _record(inp, dict(parts), foldingRate=fold_set or "the DAC's rate", remainderBlocks=blocks)
    res.summary = "Where harmonics fold: " + "; ".join(
        f"{r.label.split(', ')[-1]} {r.words()} ({r.channel})" for r in res.readings
        if r.key.startswith("foldCandidates")) + "."
    return res


def _neighbour_noise(part: Part, ch: str, f: float, half: float) -> float:
    """The noise power a band of 2 half round f would hold, from the remainder's density beside it (2 half to 4 half
    either side; the program's own)."""
    tot, width = 0.0, 0.0
    for lo, hi in ((f - 4 * half, f - 2 * half), (f + 2 * half, f + 4 * half)):
        lo, hi = max(LOW_HZ, lo), min(hi, 0.5 * _fs(part))
        if hi > lo:
            _, r = _bparts(part, ch, lo, hi, n=_block_for(part, ch, 2 * half))
            tot += r
            width += hi - lo
    return tot / width * 2 * half if width > 0 else 0.0


# ---------------------------------------------------------------------------------------------------------------------
# X16: other tone pairs [design 10.2 X16; AES17 6.3.5; Dunn AN-5 pp. 122-123]
# ---------------------------------------------------------------------------------------------------------------------

def _products(f1: float, f2: float, top: float) -> List[Tuple[int, int, int, float]]:
    """(order, m, n, Hz) of m f1 + n f2, m and n not zero, |m| + |n| from 2 to PAIR_ORDER_MAX, above 0 and below top,
    each frequency once (the lowest order kept): the orders of [Dunn AN-5 p. 122]'s table, carried to the fourth."""
    out, seen = [], set()
    for o in range(2, PAIR_ORDER_MAX + 1):
        for m in range(-(o - 1), o):
            if m == 0:
                continue
            for n in (o - abs(m), -(o - abs(m))):
                f = m * f1 + n * f2
                if not 0 < f < top:
                    continue
                key = round(f, 3)
                if key in seen:
                    continue
                seen.add(key)
                out.append((o, m, n, f))
    return out


def _product_words(m: int, n: int) -> str:
    def term(c: int, name: str) -> str:
        return name if abs(c) == 1 else f"{abs(c)}{name}"
    a, b = term(m, "f1"), term(n, "f2")
    if m > 0 and n > 0:
        return f"{a} + {b}"
    if m > 0:
        return f"{a} − {b}"
    return f"{b} − {a}"


def x16_pairs(inp: MeasInput) -> Result:
    """[design 10.2 X16] on every pair:<name> part: each product m f1 + n f2 to the fourth order within the reach, read
    as the power summed round its line (PRODUCT_HALF_HZ either side, never past PRODUCT_SPACING_SHARE of the way to the
    nearest other line), in dB re the higher-frequency tone; a "<" bound where it does not stand over the noise beside
    it. pairProducts:<pair> sums those seen; when none is seen it is a "<" bound at the RMS sum of the products' own
    bounds. A product on an image of a tone is a dash and left out of both ([design 8.3]; [design errata E15]: design
    10.2 X16 sums every listed product; the errata leave out those on a tone's image and name them). For 18 + 20 kHz the
    fourth-order product at 4 kHz is in band and outside AES17's sum [AES17 6.3.5]: shown. IEC 60268-2's
    difference-frequency figure (the second-order product over the arithmetic sum of the two tones) is a named variant,
    as [Dunn AN-5 p. 123] defines it (IEC 60268-2 itself has no key in the program's list)."""
    res = Result(procedure="spectra.x16_pairs")
    parts = inp.parts_like("pair:")
    if not parts:
        res.readings = _absent("pairProducts", "Tone pairs: products", "dB")
        res.summary = f"Other tone pairs: {NOT_MEASURED}."
        return res
    coincident: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}    # products on a tone's image, left out
    blocks: Dict[str, Dict[str, List[int]]] = {}
    for name, part in parts.items():
        pname = name.split(":", 1)[1]
        for ch in _channels(part):
            tones = sorted(_tones_sent(part, ch), key=lambda ln: ln.freq)
            kt = f"pairProducts:{pname}"
            why = _why(part)
            if why or len(tones) < 2:
                res.readings.append(dash(kt, f"Products of the pair {pname}", "dB",
                                         why or "the pair's two tones are not in the signal", channel=ch))
                continue
            f1, f2 = float(tones[0].freq), float(tones[-1].freq)
            a1, a2 = _line_amp(part, ch, f1), _line_amp(part, ch, f2)
            if not a1 or not a2:
                res.readings.append(dash(kt, f"Products of the pair {pname}", "dB", "a tone was not found",
                                         channel=ch))
                continue
            ref = 0.5 * a2 * a2
            reach = _reach(part)
            rate = float(part.spec.rate)
            prods = _products(f1, f2, reach)
            # [design 8.3]: the tones' own images (j rate +- f1, f2) are the filter's, not products: a product on one
            # can't be told from it (2 x 48 kHz - 18 kHz is 1f1 + 3f2 of the 18 + 20 kHz pair), and one beside it is
            # read clear. [design errata E15]: design 10.2 X16 sums every listed product; the errata leave out those
            # on a tone's image and name them
            images = _tone_images((f1, f2), rate, reach + PRODUCT_HALF_HZ)
            tol = _resolution_hz(part, ch)
            others = [f1, f2] + [h * f for f in (f1, f2) for h in range(2, HARMONICS_MAX + 1) if h * f < reach] + \
                     [p[3] for p in prods] + [im[0] for im in images]
            total, xs, ys, ks, left_out = 0.0, [], [], [], []
            bounds, n_bounds = 0.0, 0            # the products under the noise: each one's own bound, as power
            for o, m, n, f in prods:
                if any(abs(f - h * t) < 1e-6 for t in (f1, f2) for h in range(1, HARMONICS_MAX + 1)):
                    continue
                k = f"pairProduct:{pname}:{m}f1{n:+d}f2"      # by its terms: the tones may have moved [design 5.1]
                lab = f"Product {_product_words(m, n)} at {_hz(f)}, order {o}, pair {pname}"
                im = _image_at(f, images, tol)
                if im is not None:
                    res.readings.append(dash(k, lab, "dB", _image_words(im, rate), channel=ch, notes=(
                        f"order {o}", "left out of the products' sum", NOT_BEYOND)))
                    left_out.append({"product": _product_words(m, n), "hz": f, "imageOf": im[3], "j": im[1],
                                     "sign": im[2]})
                    continue
                gap = min((abs(f - g) for g in others if abs(f - g) > tol), default=math.inf)
                half = min(PRODUCT_HALF_HZ, PRODUCT_SPACING_SHARE * gap)
                if f - half < LOW_HZ:
                    continue
                nb = _note_block(blocks, name, ch, _block_for(part, ch, 2 * half))
                p = _bsum(part, ch, f - half, f + half, n=nb)
                floor = _neighbour_noise(part, ch, f, half)
                notes = [f"the power within ±{_W.num(half, 'Hz')} of its line", f"dB re the {_hz(f2)} tone",
                         f"order {o}", NOT_BEYOND]
                if o == 4 and abs(f - (2 * f2 - 2 * f1)) < 1e-6 and f <= _T.UPPER_BAND_EDGE_HZ:
                    notes.append("fourth order: in band and outside AES17's difference-frequency sum (6.3.5)")
                v, b = _seen_or_bound(p, floor, ref)
                if b is None:
                    total += p
                else:
                    notes.append("not over the noise beside it: a bound")
                    # the same power _seen_or_bound bounds it at, so the pair's bound is the sum of these bounds
                    bounds += max(p, floor * 10.0 ** (LINE_SEEN_OVER_NOISE_DB / 10.0))
                    n_bounds += 1
                res.readings.append(_value(k, lab, v, "dB", ch, reason="nothing read round the line", bound=b,
                                           notes=notes))
                xs.append(f)
                ys.append(v)
                ks.append(k)
            snotes = [f"products to order {PAIR_ORDER_MAX} within {_khz(reach)}", f"dB re the {_hz(f2)} tone"]
            if left_out:
                snotes.append("left out, each on an image of a tone: " + ", ".join(
                    f"{x['product']} at {_khz(x['hz'])}" for x in left_out))
            coincident.setdefault(pname, {})[ch] = left_out
            if total > 0 or not bounds > 0:
                res.readings.append(_value(kt, f"Products of the pair {pname}, those seen summed", _db10(total / ref),
                                           "dB", ch, reason="no product was read round its line" + (
                                               " (those on an image of a tone left out)" if left_out else ""),
                                           notes=snotes + [NOT_BEYOND]))
            else:
                # [design 11.2]: none stood over the noise, so the pair's figure is a bound, never a figure or a dash:
                # the RMS sum of the products' own bounds (those on a tone's image left out, as from a figure)
                res.readings.append(_value(kt, f"Products of the pair {pname}, none over the noise", _db10(bounds / ref),
                                           "dB", ch, reason="no product was read round its line", bound="<",
                                           notes=snotes + [f"no product stood over the noise beside it: a bound at "
                                                           f"the RMS sum of the {n_bounds} products' own bounds",
                                                           NOT_BEYOND]))
            # IEC 60268-2's difference-frequency figure: the second-order product over the arithmetic sum of the tones
            # [Dunn AN-5 p. 123]
            fd = f2 - f1
            ki, li = f"iecDiffFreq:{pname}", f"Difference-frequency distortion as IEC 60268-2 defines it, pair {pname}"
            fd_image = _image_at(fd, images, tol)
            if fd_image is not None:
                res.readings.append(dash(ki, li, "dB", _image_words(fd_image, rate), channel=ch))
            elif fd >= LOW_HZ:
                gap = min(abs(fd - g) for g in others if abs(fd - g) > 1e-6)
                half = min(PRODUCT_HALF_HZ, PRODUCT_SPACING_SHARE * gap)
                p = _bsum(part, ch, fd - half, fd + half,
                          n=_note_block(blocks, name, ch, _block_for(part, ch, 2 * half)))
                floor = _neighbour_noise(part, ch, fd, half)
                inotes = [f"the second-order product at {_hz(fd)} over the arithmetic sum of the two tones' amplitudes",
                          "a named variant [Dunn pp.121-123]", NOT_BEYOND]
                if _seen(p, floor):
                    res.readings.append(_value(ki, li, _db20(math.sqrt(2.0 * p) / (a1 + a2)), "dB", ch,
                                               reason="none", notes=inotes))
                else:
                    pb = floor * 10.0 ** (LINE_SEEN_OVER_NOISE_DB / 10.0)
                    res.readings.append(_value(ki, li, _db20(math.sqrt(2.0 * max(p, pb)) / (a1 + a2)), "dB", ch,
                                               reason="none", bound="<", notes=inotes + ["under the noise: a bound"]))
            else:
                res.readings.append(dash(ki, li, "dB", "the difference frequency is under 20 Hz", channel=ch))
            if xs:
                res.series.append(_A17.linked(Series(key=f"pair:{pname}:{ch}", label=f"Products of the pair {pname}",
                                                     view="imd", x=xs, y=ys, x_unit="Hz", y_unit="dB", channel=ch,
                                                     kind="stem"), ks))
    res.record = _record(inp, dict(parts), productHalfHz=PRODUCT_HALF_HZ, orderMax=PAIR_ORDER_MAX,
                         onImages=coincident, remainderBlocks=blocks)
    res.summary = "Other tone pairs: " + ", ".join(
        f"{r.key.split(':')[1]} {r.words()} ({r.channel})" for r in res.readings if r.key.startswith("pairProducts:")
    ) + "."
    return res


# ---------------------------------------------------------------------------------------------------------------------
# Three-tone (0.50.0): the analogue Intermodulation page's three-tone reading, on a DAC's part
# ---------------------------------------------------------------------------------------------------------------------

THREE_PART = "threetone"                   # app.dacsource.THREE_PART
# the readings, by key: the four totals (app.imd.THREE_TOTALS, in dB against the reference), then each tone's level;
# the names are the analogue page's
THREE_TOTAL_KEYS = (("threeImd", "imd", "Three-tone IMD"), ("threeD2", "d2", "Second-order IMD"),
                    ("threeD3", "d3", "Third-order IMD"), ("threeBeat", "beat", "Triple beat"))
THREE_TONE_KEYS = (("threeTone1", "tone1", "Lower tone"), ("threeTone2", "tone2", "Middle tone"),
                   ("threeTone3", "tone3", "Upper tone"))
THREE_NOT_IN_SET = ("not in these test files, which were written before Three-tone was added: write the test files "
                    "again to measure it")


THREE_OTHER_WORDS = ("the test files played hold other Three-tone frequencies, {played}, than the setting, {asked}: write "
                     "the test files again, or set Three-tone frequencies back to {played}")
THREE_NOT_FOUND = "the three tones were not found in the capture"
THREE_STAND_DB = 30.0           # a tone stands this far over its channel's median bin to count as heard (_three_heard)
THREE_NEAR_BINS = 2             # ... at its bin as the run's clock puts it, or this many bins beside it (a Hann lobe)


def _three_heard(part: Part) -> Tuple[str, Optional[Tuple[str, str]]]:
    """Which set of dac.signals.THREE_TONES the capture holds: ("other", (the set played, the set asked), by the words the
    setting gives them) where on at least one channel all three tones of another set stand out and the setting's three
    do not (test files written under another Three-tone frequencies, played after the setting changed); else ("unsure",
    None) where on a channel both sets stand out, ("neither", None) where on no channel the setting's three stand out
    (the plain result for both: a tone not found, nothing read against tones that may not be the ones played); else
    ("asked", None): the reading goes on, and says per channel where a tone was not found. Read channel by channel on the raw capture (channels of opposite polarity never cancel), by a Hann spectrum
    of the whole record: a tone stands out where a bin within THREE_NEAR_BINS of where the run's clock puts it (the part's
    grid fit; with none, anywhere over the clock offset the run looks for its lines over, dac.clock.fit.OFFSET_SEARCH_PPM)
    stands THREE_STAND_DB over the median bin of the band."""
    from dac.clock.fit import OFFSET_SEARCH_PPM
    from dac.signals import THREE_TONES
    asked = tuple(float(part.spec.p(k, d)) for k, d in zip(("f1", "f2", "f3"), next(iter(THREE_TONES.values()))))
    others = [(name, hz) for name, hz in THREE_TONES.items() if not all(abs(a - b) < 1.0 for a, b in zip(hz, asked))]
    fs = float(part.capture.fs)
    ratio = float(part.grid.fit.a[1]) if part.grid is not None else None     # capture hertz per hertz of the DAC's clock
    spread = 0.0 if ratio is not None else OFFSET_SEARCH_PPM * 1e-6

    def name_of(hz: Sequence[float]) -> str:
        return next((k for k, v in THREE_TONES.items() if all(abs(a - b) < 1.0 for a, b in zip(v, hz))),
                    ", ".join(f"{f / 1000:.5g}" for f in hz[:2]) + f" and {hz[2] / 1000:.5g} kHz")
    unsure = heard = False
    for ch in _channels(part):
        x = np.asarray(part.capture.left if ch == "L" else part.capture.right, dtype=float)
        if len(x) < 4096 or not np.any(x):
            continue
        pw = np.abs(np.fft.rfft((x - x.mean()) * np.hanning(len(x)))) ** 2
        bin_hz = fs / len(x)
        band = pw[int(100.0 / bin_hz):int(0.45 * fs / bin_hz)]
        floor = float(np.median(band)) if len(band) else 0.0
        if not floor > 0:
            continue

        def stands(f: float) -> bool:
            at = f * (ratio if ratio is not None else 1.0)
            lo = max(1, int(math.floor(at * (1.0 - spread) / bin_hz)) - THREE_NEAR_BINS)
            hi = min(len(pw) - 2, int(math.ceil(at * (1.0 + spread) / bin_hz)) + THREE_NEAR_BINS)
            if hi < lo:
                return False
            k = lo + int(np.argmax(pw[lo:hi + 1]))
            # a line of its own: a peak over its neighbours, never the skirt of a louder line beside the stretch
            return (lo < k < hi or pw[k] >= max(pw[k - 1], pw[k + 1])) and \
                float(pw[k]) > floor * 10.0 ** (THREE_STAND_DB / 10.0)
        mine = all(stands(f) for f in asked)
        heard = heard or mine
        for name, hz in others:
            if all(stands(f) for f in hz):
                if not mine:
                    return "other", (name, name_of(asked))
                unsure = True
    return ("unsure" if unsure else "asked" if heard else "neither"), None


def _app_imd():
    """app.imd, the analogue page's own three-tone code, loaded through app.engine as the program loads it."""
    from app import engine as _AE  # noqa: F401  (app.imd's own imports run through it)
    from app import imd as _IMD
    return _IMD


def _three_image_words(im: Tuple[float, int, int, float], hz: Sequence[float], rate: float) -> str:
    f, j, sgn, t = im
    THREE_TONE_NAMES = _app_imd().THREE_TONE_NAMES
    i = min(range(len(hz)), key=lambda k: abs(float(hz[k]) - t))
    def k4(x: float) -> str:                 # (four figures: 19.95 kHz, never 19.9)
        return f"{float(x) / 1000:.4g} kHz"
    return (f"on an image of {THREE_TONE_NAMES[i]} ({'' if j == 1 else f'{j} × '}{k4(rate)} {'−' if sgn < 0 else '+'} "
            f"{k4(t)} = {k4(f)})")


def three_tone(inp: MeasInput) -> Result:
    """Three equal tones (part "threetone", 0.50.0), read by the analogue Intermodulation page's own code
    (app.imd.analyse_three_block, its products from app.imd.three_products): every product of orders 2 and 3 a row,
    each screened as there (on a tone, on a tone's harmonic, on another product, outside the band; on a mains multiple
    read, counted and marked), and the four totals ("Three-tone IMD", "Second-order IMD", "Third-order IMD", "Triple
    beat"), each the power sum of its products seen, in dB against the three tones' RMS sum as measured. On the DAC's
    grid, a whole number of the signal's periods [design 8.2], so every tone and product lies on a bin of the one
    record read; the band is the capture's reach (0.45 of its rate, [design 2.3]); a product on an image of a tone
    [design 8.3] is marked "image" and left out, as the pairs leave out theirs [design errata E15]. Each tone's level in
    dBFS against the full scale the run fitted by (capture meta fitFullScaleV), else in dBV. With no products seen a
    total is a "<" bound at its products' detection thresholds summed [design 11.2]. The method is the program's own,
    one code for both kinds of project."""
    _IMD = _app_imd()
    res = Result(procedure="spectra.three_tone")
    part = inp.parts.get(THREE_PART)
    names = [str(x.get("name")) for x in (inp.record.get("notInSet") or []) if isinstance(x, dict)]
    if part is None:
        why = THREE_NOT_IN_SET if THREE_PART in names else NOT_MEASURED
        for key, _k, label in THREE_TOTAL_KEYS:
            res.readings += _absent(key, label, "dB", why)
        res.record = {"three": None, "absent": why}
        res.summary = f"Three-tone: {why}."
        return res
    heard, played = ("asked", None) if part.capture.overloaded else _three_heard(part)
    if heard in ("unsure", "neither"):
        # (both sets stand out on a channel, or the setting's on none: the plain result, a tone not found, nothing read
        # against tones that may not be the ones played and no frequency given as played)
        for keys, unit in ((THREE_TOTAL_KEYS, "dB"), (THREE_TONE_KEYS, "dBV")):
            for key, _k, label in keys:
                res.readings += _absent(key, label, unit, "a tone was not found", _channels(part))
        res.record = _record(inp, {THREE_PART: part}, three=None, absent=THREE_NOT_FOUND)
        res.summary = f"Three-tone: {THREE_NOT_FOUND}."
        return res
    if played is not None:
        # (test files written under the other Three-tone frequencies, played after the setting changed: nothing of
        # them is read against tones that were not played, and no frequency of the setting is given as played)
        why = THREE_OTHER_WORDS.format(played=played[0], asked=played[1])
        for key, _k, label in THREE_TOTAL_KEYS:
            res.readings += _absent(key, label, "dB", why, _channels(part))
        res.record = _record(inp, {THREE_PART: part}, three=None, absent=why, playedOther=played[0])
        res.summary = f"Three-tone: {why}."
        return res
    mains = float((inp.settings or {}).get("mainsHz") or 0.0)
    rate = float(part.spec.rate)
    chans: Dict[str, Any] = {}
    fsv: Dict[str, Optional[float]] = {}
    hz: List[float] = []
    reach = 0.0
    hits: List[Dict[str, Any]] = []
    # one full scale for every level of the part: the one the run fitted by (capture meta fitFullScaleV), the tones in
    # dBFS against it only where it is known on every channel played, else every level in dBV, as measured (the window's
    # cards, markers and spectrum take the same, app.present_pages, app.dacdisplay)
    meta = part.capture.meta or {}
    for ch in _channels(part):
        f = meta.get("fitFullScaleV")
        f = f.get(ch) if isinstance(f, dict) else f
        fsv[ch] = (float(f) if isinstance(f, (int, float)) and not isinstance(f, bool) and math.isfinite(f) and f > 0
                   else None)
    if not all(fsv.values()):
        fsv = {ch: None for ch in fsv}
    for ch in _channels(part):
        why = _why(part)
        tones = sorted(_tones_sent(part, ch), key=lambda ln: ln.freq)
        if why or len(tones) != 3:
            why = why or "the three tones are not in the signal"
            for key, _k, label in THREE_TOTAL_KEYS + THREE_TONE_KEYS:
                res.readings.append(dash(key, label, "dB" if key in dict((k[0], 1) for k in THREE_TOTAL_KEYS) else "dBV",
                                         why, channel=ch))
            continue
        hz = [float(t.freq) for t in tones]
        amps = [float(t.amp) for t in tones]
        rel = [a / amps[0] for a in amps]
        reach = _reach(part)
        fs = _fs(part)
        x = np.asarray(part.grid.left if ch == "L" else part.grid.right, dtype=float)
        # the tones' images to the band's top and the screen's clearance past it, as x16_pairs lists them to its top and
        # its products' half width: an image just past the top still covers a product just under it
        clear = (_IMD.CLEAR_BINS - 0.5) * fs / len(x)
        images = [(im[0], _three_image_words(im, hz, rate)) for im in _tone_images(hz, rate, reach + clear)]
        # family: the products are tested on every channel played, so each product's threshold is set for that many
        # trials, as the analogue page sets it for a run at one level (app.imd.analyse: steps times channels)
        got = _IMD.analyse_three_block(x, fs, hz, rel, {"max_order": 3, "ref": "rms", "mains": mains,
                                                        "family": len(_channels(part)), "band_hz": reach,
                                                        "images": images})
        chans[ch] = got
        hits += [p for p in got["products"] if p.get("on") is None and p.get("mains")]
        notes = ["dB re the three tones, their RMS sum as measured", "every product added as a power",
                 f"products of orders 2 and 3 within {_khz(reach)}", NOT_BEYOND]
        for key, k, label in THREE_TOTAL_KEYS:
            t = got["totals"][k]
            if got.get("noSignal"):
                res.readings.append(dash(key, label, "dB", "a tone was not found", channel=ch))
            elif not t.get("productsRead"):
                res.readings.append(dash(key, label, "dB", "no product of it can be read alone", channel=ch))
            elif t.get("imd") is not None:
                under = (f"{int(t['productsRead']) - int(t['productsSeen'])} of {int(t['productsRead'])} products under "
                         f"the noise")
                more = [] if t.get("imdMax") is None else [
                    f"{under}: {_W.db(float(t['imdMax']), 'dB')} with each at its threshold"]
                r = _value(key, label, float(t["imd"]), "dB", ch, reason="nothing read", notes=notes + more)
                if t.get("imdMax") is not None and float(t["imdMax"]) - float(t["imd"]) >= 0.5:
                    # (as the analogue page shows it: where the products under the noise could add 0.5 dB or more,
                    # the total lies between what was seen and that with each of them at its threshold; a rule grades
                    # the upper end, app.dacviews.graded_raw)
                    r = dataclasses.replace(r, interval=(float(t["imd"]), float(t["imdMax"])),
                                            standing=Standing("interval", None, None, f"{under}: the total lies between "
                                                              "what was seen and that with each at its threshold"))
                res.readings.append(r)
            else:
                res.readings.append(_value(key, label, t.get("bound"), "dB", ch, reason="no product was read",
                                           bound="<", notes=notes + ["no product stood over the noise: a bound at its "
                                                                     "products' detection thresholds summed"]))
        for key, k, label in THREE_TONE_KEYS:
            v = got.get(k)
            if v is None:
                res.readings.append(dash(key, label, "dBV", "the tone was not found", channel=ch))
            elif fsv[ch]:
                res.readings.append(_value(key, label, float(v) - 20.0 * math.log10(fsv[ch]), "dBFS", ch,
                                           reason="none", notes=(f"{_hz(hz[int(k[-1]) - 1])} as played",
                                                                 f"{_W.db(float(v), 'dBV')} at the output")))
            else:
                res.readings.append(_value(key, label, float(v), "dBV", ch, reason="none",
                                           notes=(f"{_hz(hz[int(k[-1]) - 1])} as played",
                                                  "the DAC's full scale not known in this run: in dBV")))
        xs = [float(p["hz"]) for p in got["products"] if p.get("dbc") is not None]
        ys = [float(p["dbc"]) for p in got["products"] if p.get("dbc") is not None]
        if xs:
            # (a view of its own, the three tones' spectrum: the pairs' view, Products, pair by pair, holds the pairs alone)
            res.series.append(Series(key=f"{THREE_PART}:{ch}", label="Products of the three tones", view="three", x=xs,
                                     y=ys, x_unit="Hz", y_unit="dB", channel=ch, kind="stem"))
    if not chans or all(c.get("noSignal") for c in chans.values()):
        # (no channel read, or no tone found on any: no frequency of the setting is given as played, and the card says
        # why)
        why = next((str(r.reason) for r in res.readings if r.key == "threeImd" and r.reason), THREE_NOT_FOUND)
        res.record = _record(inp, {THREE_PART: part}, three=None,
                             absent=THREE_NOT_FOUND if why == "a tone was not found" else why)
        res.series = []
        res.summary = f"Three-tone: {res.record['absent']}."
        return res
    seen = {}
    for p in hits:
        seen.setdefault(p["name"], p)
    res.record = _record(inp, {THREE_PART: part}, three={
        "hz": hz, "relDb": [0.0, 0.0, 0.0], "levelDbfs": _level_dbfs(part), "reference": _IMD.three_ref_text("rms", [1.0, 1.0, 1.0]),
        "maxOrder": 3, "bandHz": reach, "mainsHz": mains or None, "fullScaleV": fsv, "channels": chans,
        "summing": "every product added as a power"},
        mainsProducts=list(seen.values()), mainsWords=_IMD.three_mains_words(list(seen.values()), mains, "the page marks")
        if seen else None)
    res.summary = "Three-tone: " + ", ".join(f"{r.words()} ({r.channel})" for r in res.readings
                                              if r.key == "threeImd") + "."
    return res


# ---------------------------------------------------------------------------------------------------------------------
# X17: multitone and noise power ratio [design 10.2 X17; AES17 A.3]
# ---------------------------------------------------------------------------------------------------------------------

def x17_multitone(inp: MeasInput) -> Result:
    """[design 10.2 X17]: the residue between a multitone's tones (part multitone): the remainder from 20 Hz to the
    band-edge with the guard round every listed line taken out, re the tones' total (as [AES17 A.3.6]'s TD+N ratio sums
    every bin but the tones', here with the guard of [design 7.3] and re the tones' total, not all bins); the worst gap
    between adjacent tones, its power re one tone. The notch depth of notched noise (a part named noise:notched...):
    the output's density in the signal's notch against its density in the noise either side (the design's, after
    Audio Science Review, which has no key)."""
    res = Result(procedure="spectra.x17_multitone")
    edge = _edge(inp)
    used: Dict[str, Part] = {}
    if inp.has("multitone"):
        part = inp.part("multitone")
        used["multitone"] = part
        for ch in _channels(part):
            tones = sorted(float(ln.freq) for ln in _tones_sent(part, ch))
            try:
                why = _why(part)
                if why:
                    raise _Dash(why)
                if len(tones) < 3:
                    raise _Dash("the multitone's tones are not in the signal")
            except _Dash as e:
                res.readings += [dash(k, lab, "dB", e.reason, channel=ch) for k, lab in (
                    ("multitoneResidue", "Multitone: the residue between the tones"),
                    ("multitoneGapWorst", "Multitone: the worst gap"))]
                continue
            hi = min(edge, _reach(part))
            listed = sorted(float(lf.line.freq) for lf in part.split.lines.get(ch, []))
            p_tones = sum(0.5 * a * a for a in (_line_amp(part, ch, f) or 0.0 for f in tones))
            sp = _rem_spec(part, ch)
            w = _band_less_guards(sp, LOW_HZ, hi, listed)
            resid = float(np.sum(w * sp.pwr))
            notes = [f"band {_hz(LOW_HZ)} to {_hz(hi)}", f"±{_W.num(GUARD_HZ, 'Hz')} round every line taken out",
                     "the remainder (everything but the fitted lines), detector RMS",
                     f"dB re the {len(tones)} tones' total", NOT_BEYOND]
            res.readings.append(_value("multitoneResidue", "Multitone: the residue between the tones",
                                       _db10(resid / p_tones) if p_tones > 0 else None, "dB", ch,
                                       reason="no residue was read", notes=notes))
            gaps = []
            for a, b in zip(tones, tones[1:]):
                lo, top = a + GUARD_HZ, min(b - GUARD_HZ, hi)
                if top <= lo or a < LOW_HZ:
                    continue
                g = _band_less_guards(sp, lo, top, listed)
                gaps.append(((a + b) / 2.0, float(np.sum(g * sp.pwr)), lo, top))
            if gaps and p_tones > 0:
                one = p_tones / len(tones)
                worst = max(gaps, key=lambda x: x[1])
                res.readings.append(_value("multitoneGapWorst", "Multitone: the worst gap between two tones",
                                           _db10(worst[1] / one), "dB", ch, reason="no residue in the gaps", notes=[
                                               f"from {_hz(worst[2])} to {_hz(worst[3])}",
                                               "dB re one tone (the tones' mean)", NOT_BEYOND]))
                # no gap is a reading of its own (the worst is multitoneGapWorst's figure), so none is taken for one
                res.series.append(_A17.linked(Series(key=f"multitone:{ch}",
                                                     label="Residue in each gap between tones, re one tone",
                                                     view="mtdist", x=[g[0] for g in gaps],
                                                     y=[_db10(g[1] / one) for g in gaps], x_unit="Hz", y_unit="dB",
                                                     channel=ch, log_x=True), [None] * len(gaps)))
            else:
                res.readings.append(dash("multitoneGapWorst", "Multitone: the worst gap between two tones", "dB",
                                         "no gap between tones in the band", channel=ch))
    else:
        res.readings += _absent("multitoneResidue", "Multitone: the residue between the tones", "dB")
    notched = inp.parts_like(NOTCH_PART_PREFIX)
    if notched:
        for name, part in notched.items():
            used[name] = part
            for ch in _channels(part):
                try:
                    v, words = _notch_depth(part, ch)
                except _Dash as e:
                    res.readings.append(dash(f"notchDepth:{name}", "Notched noise: the notch depth", "dB", e.reason,
                                             channel=ch))
                    continue
                res.readings.append(_value(f"notchDepth:{name}", "Notched noise: the notch depth", v, "dB", ch,
                                           reason="none", notes=[words, "dB: the density beside the notch over the "
                                                                 "density in it, positive", NOT_BEYOND]))
    else:
        res.readings += _absent("notchDepth", "Notched noise: the notch depth", "dB", reason=(
            f"{NOT_MEASURED} (the signal library makes no notched noise yet)"))
    res.record = _record(inp, used)
    res.summary = _summary(res, "multitoneResidue", "Multitone residue")
    return res


def _notch_depth(part: Part, ch: str) -> Tuple[float, str]:
    """The notch in the signal as sent (the longest run of empty bins inside its noise band), and the output's power
    density there against its density in bands as wide either side (the program's own reading)."""
    why = _why(part)
    if why:
        raise _Dash(why)
    sent = _sent_period(part, ch)
    p = len(sent)
    rate = float(part.spec.rate)
    s = np.abs(np.fft.rfft(sent)) ** 2
    full = s > 1e-12 * float(np.max(s))
    idx = np.nonzero(full)[0]
    if idx.size < 3:
        raise _Dash("the signal has no noise band")
    lo_k, hi_k = int(idx[0]), int(idx[-1])
    best, run, start = (0, 0), 0, lo_k
    for k in range(lo_k, hi_k + 1):
        if not full[k]:
            if run == 0:
                start = k
            run += 1
            if run > best[1]:
                best = (start, run)
        else:
            run = 0
    if best[1] < 2:
        raise _Dash("the signal as sent has no notch")
    f_lo, f_hi = best[0] * rate / p, (best[0] + best[1] - 1) * rate / p
    width = f_hi - f_lo
    inside = _bsum(part, ch, f_lo, f_hi) / width
    beside, w = 0.0, 0.0
    for a, b in ((f_lo - width - rate / p, f_lo - rate / p), (f_hi + rate / p, f_hi + width + rate / p)):
        a, b = max(a, lo_k * rate / p), min(b, hi_k * rate / p)
        if b > a:
            beside += _bsum(part, ch, a, b)
            w += b - a
    if not (inside > 0 and w > 0):
        raise _Dash("nothing was read in or beside the notch")
    return 10.0 * math.log10((beside / w) / inside), f"the notch from {_hz(f_lo)} to {_hz(f_hi)}"


# ---------------------------------------------------------------------------------------------------------------------
# X25: compression and distortion against frequency at full scale [design 10.2 X25; Dunn AN-5 pp. 96-98]
# ---------------------------------------------------------------------------------------------------------------------

UNIT_RE_TOTAL = "dB re the total"     # X25's wide-band THD+N on its graphs: the residual over the total in its band


def x25_compression(inp: MeasInput) -> Result:
    """[design 10.2 X25; Dunn AN-5 pp. 96-98]: the 0 dBFS sweep (sweep0:<hz>) less the -20 dBFS sweep (sweep20:<hz>)
    plus 20 dB ([Dunn AN-5 p. 96]'s compression, (A + 20 dB) - B, turned to read negative for a shortfall, and against
    frequency as on [Dunn AN-5 p. 97]), taken exactly as the difference as sent: compression apart from the response
    (negative: the output falls short); THD+N of each 0 dBFS point in the wide band (20 Hz to the capture's reach, the
    tone's line and guard out); an image not yet attenuated (the rate less the tone) within IMAGE_MARK_DB of that
    residual is marked, since it reads as distortion near the top of the band [Dunn AN-5 p. 98], and the tone's other
    images in the band (the rate plus the tone and up) that weigh as much are named in the figure's notes."""
    res = Result(procedure="spectra.x25_compression")
    s0 = {_num_of(n, "sweep0:"): p for n, p in inp.parts_like("sweep0:").items() if _num_of(n, "sweep0:") is not None}
    s20 = {_num_of(n, "sweep20:"): p for n, p in inp.parts_like("sweep20:").items()
           if _num_of(n, "sweep20:") is not None}
    if not s0:
        res.readings = _absent("compression", "Compression at full scale against frequency", "dB")
        res.summary = f"Compression against frequency: {NOT_MEASURED}."
        return res
    used = {p.name: p for p in list(s0.values()) + list(s20.values())}
    marked: Dict[str, List[float]] = {}
    for ch in CHANNELS:
        xs, ys, tx, ty, mx, my, kxs, ktx = [], [], [], [], [], [], [], []
        worst = None
        for hz in sorted(s0):
            p0 = s0[hz]
            if ch not in _channels(p0):
                continue
            kc, lc = f"compression:{_k(hz)}", f"Compression at full scale, {_hz(hz)}"
            kt, lt = f"thdnWide0:{_k(hz)}", f"THD+N at full scale in the wide band, {_hz(hz)}"
            ki, li = f"image0:{_k(hz)}", f"Image of the full-scale tone at {_hz(hz)}"
            try:
                t0 = _tone(p0, ch)
            except _Dash as e:
                res.readings += [dash(k, lab, u, e.reason, channel=ch) for k, lab, u in
                                 ((kc, lc, "dB"), (kt, lt, "dB"), (ki, li, "dBc"))]
                continue
            f0 = float(t0.line.freq)
            p20 = s20.get(hz)
            try:
                if p20 is None:
                    raise _Dash("the −20 dBFS point at this frequency was not measured in this run")
                t20 = _tone(p20, ch)
            except _Dash as e:
                res.readings.append(dash(kc, lc, "dB", e.reason, channel=ch))
            else:
                sent = 20.0 * math.log10(float(t0.line.amp) / float(t20.line.amp))
                c = 20.0 * math.log10(t0.amp_v / t20.amp_v) - sent
                res.readings.append(_value(kc, lc, c, "dB", ch, reason="none", notes=[
                    _W.minus(f"the full-scale tone's line less the lower one's, less their difference as sent "
                             f"({_W.db(sent)}): the response cancels"), "dB: negative is compression", NOT_BEYOND]))
                xs.append(f0)
                ys.append(c)
                kxs.append(kc)
                if worst is None or c < worst[1]:
                    worst = (f0, c)
            reach = _reach(p0)
            try:
                resid, total, _ = _thdn_narrow(p0, ch, LOW_HZ, reach)
            except _Dash as e:
                res.readings.append(dash(kt, lt, "dB", e.reason, channel=ch))
                continue
            rate = float(p0.spec.rate)
            fi = rate - f0
            img = _line_fit(p0, ch, fi)
            notes = [f"band {_hz(LOW_HZ)} to {_khz(reach)}", "unweighted", "detector RMS",
                     f"the tone's line and ±{_W.num(GUARD_HZ, 'Hz')} out", "dB re the total through the same band",
                     NOT_BEYOND]
            if img is not None and LOW_HZ <= fi <= reach:
                pi = 0.5 * img.amp_v ** 2
                idb = _db20(img.amp_v / t0.amp_v)
                iv, ib = _seen_or_bound(pi, _bin_noise(p0, ch, fi), 0.5 * t0.amp_v ** 2)
                res.readings.append(_value(ki, li, iv, "dBc", ch, reason="nothing read there", bound=ib, notes=[
                    f"at {_hz(fi)}, the rate less the tone", "dBc re the tone", NOT_BEYOND]
                    + (["under the noise in its bin: a bound"] if ib else [])))
                if ib is None and resid > 0 and pi >= resid * 10.0 ** (-IMAGE_MARK_DB / 10.0):
                    notes.append(_W.minus(f"an image not yet attenuated ({_hz(fi)}, {_W.db(idb, 'dBc')}) is in "
                                          f"this figure: it reads as distortion near the top of the band"))
                    marked.setdefault(ch, []).append(f0)
                    mx.append(f0)
                    my.append(_db10(resid / total))
            elif not LOW_HZ <= fi <= reach:
                res.readings.append(dash(ki, li, "dBc", f"the image at {_khz(fi)} lies beyond the capture's reach, "
                                                       f"{_khz(reach)}", channel=ch))
            else:
                res.readings.append(dash(ki, li, "dBc", f"the image at {_khz(fi)} is not among the split's lines",
                                         channel=ch))
            # every other image in the wide band is named too (rate + f0 and up), as X3 and X9 name them
            notes += _image_notes(p0, ch, t0, LOW_HZ, reach, resid, skip=(fi,))
            v = _db10(resid / total)
            res.readings.append(_value(kt, lt, v, "dB", ch, reason="the residual is empty", notes=notes))
            tx.append(f0)
            ty.append(v)
            ktx.append(kt)
        if worst is not None:
            res.readings.append(_value("compression", "Compression at full scale, the largest shortfall", worst[1],
                                       "dB", ch, reason="none", notes=[f"at {_hz(worst[0])}",
                                                                       "dB: negative is compression", NOT_BEYOND]))
        else:
            res.readings.append(dash("compression", "Compression at full scale, the largest shortfall", "dB",
                                     "no frequency had both sweeps", channel=ch))
        if xs:
            res.series.append(_A17.linked(Series(key=f"compression:{ch}",
                                                 label="Compression at full scale against frequency",
                                                 view="compression", x=xs, y=ys, x_unit="Hz", y_unit="dB", channel=ch,
                                                 log_x=True), kxs))
        if tx:
            # the residual against the total through the band, not the compression's level against the -20 dBFS
            # tone's: an axis of its own [AES17 6.3.4; design errata E1]
            res.series.append(_A17.linked(Series(key=f"thdnWide0:{ch}", label="THD+N at full scale, wide band",
                                                 view="compression", x=tx, y=ty, x_unit="Hz", y_unit=UNIT_RE_TOTAL,
                                                 channel=ch, log_x=True), ktx))
        if mx:
            res.series.append(Series(key=f"thdnWide0:{ch}:images", label="An image not yet attenuated is in the figure",
                                     view="images", x=mx, y=my, x_unit="Hz", y_unit=UNIT_RE_TOTAL, channel=ch,
                                     kind="points",
                                     log_x=True, role="reference"))
    res.record = _record(inp, used, imagesMarked=marked)
    res.summary = _summary(res, "compression", "Compression at full scale, the largest shortfall")
    return res


PROCEDURES = ("x1_spectra", "x2_figures", "x3_variants", "x4_parts", "x5_linearity", "x9_wide", "x10_filter",
              "x11_impulse", "x12_peaks", "x13_folding", "x16_pairs", "x17_multitone", "x25_compression")
