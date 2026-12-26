"""The ratio and drift between the DAC's clock and the analyzer's [design 8.1], the offset as a reading [design 8.4],
block phases [design 7.3], pilots and alignment for signals with no strong tone [design 8.5].

The method is the program's own [design 8.1 to 8.5]: no publication describes it. It is built from textbook parts,
each named where it is used (an interpolated peak of a Hann spectrum, nonlinear least squares by Gauss-Newton with
the linear parameters projected out, least-squares sine fitting, cross-correlation by FFT). AES17 says only that a
capture on another clock is to be resampled at the stimulus rate before the FFT [AES17 A.3.3].

The model [design 8.1]. The DAC's time, in seconds of its nominal clock, at capture frame k is

    tau(k) = a0 + a1 (k / fs) + a2 (k / fs)^2

(dac.model.ClockFit), and every line the DAC plays arrives as A_i cos(2 pi f_i tau(k) + phi_i), f_i on the DAC's
nominal grid. One ratio and one drift term, nothing faster: a loop that followed the tone's phase would take the DAC's
own close-in behaviour away with the wander [design 8.1].

The fit. The coarse frequency of the highest-frequency strong line comes from a Hann spectrum with interpolation
between bins; its ratio to the nominal frequency starts the fit, so it converges from offsets of +-1000 ppm and more
(OFFSET_SEARCH_PPM). Then a nonlinear least-squares fit of the waveform, both channels together: the amplitudes and
phases enter linearly and are solved inside each step (variable projection, the textbook method of Golub and Pereyra
in Kaufman's form), and Gauss-Newton moves the ratio and the drift. The
normal equations are gathered in chunks of the record, so a long capture at 384 kHz never needs its whole design
matrix in memory.

Which lines [design 8.1]: "the highest-frequency strong component, or all components fitted jointly. Never the strongest
alone": in the 41 Hz with 7993 Hz pair the low tone is 12 dB stronger, and an error of one part at 41 Hz is 195 parts at
7993 Hz. joint=True moves the ratio by all strong lines together; plain least squares weights each by its power times
its frequency squared, which is the timing it carries, so the stronger low tone counts for little. joint=False moves it
by the highest-frequency strong line alone, the other strong lines still being fitted (and so taken out of the residual)
at the same clock. A line is strong when its predicted scatter between blocks [design 7.3] is at most
WEAK_TONE_SCATTER_S [design 8.5]: weaker tones are timed by the pilots.

Lines on other clocks [design 8.3]. "One ratio moves everything the DAC made. It does not move mains hum, noise at the
USB frame rates ... or the analyzer's own lines." Unwindowed, such a line a few bins from a timed one pulls its phase:
1 kHz at -100 dBV moves the offset read from a full-level 997 Hz tone by some 1e-3 ppm over a second, past the 1e-4 of
[design T3]. So the mains multiples and the USB frame rates (interference_hz) are fitted alongside as free lines on the
analyzer's clock, each with a slope in time as well (cos, sin, u cos, u sin), which takes in their own clock being off
by a little: about a tenth of a cycle over the record (1000.1 Hz over 1 s leaves 5e-5 ppm at -100 dBV; 1000.5 Hz, inside
what USB allows a host, still leaves some 1e-3 ppm). block_phases takes them off the record before the blocks are read.
Within a bin of the record of a timed line they can't be told from it and are named instead (FitReport.unresolved_hz:
the line "may include mains" [design 8.3]). The coarse search looks for a line only where its offset can put it, and
takes a peak only where the spectrum has one, so a strong 1 kHz line can't pass for 997 Hz.

The phase origin. The ratio and drift say nothing of a0: every line's own phase absorbs it. a0 is set afterwards so
that the DAC time of capture frame 0 agrees with the signal as sent: the reference line's phase fixes it to within
one of its cycles, and for a signal of several lines the cycle is chosen by cross-correlating the fitted lines with
the lines as sent (the correlation of the two waveforms, taken at their lines). The lines repeat every period / g, g
the greatest common divisor of their cycles in the signal's period: no reading of them can tell those apart, so a0
is given modulo period / g (one cycle of the line for a single tone; the whole period for the 41 + 7993 Hz pair; 10 ms
for a 700 + 1700 Hz pair). fit_report() returns that modulus beside the fit. a0 takes in the DAC's own delay at the
reference line, whatever its filter: no fixed DAC delay is assumed.

What the fit leaves [design 8.4]: the reference line's phase read block by block against the fit and turned into time
(block_phases); its RMS is ClockFit.sigma_s, not a number (a dash) when the record holds fewer than two blocks. A timing
error of RMS sigma on a tone at f puts (2 pi f sigma)^2 of its power into sidebands, the small-modulation result for a
sampling clock's jitter
[Dunn 1992, 3.2, eq. 1, there for sinusoidal jitter of peak-to-peak J, each sideband 20 log10(J w / 4) dB]; the design
prints it as 20 log10(2 pi f sigma) dBc [design 8.4].

The offset [design 8.4] is relative to the analyzer's clock, whose own accuracy is unknown: whatever prints it
carries OFFSET_LABEL.

This module shares nothing with the simulated DAC (dac.sim) [design 13.1].
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np

from dac import model as _M
from dac import spectra as _S
from dac import text as _text
from dac import thresholds as _T
from dac.errors import Refused

# --- Finding the lines ------------------------------------------------------------------------------------------------
# The figures in this module are the program's own choices unless a source is named beside them.
COARSE_WINDOW = "hann"         # the coarse frequency: one Hann spectrum of the whole record, the peak interpolated
OFFSET_SEARCH_PPM = 1500.0     # [design 8.1, T3]: a line is looked for this far either side of its nominal place (the
                               # test asks for +-1000 ppm; the rest is room for a DAC a little further off). Only bins a
                               # line there can peak in are searched, so a line just outside (1 kHz beside 997 Hz) is
                               # not taken
PEAK_OUTSIDE_BINS = 0.25       # a peak interpolated further than this outside the searched range is another line's
DENSITY_WINDOW = "hft248d"     # the noise round a line: a flat-top whose side lobes (-248 dB [Heinzel 2002, D.3.9])
                               # never reach the floor
DENSITY_BLOCK = 1 << 14        # its block (2.9 Hz bins at 48 kHz, 11.7 Hz at 192 kHz)
DENSITY_GUARD_BINS = _S.LOBE_BINS[DENSITY_WINDOW] + 2   # bins either side of any line left out of the noise
DENSITY_SPAN_BINS = 96         # bins either side of a line read for the noise round it
CUT_SHARE = 0.98               # lines above this share of half the capture rate are not used: the analyzer's own
                               # anti-alias filter falls there (the simulated analyzer's cut starts at the same share,
                               # dac.sim.interp.TAPER)
NOT_SENT_ROLES = ("image", "mains", "usb")   # roles of lines never in the codes as sent, so never timed

# --- Lines on other clocks [design 8.3] -------------------------------------------------------------------------------
INTERFERENCE_MIN_SEP_BINS = 1.0   # a mains multiple or USB frame rate is fitted alongside unless it lies closer than
                                  # this many bins of the record (1 / its length) to a signal line: closer, the two
                                  # can't be told apart ("within the fit's resolution" [design 8.3]), the line "may
                                  # include mains", and the fit says so (FitReport.unresolved_hz). Half a bin would take
                                  # such a line in too, but costs up to four times the noise when none is there
AMBIGUOUS_BINS = 0.25             # a peak found for a line that lies within this many bins of the record of a mains
                                  # multiple or USB frame rate could be that line alone, the signal's line absent: it
                                  # is not taken for the line unless another line of the signal places the ratio
                                  # there. The fit already takes those lines to sit within about a tenth of a cycle
                                  # over the record of their nominal place (_hum_columns); the program's own choice
SENT_LEVEL_DB = 6.0               # such a peak is the signal's line after all when its level is within this of the
                                  # level the line was sent at (from the DAC's level when given, else from the other
                                  # lines sent as measured): a line on another clock is tens of decibels under a
                                  # full-level tone. The line then times the clock and "may include mains" [design 8.1,
                                  # 8.3]; the program's own choice
USB_CLOCK_PPM = 100.0             # a USB frame rate is on the host's clock, so its line may lie this far off its
                                  # nominal place on the analyzer's (two ordinary crystals of 50 ppm each; the same
                                  # figure as dac.pathcheck's): a peak inside this, or within AMBIGUOUS_BINS of it,
                                  # may be that line. A signal's own line lies as near where it was sent on a DAC of
                                  # ordinary crystals. The program's own figure, not a USB tolerance
USB_FOUND_BINS = 0.05             # a USB line found further than this many bins of the record from its nominal place is
                                  # fitted alongside where it was found: nearer, the slope _hum_columns gives each line
                                  # takes it in. The program's own choice
SKIRT_MARGIN = 4.0                # a peak beside one passed over so is a line of its own, and looked at, only when it
                                  # stands this many times (12 dB) over the skirt the line passed over puts there; the
                                  # program's own choice

# --- The offset as a reading [design 8.4] -----------------------------------------------------------------------------
# [design 8.4]: printed with the offset and drift
OFFSET_LABEL = "relative to the analyzer's clock, of unknown accuracy"

# --- The Gauss-Newton fit (a textbook method of nonlinear least squares) ----------------------------------------------
GN_MAX_STEPS = 40              # steps of Gauss-Newton at most; from the coarse start it takes three to six
GN_TOL_S = 1e-14               # it stops when a step moves the DAC's time at the record's ends by less than this
STEP_MAX_RAD = 1.0             # a step moves the highest timed line's phase at the record's ends by at most this,
                               # so a poor start is walked in rather than thrown past the answer
CHUNK = 1 << 15                # capture frames per chunk of the normal equations
HUM_KEEP_BYTES = 1 << 26       # per channel: each chunk's matrix of the normal equations kept between Gauss-Newton
                               # steps up to this much (64 MB: about 0.8 s of 192 kHz capture with [design 5.1]'s
                               # twelve lines), its columns of the lines on other clocks made once, since they don't
                               # move with the clock (making them at every step cost 6.6 s of a 34 s run). Chunks past
                               # it are made afresh at every step; the numbers are the same either way
CANDIDATE_CHUNK = 1 << 16      # phase-origin candidates scored at once

# --- Pilots [design 8.5] ----------------------------------------------------------------------------------------------
PILOT_DRIFT_SHARE = _T.PILOT_DRIFT_SHARE   # [design 8.5], the program's own judgement: see dac.thresholds


@dataclass(frozen=True)
class FitReport:
    """A clock fit with what the ClockFit itself can't carry. a0_modulo_s: the span a0 is known modulo (the signal's
    lines repeat every period / gcd of their cycles; one cycle of the reference line for a single tone); NaN for the
    pilots, which leave a0 at 0 for align() to place. reference_hz: the line that times the clock (the highest-frequency
    strong one). timed_hz: every line that moved the ratio. interference_hz: the mains multiples and USB frame rates
    fitted alongside on the reference line's channel, Hz on the analyzer's clock (a USB line where it was found).
    unresolved_hz: those within the fit's resolution of a line that timed
    the clock, so not fitted alongside: that line "may include mains" [design 8.3] and its timing may carry them. note:
    a sentence for the record (for the pilots, how far the ratio moved between them; for a line that set the ratio
    though it lies on a USB frame rate or mains multiple, that it may include it). timed_lines: each line that
    moved the ratio on each channel it was fitted on, (Hz on the DAC's grid, channel, fitted peak volts), for
    timing_share; a channel on which the line was too weak to time is not among them."""
    clock: _M.ClockFit
    a0_modulo_s: float
    reference_hz: float
    timed_hz: Tuple[float, ...]
    interference_hz: Tuple[float, ...] = ()
    unresolved_hz: Tuple[float, ...] = ()
    note: str = ""
    timed_lines: Tuple[Tuple[float, str, float], ...] = ()


def unity(fs: int, rate: int) -> _M.ClockFit:
    """One clock (a loopback with the analyzer's own generator [design T18]): the DAC's time is the capture's."""
    return _M.ClockFit.of(int(fs), int(rate), source="unity")


def timing_share(lines: Sequence[_M.Line], freq_hz: float, channel: str,
                 timed_hz: Optional[Sequence[float]] = None, *,
                 timed_lines: Optional[Sequence[Sequence]] = None) -> float:
    """The share of a fit's ratio and drift that the line at freq_hz on `channel` gave, for the block check of a record
    the fit was made from (dac.clock.blocks.block_check's fit_share) [design errata E16]. Plain least squares weights
    each line that moves the ratio by its power times its frequency squared, the timing it carries (see the module's
    docstring), on every channel alike, so this is that line's weight over the sum. timed_lines: the lines that moved
    the ratio as fitted (FitReport.timed_lines: Hz, channel, peak volts), weighted by their fitted levels; when given,
    they alone count, so a channel on which a line was too weak to time gives none of the fit. Without them, lines:
    the lines the fit was given, weighted by their levels as sent; timed_hz: those that moved the ratio
    (FitReport.timed_hz; every line given when None), on every channel they were sent on. Lines never in the codes as
    sent (NOT_SENT_ROLES) are left out. The noise is taken as alike on every channel, the program's own assumption."""
    f = float(freq_hz)
    if timed_lines is not None:
        got = [(float(g), str(c), float(a)) for g, c, a in timed_lines]
        total = sum(a * a * g * g for g, _, a in got if g > 0)
        mine = sum(a * a * g * g for g, c, a in got if c == channel and g > 0 and abs(g - f) <= 1e-9 * f)
        return mine / total if total > 0 else 0.0
    timed = None if timed_hz is None else [float(t) for t in timed_hz]

    def counts(ln: _M.Line) -> bool:
        g = float(ln.freq)
        return (ln.role not in NOT_SENT_ROLES and float(ln.amp) > 0 and g > 0
                and (timed is None or any(abs(g - t) <= 1e-9 * t for t in timed)))

    def weight(ln: _M.Line) -> float:
        return float(ln.amp) ** 2 * float(ln.freq) ** 2

    use = [ln for ln in lines if counts(ln)]
    total = sum(weight(ln) for ln in use)
    mine = sum(weight(ln) for ln in use if ln.channel == channel and abs(float(ln.freq) - f) <= 1e-9 * f)
    return mine / total if total > 0 else 0.0


# ------------------------------------------------------------------------------------------------- the coarse search

class _Channel:
    """One channel of a record and the two spectra the coarse search reads from it, made when first needed."""

    def __init__(self, x: np.ndarray, fs: float):
        self.x = x
        self.fs = float(fs)
        self._hann: Optional[_S.Spec] = None
        self._dens: Optional[Tuple[_S.Spec, np.ndarray]] = None

    def hann(self) -> _S.Spec:
        if self._hann is None:
            self._hann = _S.power_average(self.x, self.fs, len(self.x), window=COARSE_WINDOW)
        return self._hann

    def density(self) -> Tuple[_S.Spec, np.ndarray]:
        if self._dens is None:
            n = min(DENSITY_BLOCK, len(self.x))
            sp = _S.power_average(self.x, self.fs, n, window=DENSITY_WINDOW)
            self._dens = (sp, _S.density(sp))
        return self._dens


def _hann_gain(d: float) -> float:
    """A Hann window's gain for a line d bins from a bin's centre, against a bin-centred line (1 at d = 0): the
    window's transform, sinc(d) / (1 - d^2), a textbook result (Heinzel gives the curve [Heinzel 2002, 8.2, Fig. 6])."""
    if abs(d) < 1e-12:
        return 1.0
    return abs(math.sin(math.pi * d) / (math.pi * d) / (1.0 - d * d))


def _hann_skirt(x: float) -> float:
    """At most the gain _hann_gain gives x bins from a line: 1 within its main lobe (2 bins), 1 / (pi |x| (x^2 - 1))
    beyond, sinc(x) / (1 - x^2) with its sine taken at 1 (a textbook bound)."""
    x = abs(x)
    return 1.0 if x < 2.0 else 1.0 / (math.pi * x * (x * x - 1.0))


def _peak(ch: _Channel, lo_hz: float, hi_hz: float, avoid: Sequence[float] = (),
          avoid_bins: float = 0.0) -> Optional[Tuple[float, float]]:
    """The strongest line between lo_hz and hi_hz in the Hann spectrum: (frequency, RMS volts), the frequency
    interpolated between bins by the Hann window's own ratio of neighbours (exact for one line on its own: the textbook
    two-point interpolation for a Hann window, d = (2a - 1) / (1 + a), a the larger neighbour over the peak), the level
    put back for the bin it fell between. Only the bins a line in the range can peak in are searched, and only a bin
    over both its neighbours counts: the skirt of a stronger line just outside the range (1 kHz beside 997 Hz) is not
    a peak, and a peak interpolated well outside the range is that other line's. None when there is no peak.
    avoid: lines (Hz) whose peak is passed over, a peak within avoid_bins of one of them; the next strongest is taken
    when it stands SKIRT_MARGIN over the skirt of each peak passed over (_hann_skirt): a line of its own, resolved from
    them, and not their side lobe. The program's own rule."""
    sp = ch.hann()
    b = sp.bin_hz
    k0 = max(1, int(math.floor(lo_hz / b + 0.5)))
    k1 = min(len(sp.amp) - 2, int(math.floor(hi_hz / b + 0.5)))
    if k1 < k0:
        return None
    ks = np.arange(k0, k1 + 1)
    amp = sp.amp
    local = (amp[ks] >= amp[ks - 1]) & (amp[ks] >= amp[ks + 1])
    if not local.any():
        return None
    ks = ks[local]
    passed: List[Tuple[float, float]] = []          # (bin, RMS volts) of each peak passed over
    for k in ks[np.argsort(-amp[ks], kind="stable")]:
        k = int(k)
        a = float(sp.amp[k])
        if a <= 0:
            return None
        if any(a <= SKIRT_MARGIN * lv * _hann_skirt(k - at) for at, lv in passed):
            continue
        left, right = float(sp.amp[k - 1]), float(sp.amp[k + 1])
        if right >= left:
            al = right / a
            d = (2.0 * al - 1.0) / (1.0 + al)
        else:
            al = left / a
            d = -(2.0 * al - 1.0) / (1.0 + al)
        d = max(-0.5, min(0.5, d))
        fm = (k + d) * b
        if any(abs(fm - h) <= avoid_bins * b for h in avoid):
            passed.append((k + d, a / _hann_gain(d)))
            continue
        if fm < lo_hz - PEAK_OUTSIDE_BINS * b or fm > hi_hz + PEAK_OUTSIDE_BINS * b:
            return None
        return fm, a / _hann_gain(d)
    return None


def _density_at(ch: _Channel, f_hz: float, avoid_hz: Sequence[float]) -> float:
    """The noise density (V per root hertz) round f_hz: the median over the bins either side, leaving out the lobe of
    every line in avoid_hz and the bins next to DC. The median of a power reads a little under its mean (at most
    1.6 dB, for a single block: the median of an exponential distribution is ln 2 of its mean); it only decides which
    lines are strong enough to time."""
    sp, dens = ch.density()
    b = sp.bin_hz
    k = int(round(f_hz / b))
    idx = np.arange(max(0, k - DENSITY_SPAN_BINS), min(len(dens), k + DENSITY_SPAN_BINS + 1))
    keep = idx > DENSITY_GUARD_BINS
    for g in avoid_hz:
        keep &= np.abs(idx - g / b) > DENSITY_GUARD_BINS
    vals = dens[idx[keep]]
    if len(vals) == 0:
        vals = dens[DENSITY_GUARD_BINS + 1:]
    vals = vals[np.isfinite(vals)]
    return float(np.median(vals)) if len(vals) else 0.0


def _scatter_s(rms_v: float, density: float, block_s: float, f_hz: float) -> float:
    """A tone's predicted scatter between two blocks, in seconds [design 7.3]: n / (S sqrt(2T)) radians per block,
    sqrt(2) times that between two, over 2 pi f. The design's own derivation (the phase of a tone of RMS S read in
    noise of density n over T seconds)."""
    if rms_v <= 0:
        return math.inf
    return density / (rms_v * math.sqrt(block_s)) / (2.0 * math.pi * f_hz)


# ----------------------------------------------------------------------------------------------- the nonlinear fit

def interference_hz(fs: float, n: int, line_hz: Sequence[float]) -> List[float]:
    """The lines on other clocks fitted alongside [design 8.3], Hz on the analyzer's clock: every mains multiple up to
    MAINS_ORDERS of each mains frequency, and the USB frame rates, below the analyzer's own filter, leaving out any
    within INTERFERENCE_MIN_SEP_BINS of the record (n frames at fs) of a signal line (line_hz, Hz on the analyzer's
    clock): there the two can't be told apart."""
    fs = float(fs)
    sep = INTERFERENCE_MIN_SEP_BINS * fs / max(int(n), 1)
    top = CUT_SHARE * fs / 2.0
    want = sorted({round(m * k, 9) for m in _T.MAINS_HZ for k in range(1, _T.MAINS_ORDERS + 1)}
                  | {round(float(u), 9) for u in _T.USB_FRAME_HZ})
    near = np.asarray([float(f) for f in line_hz], dtype=float)
    out = []
    for f in want:
        if not 0.0 < f < top:
            continue
        if len(near) and float(np.min(np.abs(near - f))) < sep:
            continue
        out.append(f)
    return out


def _hum_columns(u: np.ndarray, hz: np.ndarray) -> np.ndarray:
    """cos, sin, u cos, u sin of each line on the analyzer's clock at times u (seconds from the record's centre): the
    slope in time takes in that clock being off by a little (mains a few hundredths of a hertz, a USB host's crystal)."""
    if not len(hz):
        return np.empty((len(u), 0))
    cyc = u[:, None] * hz[None, :]
    th = 2.0 * math.pi * (cyc - np.floor(cyc))
    c, s = np.cos(th), np.sin(th)
    uu = u[:, None]
    return np.concatenate([c, s, uu * c, uu * s], axis=1)


class _Model:
    """The lines fitted on one channel: their frequencies, which of them move the clock, and what they are; hum the
    lines on other clocks fitted alongside (Hz on the analyzer's clock)."""

    def __init__(self, x: np.ndarray, lines: Sequence[_M.Line], timed: Sequence[bool], hum: Sequence[float] = ()):
        self.x = x
        self.lines = list(lines)
        self.f = np.array([ln.freq for ln in lines], dtype=float)
        self.timed = np.array(timed, dtype=bool)
        self.hum = np.array([float(h) for h in hum], dtype=float)
        self._kept: dict = {}               # (a, z, ncol, kc, fs) -> that chunk's matrix, its hum columns filled
        self._kept_bytes = 0

    def chunk_matrix(self, a: int, z: int, ncol: int, cols: slice, u: np.ndarray, kc: float, fs: float) -> np.ndarray:
        """The matrix of _normal's chunk [a, z), ncol columns, with the lines on other clocks' columns (cols) filled
        by _hum_columns: kept between calls within HUM_KEEP_BYTES, so a later Gauss-Newton step writes only the
        columns that move with the clock. Every value is what a fresh matrix would hold."""
        key = (int(a), int(z), int(ncol), float(kc), float(fs))
        M = self._kept.get(key)
        if M is None:
            M = np.empty((z - a, ncol))
            if len(self.hum):
                M[:, cols] = _hum_columns(u, self.hum)
            if self._kept_bytes + M.nbytes <= HUM_KEEP_BYTES:
                self._kept[key] = M
                self._kept_bytes += M.nbytes
        return M


def _normal(m: _Model, b1: float, b2: float, kc: float, fs: float):
    """The normal equations of one channel at (b1, b2): the Gram matrix of [cos, sin, 1, the hum's columns, u sin,
    u cos, u^2 sin, u^2 cos] (the last four for the timed lines only) and its product with the record, gathered chunk
    by chunk. u is seconds from the record's centre, kc."""
    n_l = len(m.f)
    ft = m.f[m.timed]
    n_j = len(ft)
    n_h = 4 * len(m.hum)
    nb = 2 * n_l + 1 + n_h
    ncol = nb + 4 * n_j
    G = np.zeros((ncol, ncol))
    h = np.zeros(ncol)
    n = len(m.x)
    for a in range(0, n, CHUNK):
        z = min(n, a + CHUNK)
        u = (np.arange(a, z, dtype=float) - kc) / fs
        tau = u * (b1 + b2 * u)
        cyc = tau[:, None] * m.f[None, :]
        th = 2.0 * math.pi * (cyc - np.floor(cyc))
        c, s = np.cos(th), np.sin(th)
        M = m.chunk_matrix(a, z, ncol, slice(2 * n_l + 1, nb), u, kc, fs)
        M[:, :n_l] = c
        M[:, n_l:2 * n_l] = s
        M[:, 2 * n_l] = 1.0
        if n_j:
            cj, sj = c[:, m.timed], s[:, m.timed]
            uu = u[:, None]
            M[:, nb:nb + n_j] = uu * sj
            M[:, nb + n_j:nb + 2 * n_j] = uu * cj
            M[:, nb + 2 * n_j:nb + 3 * n_j] = uu * uu * sj
            M[:, nb + 3 * n_j:] = uu * uu * cj
        G += M.T @ M
        h += M.T @ m.x[a:z]
    return G, h, nb


def _solve(A: np.ndarray, y: np.ndarray) -> np.ndarray:
    """A symmetric system, scaled to unit diagonal first (the columns differ by orders of magnitude)."""
    d = np.sqrt(np.abs(np.diag(A)))
    d[d == 0] = 1.0
    As = A / d[:, None] / d[None, :]
    ys = y / (d[:, None] if y.ndim == 2 else d)
    try:
        z = np.linalg.solve(As, ys)
    except np.linalg.LinAlgError:
        z = np.linalg.lstsq(As, ys, rcond=1e-12)[0]
    return z / (d[:, None] if y.ndim == 2 else d)


def _gauss_newton(models: Sequence[_Model], fs: float, kc: float, n: int, b1: float, drift: bool):
    """Gauss-Newton on (b1, b2), the ratio and drift about the record's centre, with the lines' amplitudes and phases
    solved inside each step (variable projection, Kaufman's form: textbook methods). The
    step limit (STEP_MAX_RAD) is the program's own. Returns (b1, b2, coefficients per model)."""
    b2 = 0.0
    umax = max(kc, n - 1 - kc) / fs
    fmax = max(float(np.max(m.f[m.timed])) for m in models if m.timed.any())
    coefs: List[np.ndarray] = []
    for _ in range(GN_MAX_STEPS):
        N = np.zeros((2, 2))
        r = np.zeros(2)
        coefs = []
        for m in models:
            G, h, nb = _normal(m, b1, b2, kc, fs)
            GBB = G[:nb, :nb]
            cB = _solve(GBB, h[:nb])
            coefs.append(cB)
            n_l = len(m.f)
            idx = np.flatnonzero(m.timed)
            n_j = len(idx)
            if not n_j:
                continue
            C, S = cB[:n_l][idx], cB[n_l:2 * n_l][idx]
            w = 2.0 * math.pi * m.f[idx]
            W = np.zeros((4 * n_j, 2))
            W[:n_j, 0] = -w * C                  # d/db1: 2 pi f u (-C sin + S cos)
            W[n_j:2 * n_j, 0] = w * S
            W[2 * n_j:3 * n_j, 1] = -w * C       # d/db2: 2 pi f u^2 (-C sin + S cos)
            W[3 * n_j:, 1] = w * S
            GFF, GFB, hF = G[nb:, nb:], G[nb:, :nb], h[nb:]
            DtD = W.T @ GFF @ W
            DtB = W.T @ GFB
            N += DtD - DtB @ _solve(GBB, DtB.T)
            r += W.T @ hF - DtB @ cB
        if drift:
            step = _solve(N, r)
        else:
            step = np.array([r[0] / N[0, 0] if N[0, 0] > 0 else 0.0, 0.0])
        moved = abs(step[0]) * umax + abs(step[1]) * umax * umax       # seconds at the record's ends
        if not np.isfinite(moved):
            raise Refused("fit_failed", "The fit of the DAC's clock did not settle: the record holds no line it "
                                        "could follow.")
        reach = 2.0 * math.pi * fmax * moved
        if reach > STEP_MAX_RAD:
            step = step * (STEP_MAX_RAD / reach)
        b1 += float(step[0])
        b2 += float(step[1])
        if moved < GN_TOL_S:
            break
    return b1, b2, coefs


# ------------------------------------------------------------------------------------------------- the phase origin

def _period_s(lines: Sequence[_M.Line], f_ref: float, cyc_ref: int) -> Optional[float]:
    """The signal's period in seconds when every line sits on it (cycles over frequency agree); else None."""
    if cyc_ref <= 0:
        return None
    tp = cyc_ref / f_ref
    for ln in lines:
        if ln.cycles <= 0 or abs(ln.cycles / ln.freq - tp) > 1e-9 * tp:
            return None
    return tp


def _origin(fitted: Sequence[Tuple[_M.Line, complex]], ref: Tuple[_M.Line, complex]) -> Tuple[float, float]:
    """The DAC time at the record's centre that best agrees with the lines as sent, and the span it is given modulo.
    Each fitted line is Re(Z exp(2 pi i f tau')), tau' the fit's time about the centre; as sent it is
    amp cos(2 pi f t + phase). The reference line places the centre within one of its cycles. The lines repeat every
    period / g, g the greatest common divisor of their cycles in the period, and the candidates one cycle of the
    reference apart are scored across that span alone (beyond it they repeat, and an argmax among equals would pick
    one at random): the cycle taken is the one where the cross-correlation of the fitted lines with those as sent,
    sum amp |Z| cos(arg Z - phase - 2 pi f b0), is largest. The span is period / g."""
    lref, zref = ref
    f_ref = lref.freq
    b0 = ((np.angle(zref) - lref.phase) / (2.0 * math.pi)) % 1.0 / f_ref
    tp = _period_s([ln for ln, _ in fitted], f_ref, int(lref.cycles))
    if tp is None:
        return b0, 1.0 / f_ref
    cyc = np.array([int(ln.cycles) for ln, _ in fitted], dtype=np.int64)
    g = int(np.gcd.reduce(cyc))
    cyc_ref = int(lref.cycles)
    n_cand = cyc_ref // g                     # g divides the reference's own cycles
    if n_cand <= 1:
        return b0, 1.0 / f_ref
    w = np.array([abs(z) * abs(ln.amp) for ln, z in fitted])
    # each line's phase error at the candidate m = 0, in cycles
    e0 = np.array([(np.angle(z) - ln.phase) / (2.0 * math.pi) - ln.freq * b0 for ln, z in fitted])
    best, best_m = -math.inf, 0
    for m0 in range(0, n_cand, CANDIDATE_CHUNK):
        m = np.arange(m0, min(n_cand, m0 + CANDIDATE_CHUNK), dtype=np.int64)
        # the reference line's whole cycles moved, exactly: line i moves (m cycles_i mod cycles_ref) / cycles_ref
        shift = ((m[:, None] * cyc[None, :]) % cyc_ref).astype(float) / cyc_ref
        score = (w[None, :] * np.cos(2.0 * math.pi * (e0[None, :] - shift))).sum(axis=1)
        j = int(np.argmax(score))
        if score[j] > best:
            best, best_m = float(score[j]), int(m[j])
    span = tp / g
    return (b0 + best_m / f_ref) % span, span


# ------------------------------------------------------------------------------------------------------- the fit

def can_time_by(ln: _M.Line, fs: float, rate: float) -> bool:
    """Whether the fit may time the DAC's clock by line `ln` of a signal at `rate` captured at `fs`: a line in the codes
    as sent (not of NOT_SENT_ROLES), not nought, under half the signal's rate and under CUT_SHARE of half the capture
    rate (with the search's reach). The one test of it, the fit's own (_usable) and the test-file writer's
    (dac.sink.files.weak_tone)."""
    top = CUT_SHARE * fs / 2.0 / (1.0 + OFFSET_SEARCH_PPM * 1e-6)
    return ln.role not in NOT_SENT_ROLES and 0.0 < ln.freq <= rate / 2.0 and ln.freq <= top and ln.amp != 0


def _usable(lines: Sequence[_M.Line], fs: float, rate: float, chans: Dict[str, _Channel]) -> List[_M.Line]:
    out, seen = [], set()
    for ln in lines:
        if not isinstance(ln, _M.Line):
            raise ValueError("lines must be dac.model.Line objects")
        if ln.channel not in chans or not can_time_by(ln, fs, rate):
            continue
        key = (round(ln.freq, 9), ln.channel)
        if key in seen:
            continue
        seen.add(key)
        out.append(ln)
    return out


def _not_an_image(ch: _Channel, got: Tuple[float, float], f: float, images: Sequence[float], near: Sequence[float],
                  block_s: float) -> Optional[Tuple[float, float]]:
    """The peak found for the line sent at f, got (Hz, RMS volts), checked against the DAC's images that could stand
    there too (images: Hz on the DAC's grid). Line and image move together, so a peak at fm is the line at ratio
    fm / f or the image c at fm / c, and only the other one tells which: the line's image at fm c / f, or the line
    below its image at fm f / c. The peak is kept when the first is there and the second not; the line found the
    second way is taken when only that one is; with both or neither, None: one peak alone could be either. Each
    partner counts when it is strong enough to time [design 8.5]. The program's own rule."""
    b = ch.hann().bin_hz
    span = OFFSET_SEARCH_PPM * 1e-6

    def strong(x: float) -> Optional[Tuple[float, float]]:
        p = _peak(ch, x - b, x + b)
        if p is None or _scatter_s(p[1], _density_at(ch, p[0], near), block_s, x) > _T.WEAK_TONE_SCATTER_S:
            return None
        return p

    for c in images:
        fm = got[0]
        if abs(fm / c - 1.0) > span:
            continue                         # the peak can't be this image
        mine, theirs = strong(fm * c / f), strong(fm * f / c)
        if mine is not None and theirs is None:
            continue
        if theirs is not None and mine is None and abs(theirs[0] / f - 1.0) <= span:
            got = theirs
            continue
        return None
    return got


def _may_be_usb(f: float, h: float, bin_hz: float) -> bool:
    """Whether a line read at f may be the USB frame rate h as the host's clock puts it (USB_CLOCK_PPM), or lies on it
    as nearly as the record can place it (AMBIGUOUS_BINS)."""
    return abs(f - h) <= max(USB_CLOCK_PPM * 1e-6 * h, AMBIGUOUS_BINS * bin_hz)


def _as_found(ch: _Channel, hum: Sequence[float], lines: Sequence[Tuple[float, float]], near: Sequence[float]
              ) -> List[float]:
    """hum (lines on other clocks, Hz) with each USB frame rate where this channel holds it: on a host's clock some
    ppm off, a line fitted at its nominal place is not taken out whole and moves the ratio of a tone beside it by a few
    ppm. Moved only for a line of its own, over the noise and over the skirts of the signal's lines (Hz, RMS volts; the
    record's own Hann spectrum) by SKIRT_MARGIN, and further off than USB_FOUND_BINS. The program's own rule."""
    b = ch.hann().bin_hz
    out = []
    for h in hum:
        if h in _T.USB_FRAME_HZ:
            w = USB_CLOCK_PPM * 1e-6 * h
            p = _peak(ch, h - w, h + w, [f for f, _ in lines], INTERFERENCE_MIN_SEP_BINS)
            if p is not None and USB_FOUND_BINS * b < abs(p[0] - h) <= w:
                noise = _density_at(ch, p[0], near) * math.sqrt(1.5 * b)       # in a bin: Hann's noise bandwidth
                if p[1] > SKIRT_MARGIN * (noise + sum(v * _hann_skirt((p[0] - f) / b) for f, v in lines)):
                    h = p[0]
        out.append(h)
    return out


def _timing_peaks(ch: _Channel, f: float, sent: Sequence[float], near: Sequence[float], block_s: float
                  ) -> List[Tuple[float, float]]:
    """Every line strong enough to time where the signal's line at f is looked for, the strongest first: (Hz, RMS
    volts). The signal's other lines (sent), where each one's ratio would put them, are left out."""
    pad = OFFSET_SEARCH_PPM * 1e-6 * f
    out: List[Tuple[float, float]] = []
    avoid: List[float] = []
    while True:
        p = _peak(ch, f - pad, f + pad, avoid, AMBIGUOUS_BINS)
        if p is None or _scatter_s(p[1], _density_at(ch, p[0], near), block_s, f) > _T.WEAK_TONE_SCATTER_S:
            return out
        out.append(p)
        avoid += [p[0]] + [p[0] / f * g for g in sent]


def _other_clock(h: float) -> str:
    return "USB frame rate" if any(abs(h - u) < 1e-9 for u in _T.USB_FRAME_HZ) else "mains multiple"


def _expected_rms(ln: _M.Line, lines: Sequence[_M.Line], chans: Dict[str, _Channel], hum: Sequence[float],
                  full_scale_v: Optional[float]) -> Optional[float]:
    """The RMS volts the line sent as ln should arrive at: its level as sent (a fraction of full scale, peak) times the
    DAC's full_scale_v (RMS volts of a full-scale sine [AES17 3.12.1]) when given; else as the other line sent on its
    channel at the highest level arrives, scaled by the two levels as sent (the DAC taken as linear and flat between
    them, within SENT_LEVEL_DB). None when neither is to hand. The program's own rule."""
    if full_scale_v is not None and full_scale_v > 0:
        return abs(float(ln.amp)) * float(full_scale_v)
    others = [o for o in lines if o.channel == ln.channel and o.freq != ln.freq and o.amp != 0]
    if not others:
        return None
    o = max(others, key=lambda o: abs(float(o.amp)))
    ch = chans[o.channel]
    sep = INTERFERENCE_MIN_SEP_BINS * ch.hann().bin_hz
    pad = OFFSET_SEARCH_PPM * 1e-6 * o.freq
    got = _peak(ch, o.freq - pad, o.freq + pad, [h for h in hum if abs(h - o.freq) >= sep], AMBIGUOUS_BINS)
    if got is None:
        return None
    return got[1] * abs(float(ln.amp)) / abs(float(o.amp))


def _find_strong(lines: Sequence[_M.Line], chans: Dict[str, _Channel], block_s: float, rate: Optional[float] = None,
                 full_scale_v: Union[None, float, Mapping[str, float]] = None):
    """The ratio's starting value from the highest-frequency line that is strong enough to time, and every line that
    is. Returns (r0, reference frequency, [(line, rms volts)], note): note a sentence for the record when the line that
    set the ratio lies on a line of another clock (below), else "".

    Other lines can stand where a line is looked for, and taken for it would give the clock that far off. A mains
    multiple or USB frame rate [design 8.3], on a clock of its own (8000 Hz is 876 ppm above 7993 Hz): the whole
    offset range is searched [design 8.1, T3], and a peak within AMBIGUOUS_BINS of such a line could be that line
    alone; and a USB line is on the host's clock, so one up to USB_CLOCK_PPM off its nominal place could be too. Where
    the strongest peak is such a one, every line strong enough to time there is looked at (_timing_peaks), and one of
    them times the clock only where what was sent singles it out:
    - the level sent is known (_expected_rms; full_scale_v the DAC's RMS volts of a full-scale sine, one figure or one
      per channel): the one line within SENT_LEVEL_DB of it. On the other clock's own place (AMBIGUOUS_BINS) it may
      include that line [design 8.3], and the note says so. None at that level: none is taken.
    - no level is known, or more than one line is at it: those on another clock's own place are passed over, and of
      what is left there must be one line alone, either clear of what a USB clock allows (a weaker tone beside a
      stronger USB line) or no further from where it was sent than two ordinary crystals put it.
    Else none is taken for it. A line passed over so is still timed when another line of the signal sets the ratio and
    it is found there, and is then the reference when it is the highest strong line [design 8.1]. An
    image of a sent line, k rate +- f, when `rate` is given (the rate-check tone's image is
    1234 ppm above it at 176.4 kHz [design 6.2]): it moves with the DAC's clock as the line does, so where it stands
    says nothing; the two are told apart by each other (_not_an_image). A line not found so is not the reference, and
    with no other line strong enough the fit is refused and the pilots give the ratio [design 8.5]. One within the
    record's resolution of the line's own place is not kept apart (it can't be: the line "may include mains"
    [design 8.3]). The program's own rule."""
    by_f: Dict[float, List[_M.Line]] = {}
    for ln in lines:
        by_f.setdefault(ln.freq, []).append(ln)
    # the noise round a line leaves out the signal's lines and the lines on other clocks [design 8.3]
    sent = [ln.freq for ln in lines]
    fs = next(iter(chans.values())).fs
    hum = interference_hz(fs, 1, [])
    near = sent + hum
    # the DAC's images of the sent lines below half the capture rate
    images: List[float] = []
    if rate:
        for fj in set(sent):
            for k in range(1, int(fs / 2.0 // rate) + 2):
                images += [c for c in (k * rate - fj, k * rate + fj) if 0.0 < c < fs / 2.0]
    r0 = f_ref = None
    doubtful = set()                          # lines whose peak could be a mains multiple or USB frame rate alone
    on_other = None                           # (line, other clock's line, the strongest peak there, dB against the
                                              # level sent or None, how many lines) of the first such line not told
    note = ""
    for f in sorted(by_f, reverse=True):
        pad = OFFSET_SEARCH_PPM * 1e-6 * f
        for ln in by_f[f]:
            ch = chans[ln.channel]
            b = ch.hann().bin_hz
            sep = INTERFERENCE_MIN_SEP_BINS * b
            apart = [h for h in hum if abs(h - f) >= sep]

            def on(x: float) -> Optional[float]:
                """The other clock's line a peak at x lies on, or None."""
                return next((h for h in apart if abs(x - h) <= AMBIGUOUS_BINS * b), None)

            def usb(x: float) -> Optional[float]:
                return next((h for h in apart if h in _T.USB_FRAME_HZ and _may_be_usb(x, h, b)), None)

            got = _peak(ch, f - pad, f + pad)
            coincide = None                   # the other clock's line the peak lies on, when it is the line as sent
            if got is not None and (on(got[0]) or usb(got[0])):
                strongest, h_on, got = got, on(got[0]) or usb(got[0]), None
                found = _timing_peaks(ch, f, sent, near, block_s)
                level = full_scale_v.get(ln.channel) if isinstance(full_scale_v, Mapping) else full_scale_v
                want = _expected_rms(ln, lines, chans, apart, level)
                as_sent = [p for p in found if not want or abs(20.0 * math.log10(p[1] / want)) <= SENT_LEVEL_DB]
                clear = [p for p in as_sent if on(p[0]) is None]
                if want and len(as_sent) == 1:
                    got, coincide = as_sent[0], on(as_sent[0][0])
                elif len(clear) == 1 and (usb(clear[0][0]) is None
                                          or abs(clear[0][0] / f - 1.0) <= USB_CLOCK_PPM * 1e-6):
                    got = clear[0]
                else:
                    doubtful.add(f)
                    if on_other is None and found:
                        on_other = (f, h_on, strongest, None if not want else 20.0 * math.log10(strongest[1] / want),
                                    len(found))
            if got is not None:
                got = _not_an_image(ch, got, f, [c for c in images if abs(c - f) >= sep], near, block_s)
            if got is None:
                continue
            fm, rms = got
            if _scatter_s(rms, _density_at(ch, fm, near), block_s, f) <= _T.WEAK_TONE_SCATTER_S:
                r0, f_ref = fm / f, f
                if coincide is not None:
                    what = _other_clock(coincide)
                    note = (f"The line at {_hz(f)} lies on the {what} at {_hz(coincide)}, within a quarter of the "
                            f"record's resolution, at the level it was sent at (within {SENT_LEVEL_DB:g} dB): it "
                            f"is used to time the DAC's clock, and the {what} may affect it.")
                break
        if r0 is not None:
            break
    if r0 is None and on_other is not None:
        # a strong peak set aside: it may be a line of another clock [design 8.3], and nothing says which it is
        f, h, (at, _), off_db, many = on_other
        what = _other_clock(h)
        b = next(iter(chans.values())).hann().bin_hz
        where = (f"on the {what} at {_hz(h)}, within a quarter of the record's resolution"
                 if abs(at - h) <= AMBIGUOUS_BINS * b else
                 f"{_text.num(abs(at / h - 1.0) * 1e6, 'ppm')} from the {what} at {_hz(h)}, within the tolerance of a "
                 f"USB clock")
        level = ("with no level known to compare it with" if off_db is None else
                 f"{_text.num(off_db, 'dB', signed=True, n=2)} from the level the line was sent at")
        if many == 1:
            why = "it may be only that line, so it is not used to time the DAC's clock"
        else:
            why = (f"there are {many} lines near the expected frequency, and the app can't tell which one is the DAC's, so "
                   f"none of them is used to time its clock")
        raise Refused("no_strong_line", f"The peak found for the signal's line at {_hz(f)} is {where}, {level}. "
                                        f"{why[:1].upper()}{why[1:]}. The clock ratio is taken from the pilot tones or "
                                        f"from a stronger part of the session instead.")
    if r0 is None:
        raise Refused("no_strong_line", "No line of the signal is far enough above the noise to time the DAC's "
                                        "clock. The pilot tones are used instead.")
    strong = []
    placed = None                             # a doubtful line above the reference, found where the ratio puts it
    for ln in lines:
        ch = chans[ln.channel]
        b = ch.hann().bin_hz
        got = _peak(ch, ln.freq * r0 - b, ln.freq * r0 + b)
        if got is None:
            continue
        if _scatter_s(got[1], _density_at(ch, got[0], [f * r0 for f in sent] + hum), block_s, ln.freq) \
                <= _T.WEAK_TONE_SCATTER_S:
            strong.append((ln, got[1]))
            if ln.freq in doubtful and ln.freq > f_ref and (placed is None or ln.freq > placed[0]):
                placed = (ln.freq, got[0])
    if not any(ln.freq == f_ref for ln, _ in strong):    # the ratio may have moved a line by a bin's fraction: keep it
        strong.append((by_f[f_ref][0], 0.0))
    if placed is not None:                    # the highest strong line times the clock [design 8.1]
        f_ref, r0 = placed[0], placed[1] / placed[0]
    return r0, f_ref, strong, note


def _hz(f: float) -> str:
    return _text.num(f, "Hz", n=6)


def fit(left: np.ndarray, right: Optional[np.ndarray], fs: int, rate: int, lines: Sequence[_M.Line], *,
        block_s: float = 0.17, joint: bool = True, drift: bool = True,
        full_scale_v: Union[None, float, Mapping[str, float]] = None) -> _M.ClockFit:
    """The DAC's clock against the analyzer's, from a capture [design 8.1]. left and right are the capture's volts
    (right may be None); lines the signal's lines as sent (dac.model.Line, frequencies on the DAC's nominal grid).
    joint: every strong line moves the ratio (weighted by the timing it carries); otherwise the highest-frequency strong
    line alone does. drift: fit the drift term (else a2 = 0). block_s: the block over which a tone's scatter is judged
    (strong lines) and over which sigma_s is read [design 8.4]; sigma_s is NaN (a dash: "record shorter than two
    blocks") when the record holds fewer than two. a0 is known modulo fit_report(...).a0_modulo_s. Raises Refused
    "no_strong_line" when no line is strong enough to time, or the signal has no lines at all (use the pilots
    [design 8.5]). full_scale_v: the DAC's RMS volts of a full-scale sine when known (one figure, or one per channel),
    against which a line lying on a USB frame rate or mains multiple is judged (_find_strong)."""
    return fit_report(left, right, fs, rate, lines, block_s=block_s, joint=joint, drift=drift,
                      full_scale_v=full_scale_v).clock


def fit_report(left: np.ndarray, right: Optional[np.ndarray], fs: int, rate: int, lines: Sequence[_M.Line], *,
               block_s: float = 0.17, joint: bool = True, drift: bool = True,
               full_scale_v: Union[None, float, Mapping[str, float]] = None) -> FitReport:
    """fit() with what the ClockFit can't carry (FitReport): the span a0 is known modulo, the reference line, the
    lines that moved the ratio and the lines on other clocks fitted alongside; the note says when the line that set
    the ratio lies on a USB frame rate or mains multiple."""
    fs, rate = int(fs), int(rate)
    if fs <= 0 or rate <= 0:
        raise ValueError("fs and rate must be positive")
    if not block_s > 0:
        raise ValueError("block_s must be positive")
    lines = list(lines)
    if not lines:
        raise Refused("no_strong_line", "No line of the signal can be used to time the DAC's clock. The pilot tones "
                                        "are used instead.")
    xl = np.asarray(left, dtype=float)
    if xl.ndim != 1:
        raise ValueError("left must be one channel: a 1-D array")
    chans = {"L": _Channel(xl, fs)}
    if right is not None:
        xr = np.asarray(right, dtype=float)
        if xr.shape != xl.shape:
            raise ValueError("left and right must be the same length")
        chans["R"] = _Channel(xr, fs)
    n = len(xl)
    if n < 64:
        raise ValueError("a record of fewer than 64 frames can't be fitted")
    use = _usable(lines, fs, rate, chans)
    if not use:
        raise Refused("no_strong_line", "None of the signal's lines lies where the analyzer can time it.")
    r0, f_ref, strong, note = _find_strong(use, chans, block_s, rate, full_scale_v)
    timed_f = {ln.freq for ln, _ in strong} if joint else {f_ref}
    # the lines on other clocks, kept clear of every line the signal sent (fitted or not) where they land
    apart = interference_hz(fs, n, [ln.freq * r0 for ln in use])
    every = [ln.freq * r0 for ln in use] + interference_hz(fs, 1, [])
    hums = {}                                 # by channel, each USB frame rate where that channel holds it
    models = []
    for name, ch in chans.items():
        mine = [ln for ln, _ in strong if ln.channel == name]
        if mine:
            hums[name] = _as_found(ch, apart, [(ln.freq * r0, v) for ln, v in strong if ln.channel == name], every)
            models.append(_Model(ch.x, mine, [ln.freq in timed_f for ln in mine], hums[name]))
    kc = (n - 1) / 2.0
    b1, b2, coefs = _gauss_newton(models, fs, kc, n, r0, drift)

    # the phase origin: the lines as fitted, Re(Z exp(i theta)) = C cos theta + S sin theta, so Z = C - iS
    fitted: List[Tuple[_M.Line, complex]] = []
    for m, cB in zip(models, coefs):
        n_l = len(m.f)
        for i, ln in enumerate(m.lines):
            fitted.append((ln, complex(cB[i], -cB[n_l + i])))
    ref = max((p for p in fitted if p[0].freq == f_ref), key=lambda p: abs(p[1]))
    b0, span = _origin(fitted, ref)
    sc = kc / fs
    a0 = (b0 - b1 * sc + b2 * sc * sc) % span
    a1 = b1 - 2.0 * b2 * sc
    several = len({ln.freq for ln, _ in strong}) > 1
    source = "joint" if joint and several else f"tone {_hz(f_ref)}"
    out = _M.ClockFit(fs, rate, (a0, a1, b2), 0.0, source)
    others = [ln.freq for ln, _ in strong if ln.channel == ref[0].channel and ln.freq != f_ref]
    hum = hums[ref[0].channel]
    # sigma_s needs two blocks at least: with fewer it is not a number (a dash), never a perfect 0
    bp = block_phases(chans[ref[0].channel].x, fs, f_ref, out, block_s, others=others, interference=hum) \
        if n >= 2 * round(block_s * fs) else None
    sigma = float(np.sqrt(np.mean(bp["time_s"] ** 2))) if bp is not None and len(bp["time_s"]) >= 2 else math.nan
    sep = INTERFERENCE_MIN_SEP_BINS * fs / n
    unresolved = tuple(h for h in interference_hz(fs, n, []) if h not in apart
                       and min(abs(f * a1 - h) for f in timed_f) < sep)
    timed_lines = tuple((float(ln.freq), str(ln.channel), float(abs(z))) for ln, z in fitted if ln.freq in timed_f)
    return FitReport(_M.ClockFit(fs, rate, (a0, a1, b2), sigma, source), float(span), float(f_ref),
                     tuple(sorted(f for f in timed_f)), tuple(hum), unresolved, note=note, timed_lines=timed_lines)


# --------------------------------------------------------------------------------------------------- block phases

def block_phases(x: np.ndarray, fs: int, freq_hz: float, fit: _M.ClockFit, block_s: float, *,
                 others: Sequence[float] = (), interference: Sequence[float] = (),
                 frames: Optional[int] = None) -> Dict[str, np.ndarray]:
    """The tone at freq_hz read block by block against the fit [design 7.3, 8.4]: in each whole block of block_s
    seconds (made the nearest whole number of the tone's cycles [design errata E19]; or of `frames` capture frames as
    given, where the caller chose them so on another fit and reads the same blocks again on this one), the tone, a
    cosine of
    2 pi f tau(k) with tau the fit's DAC time, fitted by least squares (the textbook sine fit at a known frequency,
    here on the fit's clock) with the block's DC and
    the lines at the frequencies `others` (Hz on the DAC's grid, on the same clock). Give the signal's other strong
    lines there: without a window a block leaks them into the tone's phase (the 41 Hz of the 41 + 7993 Hz pair moves
    7993 Hz by some 20 ns a block), and fitting them alongside keeps the scatter of [design 7.3], n / (S sqrt(2T)), as
    it is.
    `interference`: lines on other clocks (Hz on the analyzer's clock: interference_hz()), too close to the tone for a
    block to tell apart (1 kHz is half a bin of a 0.17 s block from 997 Hz). They are fitted over the whole record,
    where they are apart, with the tone and `others`, and taken off before the blocks are read; one within
    INTERFERENCE_MIN_SEP_BINS of the record of a line is left alone.

    Returns {"t": block centres, seconds of capture; "phase": each block's cosine phase, radians, against the fit
    (with a0 consistent with the signal as sent, the line's phase as sent plus the DAC's own delay); "level": each
    block's peak volts; "time_s": each block's phase against the whole record's, unwrapped, over 2 pi f: positive
    where the DAC's time runs ahead of the fit; "phase_fit" and "level_fit": the whole record's, as 0-d arrays}."""
    x = np.asarray(x, dtype=float)
    if x.ndim != 1:
        raise ValueError("block_phases reads one channel: a 1-D array")
    fs = int(fs)
    f = float(freq_hz)
    if fs <= 0 or not f > 0 or not block_s > 0:
        raise ValueError("fs, freq_hz and block_s must be positive")
    blk = int(round(block_s * fs))
    # every block the whole number of the tone's cycles nearest block_s, so the tone's own harmonics stay out of each
    # block's phase [design errata E19] (169.49 cycles of 997 Hz in 0.17 s let a 1 % second harmonic read as 2 ns)
    whole = int(round(blk * f * fit.a[1] / fs))
    if frames is not None:
        blk = int(frames)
    elif whole >= 1 and int(round(whole * fs / (f * fit.a[1]))) >= 2:
        blk = int(round(whole * fs / (f * fit.a[1])))
    nb = len(x) // blk if blk > 0 else 0
    if blk < 2 or nb < 1:
        raise ValueError(f"a record of {len(x)} frames holds no block of {block_s} s")
    freqs = np.array([f] + [float(o) for o in others if float(o) > 0 and abs(float(o) - f) > 1e-9 * f])
    sep = INTERFERENCE_MIN_SEP_BINS * fs / (nb * blk)
    at = freqs * fit.a[1]                         # the lines on the analyzer's clock
    hum = np.array([float(h) for h in interference
                    if 0.0 < float(h) < fs / 2.0 and float(np.min(np.abs(at - float(h)))) >= sep])
    if len(hum):
        x = x[:nb * blk] - _hum_part(x[:nb * blk], fs, freqs, fit, hum)
    p = 2 * len(freqs) + 1                        # cos and sin of each line, then the DC
    G = np.zeros((nb, p, p))
    h = np.zeros((nb, p))
    per = max(1, CHUNK // blk)
    for j0 in range(0, nb, per):
        j1 = min(nb, j0 + per)
        k = np.arange(j0 * blk, j1 * blk, dtype=float)
        cyc = fit.dac_time(k)[:, None] * freqs[None, :]
        th = 2.0 * math.pi * (cyc - np.floor(cyc))
        M = np.concatenate([np.cos(th), np.sin(th), np.ones((len(k), 1))], axis=1)
        M = M.reshape(j1 - j0, blk, p)
        xx = x[j0 * blk:j1 * blk].reshape(j1 - j0, blk)
        G[j0:j1] = np.einsum("bkp,bkq->bpq", M, M)
        h[j0:j1] = np.einsum("bkp,bk->bp", M, xx)

    def solve(A: np.ndarray, y: np.ndarray) -> np.ndarray:
        try:
            return np.linalg.solve(A, y[..., None])[..., 0]
        except np.linalg.LinAlgError:          # two lines within a block's resolution: the least-norm answer
            return np.einsum("bpq,bq->bp", np.linalg.pinv(A), y)

    n_f = len(freqs)
    per_block = solve(G, h)
    whole = solve(G.sum(axis=0)[None], h.sum(axis=0)[None])[0]
    a, b = per_block[:, 0], per_block[:, n_f]
    whole = np.array([whole[0], whole[n_f]])
    phase = np.arctan2(-b, a)
    level = np.hypot(a, b)
    phase_fit = math.atan2(-whole[1], whole[0])
    dev = np.unwrap(np.angle(np.exp(1j * (phase - phase_fit))))
    return {"t": (np.arange(nb) * blk + (blk - 1) / 2.0) / fs, "phase": phase, "level": level,
            "time_s": dev / (2.0 * math.pi * f), "phase_fit": np.array(phase_fit),
            "level_fit": np.array(math.hypot(whole[0], whole[1]))}


def _hum_part(x: np.ndarray, fs: int, freqs: np.ndarray, fit: _M.ClockFit, hum: np.ndarray) -> np.ndarray:
    """The lines on other clocks in x, fitted over the whole of it by least squares together with the lines at freqs
    on the fit's clock and the DC (so the tone's own power is not taken for theirs), as a waveform."""
    n = len(x)
    kc = (n - 1) / 2.0
    n_f = len(freqs)
    p = 2 * n_f + 1 + 4 * len(hum)
    G = np.zeros((p, p))
    h = np.zeros(p)
    kept: Dict[int, np.ndarray] = {}         # the hum's columns of the first pass, for the second (HUM_KEEP_BYTES)
    size = 0
    for a in range(0, n, CHUNK):
        z = min(n, a + CHUNK)
        k = np.arange(a, z, dtype=float)
        M = _whole_columns(k, kc, fs, freqs, fit, hum)
        G += M.T @ M
        h += M.T @ x[a:z]
        H = np.ascontiguousarray(M[:, 2 * n_f + 1:])
        if size + H.nbytes <= HUM_KEEP_BYTES:
            kept[a] = H
            size += H.nbytes
    c = _solve(G, h)[2 * n_f + 1:]
    out = np.empty(n)
    for a in range(0, n, CHUNK):
        z = min(n, a + CHUNK)
        H = kept.get(a)
        if H is None:
            H = _hum_columns((np.arange(a, z, dtype=float) - kc) / fs, hum)
        out[a:z] = H @ c
    return out


def _whole_columns(k: np.ndarray, kc: float, fs: int, freqs: np.ndarray, fit: _M.ClockFit,
                   hum: np.ndarray) -> np.ndarray:
    cyc = fit.dac_time(k)[:, None] * freqs[None, :]
    th = 2.0 * math.pi * (cyc - np.floor(cyc))
    return np.concatenate([np.cos(th), np.sin(th), np.ones((len(k), 1)), _hum_columns((k - kc) / fs, hum)], axis=1)


# --------------------------------------------------------------------------------------------------------- pilots

def from_pilots(x: np.ndarray, fs: int, rate: int, spans: Tuple[Tuple[int, int], Tuple[int, int]],
                pilot_hz: float = _T.PILOT_HZ) -> _M.ClockFit:
    """The ratio from a pilot before and a pilot after [design 8.5]: each pilot's own ratio (one ratio over its span,
    the capture frames [start, stop)), the ratio taken as moving in a straight line from the first to the second and on
    either side. x is one channel [n] or several [n, ch]. The drift between the pilots is the bound: sigma_s is the
    timing the interpolation could be out by across the gap (PILOT_DRIFT_SHARE of the change in ratio times the gap,
    with each pilot's own block scatter). The source is "pilots"; pilots_report() adds a sentence saying how far the
    ratio moved. a0 is 0: these signals are placed against the signal as sent by align(). Raises Refused
    "pilot_missing" when a span holds no pilot strong enough to time."""
    return pilots_report(x, fs, rate, spans, pilot_hz).clock


def pilots_report(x: np.ndarray, fs: int, rate: int, spans: Tuple[Tuple[int, int], Tuple[int, int]],
                  pilot_hz: float = _T.PILOT_HZ) -> FitReport:
    """from_pilots() with its FitReport: the note says how far the ratio moved between the pilots and how far apart
    they were."""
    fs, rate = int(fs), int(rate)
    if fs <= 0 or rate <= 0:
        raise ValueError("fs and rate must be positive")
    X = np.asarray(x, dtype=float)
    if X.ndim == 1:
        X = X[:, None]
    if X.ndim != 2:
        raise ValueError("x must be [n] or [n, ch]")
    if len(spans) != 2:
        raise ValueError("from_pilots needs two spans, the pilot before and the pilot after")
    (p0, p1), (q0, q1) = ((int(a), int(b)) for a, b in spans)
    n = X.shape[0]
    for a, b in ((p0, p1), (q0, q1)):
        if not 0 <= a < b <= n:
            raise ValueError(f"span {a} to {b} is not inside the record of {n} frames")
    if not p1 <= q0:
        raise ValueError("the first pilot's span must end before the second's starts")
    names = ["L", "R"] if X.shape[1] == 2 else [str(i) for i in range(X.shape[1])]
    ratios, centres, sigmas = [], [], []
    fitted_hum: List[float] = []
    near_hum: List[float] = []
    for a, b in ((p0, p1), (q0, q1)):
        chans = {nm: _Channel(X[a:b, i], fs) for i, nm in enumerate(names)}
        lines = [_M.Line(freq=float(pilot_hz), cycles=0, amp=1.0, phase=0.0, channel=nm) for nm in names]
        lines = [ln for ln in lines if ln.freq <= CUT_SHARE * fs / 2.0 and ln.freq <= rate / 2.0]
        if not lines:
            raise ValueError(f"a pilot at {pilot_hz} Hz is above what this capture or rate can carry")
        try:
            r0, _, strong, _ = _find_strong(lines, chans, _pilot_block(b - a, fs), rate)
        except Refused:
            raise Refused("pilot_missing", f"The capture holds no pilot strong enough to time between frames {a} "
                                           f"and {b}.", start=a, stop=b) from None
        m = b - a
        apart = interference_hz(fs, m, [float(pilot_hz) * r0])
        near_hum += [h for h in interference_hz(fs, m, []) if h not in apart]
        every = [float(pilot_hz) * r0] + interference_hz(fs, 1, [])
        models = []
        for nm in names:
            mine = [(ln, v) for ln, v in strong if ln.channel == nm]
            if mine:
                hum = _as_found(chans[nm], apart, [(ln.freq * r0, v) for ln, v in mine], every)
                models.append(_Model(chans[nm].x, [ln for ln, _ in mine], [True] * len(mine), hum))
        b1, _, _ = _gauss_newton(models, fs, (m - 1) / 2.0, m, r0, False)
        ratios.append(b1)
        centres.append((a + (m - 1) / 2.0) / fs)
        local = _M.ClockFit(fs, rate, (0.0, b1, 0.0))
        best = max(models, key=lambda md: float(np.std(md.x)))
        fitted_hum += [float(h) for h in best.hum]
        # (the pilots' check holds their phases, read with those lines at their nominal places, against this scatter
        # [design 7.3; dac.pathcheck.pilot_phases]: so it is read with them there too)
        bp = block_phases(best.x, fs, float(pilot_hz), local, _pilot_block(m, fs), interference=apart)
        sigmas.append(float(np.sqrt(np.mean(bp["time_s"] ** 2))))
    (r1, r2), (s1, s2) = ratios, centres
    g = (r2 - r1) / (s2 - s1)
    a1, a2 = r1 - g * s1, g / 2.0
    gap = s2 - s1
    bound = abs(r2 - r1) * gap * PILOT_DRIFT_SHARE
    sigma = math.sqrt(bound * bound + (sigmas[0] ** 2 + sigmas[1] ** 2) / 2.0)
    moved = (r2 - r1) * 1e6
    note = f"The ratio moved {_text.num(moved, 'ppm', signed=True)} between the pilots, {_text.num(gap, 's')} apart."
    f = float(pilot_hz)
    return FitReport(_M.ClockFit(fs, rate, (0.0, a1, a2), sigma, "pilots"), math.nan, f, (f,),
                     tuple(sorted(set(fitted_hum))), tuple(sorted(set(near_hum))), note=note)


def _pilot_block(frames: int, fs: int) -> float:
    """Blocks for a pilot's own scatter: the 0.17 s of [design 7.3], or a fifth of the span when it is shorter than
    0.85 s (the program's own choice)."""
    return min(0.17, frames / fs / 5.0)


# ------------------------------------------------------------------------------------------------------ alignment

def align(sent: np.ndarray, got: np.ndarray, most: int) -> int:
    """The whole number of frames by which got lags sent (got[k] = sent[k - lag]), from |lag| <= most, by FFT
    cross-correlation [design 8.5]: alignment by zero crossings fails on noisy signals [AP 2700 pp. 278-279, 289-290].
    Cross-correlation by FFT is a textbook technique. Both are taken
    with their means off; [n, ch] arrays sum the channels' correlations. The largest correlation in size wins, so an
    inverted path aligns too (polarity is a check of its own)."""
    s = np.asarray(sent, dtype=float)
    g = np.asarray(got, dtype=float)
    if s.ndim == 1:
        s = s[:, None]
    if g.ndim == 1:
        g = g[:, None]
    if s.ndim != 2 or g.ndim != 2 or s.shape[1] != g.shape[1]:
        raise ValueError("sent and got must both be [n] or [n, ch] with the same channels")
    most = int(most)
    if most < 0:
        raise ValueError("most must not be negative")
    if len(s) < 2 or len(g) < 2:
        raise ValueError("align needs two frames or more of each")
    s = s - s.mean(axis=0)
    g = g - g.mean(axis=0)
    nfft = 1 << int(math.ceil(math.log2(len(s) + len(g) + 2 * most)))
    corr = np.fft.irfft((np.fft.rfft(g, nfft, axis=0) * np.conj(np.fft.rfft(s, nfft, axis=0))).sum(axis=1), nfft)
    lags = np.arange(-most, most + 1)
    vals = np.abs(corr[lags % nfft])
    return int(lags[int(np.argmax(vals))])
