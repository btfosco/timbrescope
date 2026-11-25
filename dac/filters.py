"""AES17's filters as functions of frequency: the weightings, the notch, the two pass masks, de-emphasis and the
third-octave grid [AES17 5.2.5 to 5.2.9, B.5.1; design 10.1, Decision 8, Decision 13]; de-emphasis [design 6.2].

Every response here is a POWER gain on an array of frequencies in hertz, applied to the bins of a spectrum by
dac.spectra.band_power: these filters are frequency-domain filters, sums of bins over bands fixed in hertz, so a
reading does not move with the FFT length [AES17 5.2.10, B.5.1]. Nothing here filters samples in time.

The weighting curves are the program's own (qa403.measure.weighting_gain), offered under AES17's names: "CCIR-RMS" is
the program's "ARM", the ITU-R BS.468-4 network [BS.468-4 §1, Fig. 1a, Table 1] normalised to 0 dB at 2 kHz, that
is 468 less 5.629 dB [AES17 5.2.7]. AES17 5.2.7 states the shift as 5.63 dB; 5.629 dB is the network's own response
at 2 kHz, which the clause's rounded figure stands for [design Appendix B]. Where AES17's text and its Table 1
disagree (at 6.3 kHz the network gives 6.588 dB against the table's 6.6 dB within 0.01 dB: 0.012 dB apart
[design errata E12]) the text governs, which is the network's own response; the table is that response rounded
[design Decision 13]. The A-weighting curve is IEC 61672-1's.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np

from dac import text as _W
from dac import thresholds as _T
from qa403 import measure as _M

# ---- the weightings [AES17 5.2.7; BS.468-4 §1; design Decision 13] --------------------------------------------------

WEIGHTINGS = ("none", "A", "468", "CCIR-RMS")
# AES17's names for the program's curves: the 468 network against 1 kHz [BS.468-4 Table 1], and the same network
# against 2 kHz (ARM), which is AES17's "CCIR-RMS" [AES17 5.2.7]
_PROGRAM_NAME = {"none": "none", "A": "A", "468": "468", "CCIR-RMS": "ARM"}


def weighting(name: str, f) -> np.ndarray:
    """The weighting `name` (one of WEIGHTINGS) at frequencies f, as a POWER gain (0 dB at 1 kHz for A and 468
    [BS.468-4 Table 1], at 2 kHz for CCIR-RMS [AES17 5.2.7]). None is taken as "none"."""
    key = "none" if name is None else str(name)
    if key not in _PROGRAM_NAME:
        raise ValueError(f"weighting {name!r}: choose one of {', '.join(WEIGHTINGS)}")
    return np.asarray(_M.weighting_gain(_PROGRAM_NAME[key], np.asarray(f, dtype=float)), dtype=float)


def weighting_db(name: str, f) -> np.ndarray:
    """The same in dB (10 log10 of the power gain)."""
    g = weighting(name, f)
    with np.errstate(divide="ignore"):
        return 10.0 * np.log10(g)


# ---- the notch [AES17 5.2.8; design Decision 8] -----------------------------------------------------------------------

NOTCH_SHAPES = ("second-order", "removed-bins")
NOTCH_Q_RANGE = (1.2, 3.0)      # [AES17 5.2.8]: Q, centre over the -3 dB width, at least 1.2 and at most 3


@dataclass(frozen=True)
class Notch:
    """The notch that takes the fundamental out of a THD+N or dynamic-range reading. AES17 fixes only its Q (1.2 to
    3), not its shape [AES17 5.2.8], and the shape changes the reading: a second-order notch of Q 1.41 takes 0.87 dB
    off a second harmonic, removed bins take nothing [design 10.1]. The standard's, as a second-order response of Q 3
    applied to the spectrum, is shown first; removed bins beside it [design Decision 8]. Every figure read through one
    prints both.

    shape "second-order": |H|^2 = (f^2 - f0^2)^2 / ((f^2 - f0^2)^2 + (f f0 / Q)^2), the textbook second-order
    band-stop response, whose -3 dB width is f0/Q exactly, which is AES17's definition of Q [AES17 5.2.8].
    shape "removed-bins": everything within width_hz / 2 of f0 removed, nothing else touched; width_hz None takes
    f0/Q, the second-order notch's own -3 dB width, so the two shapes of one Q are compared at the same width. On a
    spectrum, dac.spectra.band_power removes each bin by the share of its cell inside that band, so the width is fixed
    in hertz at any FFT length [AES17 B.5.1], and never narrower than the window's main lobe [AES17 B.3], or the
    fundamental's skirts would be read as noise: a narrower one is widened to the lobe (dac.spectra.notch_as_applied),
    and `widened_from_hz` then holds the width asked for, which describe() prints. The removed-bins shape and its
    widening are the program's own [design 10.1, Decision 8]."""
    f0: float
    q: float = _T.AES17_NOTCH_Q
    shape: str = "second-order"
    width_hz: Optional[float] = None
    widened_from_hz: Optional[float] = None

    def __post_init__(self):
        if not (self.f0 > 0 and math.isfinite(self.f0)):
            raise ValueError(f"notch f0 {self.f0!r}: a frequency above 0 Hz")
        if not (self.q > 0 and math.isfinite(self.q)):
            raise ValueError(f"notch Q {self.q!r}: a number above 0")
        if self.shape not in NOTCH_SHAPES:
            raise ValueError(f"notch shape {self.shape!r}: choose one of {', '.join(NOTCH_SHAPES)}")
        if self.width_hz is not None and not self.width_hz > 0:
            raise ValueError(f"notch width {self.width_hz!r}: a width above 0 Hz")

    @property
    def width(self) -> float:
        """The width in hertz: the -3 dB width f0/Q of the second-order shape, or the removed band."""
        if self.shape == "removed-bins" and self.width_hz is not None:
            return float(self.width_hz)
        return float(self.f0 / self.q)

    @property
    def q_applied(self) -> float:
        """The Q as applied: centre over width [AES17 5.2.8], f0 over the removed band for removed bins (a widened
        band has a lower Q than the one asked)."""
        return float(self.f0 / self.width)

    @property
    def in_aes17_range(self) -> bool:
        """Whether Q as applied lies in AES17's range, 1.2 to 3 [AES17 5.2.8]."""
        return NOTCH_Q_RANGE[0] - 1e-9 <= self.q_applied <= NOTCH_Q_RANGE[1] + 1e-9

    def describe(self) -> str:
        """The notch's Q and shape in words, as every AES17 THD+N and dynamic range figure prints them."""
        q = _W.sig(self.q)
        if self.shape == "second-order":
            return f"notch Q {q}, second-order"
        out = f"notch Q {q}, removed bins {_W.num(self.width, 'Hz')} wide"
        if self.widened_from_hz is not None:
            out += f" (widened from {_W.num(self.widened_from_hz, 'Hz')} to the window's main lobe"
            if not self.in_aes17_range:
                out += f": Q {_W.sig(self.q_applied)} as applied, outside 1.2 to 3 (AES17 5.2.8)"
            out += ")"
        return out


def notch_response(notch: Notch, f) -> np.ndarray:
    """The notch's POWER gain at frequencies f, each taken as a point. On a spectrum the removed-bins shape is applied
    by the share of each bin's cell (dac.spectra.band_power), not by this. The second-order shape is the driver's own
    response, qa403.measure.aes17_notch_gain, at this notch's Q: one formula for the analogue and the DAC readings
    [design Decision 8]."""
    f = np.asarray(f, dtype=float)
    if notch.shape == "removed-bins":
        return np.where(np.abs(f - notch.f0) <= notch.width / 2.0, 0.0, 1.0)
    return _M.aes17_notch_gain(f, notch.f0, notch.q)


def notch_db(notch: Notch, f) -> np.ndarray:
    g = notch_response(notch, f)
    with np.errstate(divide="ignore"):
        return 10.0 * np.log10(g)


# ---- the pass masks [AES17 5.2.5, 5.2.6] ------------------------------------------------------------------------------

LOWPASS_EDGE_HZ = _T.UPPER_BAND_EDGE_HZ   # [AES17 5.2.5, 4.3]: the upper band-edge; flat within ±0.1 dB to here
LOWPASS_LO_HZ = 20.0             # [AES17 5.2.5; design 10.1]: the low-pass is read as a sum of bins from 20 Hz, where
                                 # the clause's passband starts, so DC and sub-audio hum stay out
LOWPASS_FLAT_DB = 0.1            # [AES17 5.2.5]
LOWPASS_STOP_HZ = 24000.0        # [AES17 5.2.5]: 60 dB down above here (for a 20 kHz band-edge)
LOWPASS_STOP_DB = 60.0
HIGHPASS_LO_HZ = 26000.0         # [AES17 5.2.6]: flat within ±0.5 dB from here (for a 20 kHz band-edge) ...
HIGHPASS_HI_HZ = 200000.0        # ... to here
HIGHPASS_EDGE_SHARE = 1.3        # [AES17 5.2.6]: for another band-edge, flat from 1.3 times it
HIGHPASS_FLAT_DB = 0.5
HIGHPASS_STOP_HZ = 20000.0       # [AES17 5.2.6]: 40 dB down below here (to the band-edge, for another one)
HIGHPASS_STOP_DB = 40.0
CAPTURE_USABLE_SHARE = 0.45      # [design 10.1, 12.8]: a capture is read to 0.45 of its rate (86.4 kHz at 192 kHz,
                                 # 172.8 at 384), the program's own reading limit; a figure of the design, not AES17's


def highpass_lo(edge: float = LOWPASS_EDGE_HZ) -> float:
    """Where AES17's high-pass is flat from for an upper band-edge `edge` [AES17 5.2.6; design errata E10]: 26 kHz for
    20 kHz, 1.3 times the band-edge for any other one, below 20 kHz too (19.5 kHz for 15 kHz, 31.2 kHz for 24 kHz)."""
    e = float(edge)
    if not (e > 0 and math.isfinite(e)):
        raise ValueError(f"band-edge {edge!r}: a frequency above 0 Hz")
    if abs(e - LOWPASS_EDGE_HZ) <= 1e-6:
        return HIGHPASS_LO_HZ
    return HIGHPASS_EDGE_SHARE * e


def _band_mask(f, lo: float, hi: float) -> np.ndarray:
    """1 inside [lo, hi] and 0 outside. Given a dac.spectra.Spec, each bin's share of its cell inside the band
    (dac.spectra.bin_weights), so the band is fixed in hertz at any FFT length [AES17 B.5.1]; given bare frequencies,
    each taken as a point."""
    from dac import spectra as _S             # here, not at the top: dac.spectra imports this module
    if isinstance(f, _S.Spec):
        return _S.bin_weights(f, lo, hi)
    f = np.asarray(f, dtype=float)
    return np.where((f >= lo) & (f <= hi), 1.0, 0.0)


def lowpass_mask(f, edge: float = LOWPASS_EDGE_HZ, lo: float = LOWPASS_LO_HZ) -> np.ndarray:
    """AES17's low-pass [AES17 5.2.5] as a sum of bins: a power gain of 1 from `lo` (20 Hz) to `edge` and 0
    elsewhere: 20 Hz to 20 kHz at 192 kHz capture or more, so the analyzer's own anti-alias filter lies far above the
    band and nothing folds back into it [design 7.1, 10.1]. (The design cites AES17 A.2 for this; A.2 is about
    windowing and leakage, not aliasing, so it is not cited.) Pass a Spec for bins weighted by their share of the
    band, which sum(mask x pwr) makes the same as band_power(sp, lo, edge)."""
    return _band_mask(f, lo, edge)


def highpass_mask(f, lo: float = HIGHPASS_LO_HZ, hi: float = HIGHPASS_HI_HZ) -> np.ndarray:
    """AES17's high-pass [AES17 5.2.6] as a sum of bins: 1 from `lo` to `hi`, 0 elsewhere (a Spec: each bin's share,
    as lowpass_mask). A capture reaches only part of the standard's 26 to 200 kHz (highpass_top), which is printed as
    a departure (highpass_departures) [design 10.1]."""
    return _band_mask(f, lo, hi)


def highpass_top(fs: float, hi: float = HIGHPASS_HI_HZ) -> float:
    """How far the high-pass sum reaches at capture rate fs: 0.45 of the rate [design 10.1], never past the 200 kHz
    of [AES17 5.2.6]."""
    return float(min(hi, CAPTURE_USABLE_SHARE * fs))


def highpass_departures(fs: float, lo: Optional[float] = None, edge: float = LOWPASS_EDGE_HZ) -> List[str]:
    """The departures from AES17's high-pass [AES17 5.2.6; design 10.1] a high-pass sum at capture rate fs carries,
    in words; empty when it meets it.
    lo is where the sum starts (None: highpass_lo(edge), where [AES17 5.2.6] has it flat from for that band-edge); a sum
    starting above that leaves part of the clause's passband out."""
    out = []
    flat_from = highpass_lo(edge)
    lo = flat_from if lo is None else float(lo)
    top = highpass_top(fs)
    if top < HIGHPASS_HI_HZ:
        out.append(f"AES17 5.2.6: the high-pass reaches {_W.num(top / 1000.0, 'kHz')}")
    if lo > flat_from * (1.0 + 1e-9):
        out.append(f"AES17 5.2.6: the high-pass starts at {_W.num(lo / 1000.0, 'kHz')}")
    elif lo <= float(edge):
        out.append(f"AES17 5.2.6: the high-pass starts at {_W.num(lo / 1000.0, 'kHz')}, inside the band (the band-edge "
                   f"is {_W.num(float(edge) / 1000.0, 'kHz')})")
    return out


def lowpass_template_ok(f, gain) -> bool:
    """Whether a power-gain response meets AES17's low-pass template for a 20 kHz band-edge [AES17 5.2.5]: within
    ±0.1 dB from 20 Hz to 20 kHz and at least 60 dB down above 24 kHz (between, anything). The clause's template for
    another band-edge (stop band above the sampling frequency less the band-edge) is not judged here."""
    f = np.asarray(f, dtype=float)
    g = np.asarray(gain, dtype=float)
    with np.errstate(divide="ignore"):
        db = 10.0 * np.log10(g)
    flat = (f >= 20.0) & (f <= LOWPASS_EDGE_HZ)
    stop = f > LOWPASS_STOP_HZ
    return bool(np.all(np.abs(db[flat]) <= LOWPASS_FLAT_DB) and np.all(db[stop] <= -LOWPASS_STOP_DB))


def highpass_template_ok(f, gain, edge: float = LOWPASS_EDGE_HZ) -> bool:
    """Whether a power-gain response meets AES17's high-pass template for the upper band-edge `edge` [AES17 5.2.6]:
    within ±0.5 dB from 26 kHz (1.3 times another band-edge) to 200 kHz and at least 40 dB down from 20 Hz to the
    band-edge (below it, for 20 kHz). Frequencies the array doesn't reach are not judged: callers check highpass_top
    too."""
    f = np.asarray(f, dtype=float)
    g = np.asarray(gain, dtype=float)
    with np.errstate(divide="ignore"):
        db = 10.0 * np.log10(g)
    flat = (f >= highpass_lo(edge)) & (f <= HIGHPASS_HI_HZ)
    e = float(edge)
    stop = (f >= 20.0) & ((f < HIGHPASS_STOP_HZ) if abs(e - LOWPASS_EDGE_HZ) <= 1e-6 else (f <= e))
    return bool(np.all(np.abs(db[flat]) <= HIGHPASS_FLAT_DB) and np.all(db[stop] <= -HIGHPASS_STOP_DB))


# ---- de-emphasis [design 6.2] ------------------------------------------------------------------------------------------

# [design 6.2]: the 50/15 µs de-emphasis a player may leave on (a pole at 50 µs, a zero at 15). The time constants are
# the Compact Disc's emphasis (IEC 60908); AES17 asks only that any emphasis be set
# to the maker's recommended position and stated [AES17 4.4].
DEEMPHASIS_TAU_S = (50e-6, 15e-6)


def deemphasis_db(f, taus: Tuple[float, float] = DEEMPHASIS_TAU_S) -> np.ndarray:
    """The 50/15 µs de-emphasis response in dB at f: H(s) = (1 + s t2) / (1 + s t1), t1 = 50 µs, t2 = 15 µs, a
    first-order shelf. About 0.37 dB down at 1 kHz and 9.49 dB down at 20 kHz [design Appendix B]."""
    w = 2.0 * np.pi * np.asarray(f, dtype=float)
    t1, t2 = taus
    return 10.0 * np.log10((1.0 + (w * t2) ** 2) / (1.0 + (w * t1) ** 2))


def deemphasis_gain(f, taus: Tuple[float, float] = DEEMPHASIS_TAU_S) -> np.ndarray:
    """The same as a power gain."""
    return 10.0 ** (deemphasis_db(f, taus) / 10.0)


# ---- the third-octave grid [AES17 5.2.9; design 10.1] -----------------------------------------------------------------
# AES17's band-pass filter is to conform to IEC 61260-1 [AES17 5.2.9]. Only that standard's
# band grid is used here, as the design read it [design 10.1, 18], and no band here claims its class 1 or 2.

BAND_BASE10 = 10.0 ** 0.3       # IEC 61260-1:2014's octave ratio, base 10 (its default) [design 10.1]
BAND_BASE2 = 2.0


def thirds(lo: float, hi: float, base10: bool = True) -> List[Tuple[float, float, float]]:
    """Third-octave bands (centre, lower edge, upper edge) in hertz on IEC 61260-1's grid [design 10.1], centres
    1 kHz x G^(k/3) (G = 10^0.3, or 2 with base10 False), edges a sixth of an octave either side. A band is listed
    when its centre lies from `lo` to `hi`, a twelfth of an octave allowed either way so the nominal ends (20 Hz,
    20 kHz, 500 Hz) hold their bands (19.95 Hz, 19.95 kHz, 501 Hz) and never a neighbour's: that allowance is the
    program's own."""
    if not (lo > 0 and hi >= lo):
        raise ValueError(f"thirds({lo!r}, {hi!r}): need 0 < lo <= hi")
    g = BAND_BASE10 if base10 else BAND_BASE2
    slack = g ** (1.0 / 12.0)
    half = g ** (1.0 / 6.0)
    k0 = int(math.floor(3.0 * math.log(lo / slack / 1000.0) / math.log(g)))
    k1 = int(math.ceil(3.0 * math.log(hi * slack / 1000.0) / math.log(g)))
    out = []
    for k in range(k0, k1 + 1):
        fc = 1000.0 * g ** (k / 3.0)
        if lo / slack <= fc <= hi * slack:
            out.append((fc, fc / half, fc * half))
    return out
