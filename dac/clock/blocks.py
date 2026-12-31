"""Every record checked block by block against the clock fit [design 7.3], the smallest slip it could have shown, the
pilots' check for signals with no tone to time [design 7.3, 8.5], and the gate on what the fit leaves [design 8.4].

These checks are the program's own [design 7.3, 8.4]: no standard or paper describes them. The design's text is
followed with two corrections from its errata: the gate's threshold is a point of the chi-square distribution for the
degrees of freedom the record leaves, not a fixed multiple of the predicted scatter [design errata E16]; and a part
with no tone strong enough to time is timed by the pilots either side of it [design errata E19]. The statistics they
use are textbook ones, named where they are used (Wilson and Hilferty's approximation to the chi-square point,
Satterthwaite's degrees of freedom); the leakage a timing scatter implies, 20 log10(2 pi f sigma), is [design 8.4]'s
figure, the small-angle phase-modulation result that [Dunn AN-5 p. 23, eq. 9] gives for a pair of jitter sidebands.

The scatter a tone's own level and noise predict [design 7.3]. A tone of RMS level S in noise of density n, read over a
block of T seconds, has a phase that scatters by n / (S sqrt(2T)) radians; between two blocks by sqrt(2) times that; in
time, divided by 2 pi f. For scale [design Appendix B], blocks of 0.17 s on a 2 V DAC at 997 Hz: 0.006 ns at full level,
2.2 ns at -60 dB from the analyzer's noise alone, 8.9 ns with a DAC of 110 dB, 22 ns at -80 dB.

The block check [design 7.3]. Each block's tone is fitted for level and phase on the fit's clock
(dac.clock.fit.block_phases, the signal's other strong lines fitted alongside, the lines on other clocks taken off
first). Its departure is read against the fit (ratio and drift), never against the record's median, which a drift inside
the range of [design T3] moves by more than 5 ns. The threshold is BLOCK_SCATTER_TIMES times the predicted scatter
between blocks, or BLOCK_FLOOR_S if that is larger (SINGLE_CLOCK_SPAN_S over the record for a loopback self-check, one
clock).

A fit made over the same record takes part of a slip into its ratio and drift, which would leave every block off by a
smooth curve. So, to find events, the departures are modelled as the fit's own small correction (a constant, a slope and
a curve in time, refined on the blocks) plus events: a lasting step between two blocks (a slip: frames lost or played
twice) or one block off and back (a glitch). Events are taken one at a time, the one that explains most first, judged by
their amplitude in that joint model (over the threshold, and no more than AMP_OVER_RAW the record's own movement there),
and tried only where the record moves abruptly: by over the threshold and ABRUPT_TIMES the movement elsewhere, between
neighbours or across one block. A slip inside a block splits its step into two parts, each of which may be under the
threshold, so two steps either side of a block are also tried together, judged on their sum (with two blocks read beyond
them on each side, where the curve can't take them in). Blocks are then judged against the fit as given, the constant
and the events alone taken off (the curve only helps place events): any block off by more than the threshold that no
event explains is a departure, and the word is "cannot tell" (a wandering clock, or a fit borrowed from elsewhere that
is off for this record; the gate of [design 8.4] speaks to the clock). A block whose level falls away from the blocks
round it (frames zeroed: a dropout) is a gap; the fit carries no level, so the level is read against the median of the
LEVEL_SPAN_BLOCKS round it, which slow drift moves alike. A slip that falls inside a block leaves that block between the
two sides (and often low in level): the slip is placed in that block. At either end of the record a gap whose timing is
off the rest may be a slip or a gap whose other side the record doesn't hold: it is reported as a block that differs
from its neighbours in level and timing, without a frame count.

Lines on other clocks ([design 8.3]: mains multiples, the USB frame rates) are taken off first, fitted over the whole
record with the tone free in each block (hum_removed), not held fixed as block_phases' own `interference` does: a slip
or a dropout changes the tone from block to block, and a fit that holds it fixed puts what it can't explain into the
1 kHz line 3 Hz from 997 Hz, which then beats across every block. When anything is flagged the record is read again:
without those lines first, for a timing model the events alone explain; then the fit is refined by the blocks' own slope
and curve with the events taken out (a fit made over the same record takes part of a slip into its ratio and drift:
three frames played twice moved one by 67 ppm), the disturbed blocks are left out of the lines' fit, and the record is
read with them again. A record whose only flags are departures keeps the fit as given: the gate reads sigma against it.
Where the reading without the lines finds nothing, or no break where the reading with them did, it is the lines' fit
that made the flags, and the reading without them stands.

The words [design 7.3]: "failed" when a block is flagged as a slip, a gap or a glitch; "cannot tell" when the smallest
slip the record could have shown is more than one frame of the DAC's rate (20.8 us at 48 kHz) [design 7.3], or when the
record departs from the fit too smoothly to tell; "confirmed" when nothing is flagged and a slip of one frame would have
shown. A lost frame stays six times over the scatter down to about -112 dB re full scale at 997 Hz and -84 dB at 41 Hz
on a 2 V DAC of 110 dB; but a slip right at the threshold is found only about half the time, so the smallest slip the
record could have shown is taken SLIP_SEEN_MARGIN scatters over it; and it holds wherever the slip falls: half way into
either end block only half its step shows, and a fit made from the record takes part of a lasting step, so it is scaled
by how far over the threshold a slip must be at its worst place (_weakest_place: twice, with a fit made elsewhere; one
frame at 48 kHz: down to about -103 dB at 997 Hz). No slip within half a block of either end of the blocks is vouched
for: less than half of it shows there, however large (the program's own). Each flag carries its time since the last
change of rate where that is known. Blocks read from the record's start leave up to a block at its end unread, so a
record they don't fail is read again in blocks that end where it ends: it is confirmed only when that reading confirms
it too, fails when either finds a slip, and where both confirm carries the larger of their smallest slips. A periodic
signal's blocks start where its cycle is flattest and move by whole cycles only, so up to a cycle at each end lies
outside them; the report says how much (BlockReport.unread_s) (the program's own).

A DSD record is band-limited first (block_check's band_limited). A 1-bit stream's own noise rises steeply over 20 kHz, and
a block's fit has no window: noise far from the tone leaks into each block's phase, while the scatter it is held against
is worked out from the noise beside the tone (noise_density, through a window). A tone 60 dB down on a stream whose noise
stood 35 dB under 0 dB SA-CD scattered by hundreds of nanoseconds against 5 predicted, and a sound record was flagged. So
what lies over the audio band is taken off the whole record (_band_limited) before its blocks are cut, and their phases
and the scatter are read from the same record. A PCM record is read as captured (the program's own).

The gate [design 8.4]. sigma, the RMS of the blocks' timing against the fit, is compared with the scatter the tone
predicts, and only the excess counts, taken in power. Read over few blocks, sigma squared scatters as a chi-square with
few degrees of freedom, so an excess counts only where sigma squared stands over the point of that distribution a clean
clock passes once in 1 / GATE_FALSE_ALARM readings (seen_share: 0.6 of the scatter with 60 blocks, the figure of
[design 8.4], which sets that rate at about 1 in 37; 1.09 with 5) [design errata E16]. A clock fit made from the record
itself (block_check's `fitted`, the usual case: a part timed by its own lines) took its ratio and drift from the same
errors the blocks hold, so sigma squared keeps less of their scatter and has fewer degrees of freedom (five blocks keep
about 2.2 to 2.6 of it, not 4): the gate's point takes both (BlockReport.kept and dof). The predicted scatter takes in
what fitting the lines on other clocks beside the tone costs (_hum_fit): over a short record the 1 kHz USB line 3 Hz
from 997 Hz takes part of each block's tone with it. A reading is a dash when the excess is over GATE_EXCESS_MAX_S (a
clock being steered: adaptive-mode USB, wireless links), or when the leakage the excess implies at the tone in use is
within GATE_MARGIN_DB of the figure reported and falls inside that figure's band [design 8.4; both are settings whose
defaults the bench confirms, design 15.2]. The readings about the clock [design 10.2 X14, X15, X18] are never gated. A
dash always carries sigma and the leakage under the label "clock, DAC plus analyzer", so a DAC with a poor clock is
reported as that.

This module shares nothing with the simulated DAC (dac.sim) [design 13.1, from its review L].
"""
from __future__ import annotations

import dataclasses
import functools
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import filters as _FL
from dac import model as _M
from dac import spectra as _S
from dac import text as _text
from dac import thresholds as _T
from dac.clock import fit as _F

# --- Labels [design 8.4] ----------------------------------------------------------------------------------------------
CLOCK_LABEL = "clock, DAC plus analyzer"   # [design 8.4]: what the fit leaves is labelled so, never noise or distortion

# --- The block check [design 7.3] -------------------------------------------------------------------------------------
MIN_BLOCKS = 4                 # fewer blocks than this can't tell a step from the fit's own slope and curve
ABRUPT_TIMES = 3.0             # an event is abrupt when its jump is this many times the median movement between
                               # blocks elsewhere; a wandering clock moves alike everywhere and is not taken for slips
MAX_PASSES = 4                 # readings of the record at most: the first, then with the fit refined and the disturbed
                               # blocks left out of the hum's fit, until nothing more moves
REFINE_SHARE = 10.0            # the fit is refined when its correction moves the record's timing by more than the
                               # threshold over this
MAX_EVENTS = 8                 # more events than this in one record: a clock moving too much to tell slips from it
SLIP_SEEN_MARGIN = 2.0         # an assumption, the program's own: the smallest slip the record could have shown is the
                               # threshold's six scatters plus this many more (or the floor). A slip right at the
                               # threshold is found about half the time, since its amplitude scatters as the blocks do;
                               # two more keep a slip the word "confirmed" vouches for found every time. It moves the
                               # "cannot tell" of [design 7.3] for one frame at 48 kHz from about -112 to -110 dB at
                               # 997 Hz, before the worst place for a slip (_weakest_place) takes it to about -103 dB
SLIP_PLACES = tuple(i / 16.0 for i in range(16))   # where in each block a slip is placed for the smallest slip the
                               # record could show (_weakest_place): its edge and every 16th of the way in. With a fit
                               # made from the record what a slip needs changes along a block: on four blocks a slip a
                               # third of the way into the second needs about 36 thresholds, a quarter of the way in 14
SLIP_REFINE = 1.25             # and round each place tried that set the worst so far, within this of the worst found,
                               # the slip is moved to the worst place between its neighbours (golden section)
SLIP_REFINE_TO = 1.0 / 1024.0  # to this share of a block
SLIP_SHARES = tuple(1.25 ** i for i in range(1, 20))   # the thresholds a slip is tried at there, 1.25 to 69 of them
SLIP_EDGE_BLOCKS = 4           # the blocks at each end where a slip is tried in every one
SLIP_INNER_BLOCKS = 12         # and the blocks between them where it is tried, spread evenly
TRY_SHARE = 1.0                # an event is tried where the record moves by this share of the threshold (between
                               # neighbours or across one block), and taken on its amplitude in the joint model; the
                               # curve inflates the amplitude of a step near either end, so the raw movement must
                               # stand over the threshold too, or a gently wandering clock reads as slips there
AMP_OVER_RAW = 1.5             # an event's amplitude in the joint model may be at most this many times the record's own
                               # movement where it lies: a step's is about that movement, but near either end the curve
                               # can swell a step's amplitude to fit a smooth wander, which no slip does
BESIDE_SHARE = 1.0 / 3.0       # a second step beside one already taken, the same way, needs only this share of the
                               # threshold (twice the scatter between blocks): the two are one slip inside the block
                               # between them, which reads between the two sides (a one-frame slip half way into a block
                               # leaves two half steps). It only places the slip in its block and counts its frames
BLOCK_LEVEL_FLOOR_DB = 0.05    # an assumption, the program's own: [design 7.3] gives no level threshold for a block. A
                               # gap is a block more than six times its predicted scatter, or this, off the level of the
                               # blocks round it: 2.5 times the 0.02 dB a reading repeats to over half a minute
                               # [design 7.3, from the bench], so a level that drifts or breathes never fails a stream;
                               # the 0.01 dB of [design 7.4] is a test of steadiness between blocks, not of a dropout.
                               # 1 % of a block zeroed reads -0.09 dB
LEVEL_SPAN_BLOCKS = 5          # a block's level is read against the median of this many blocks round it (kept inside
                               # the record at its ends): slow drift moves them alike, and a gap of one or two doesn't
                               # move their median
DENSITY_WINDOW = "hann"        # the noise round the tone, read from each block's remainder
DENSITY_SPAN_BINS = _F.DENSITY_SPAN_BINS    # bins either side of the tone read for the noise round it
DENSITY_HARMONICS = 10         # the tone's and other lines' multiples left out of the noise as well

SHORT_BLOCK_MIN_CYCLES = 4.0   # a record holding fewer than MIN_BLOCKS blocks of block_s is read in MIN_BLOCKS shorter
                               # blocks, each a whole number of the tone's cycles, as long as each holds this many
                               # cycles of the lowest line fitted in it (an assumption: [design 7.3] gives 0.17 s only
                               # for scale; a reading of 0.25 s of 1 kHz is a record of 0.43 s, two blocks of 0.17 s,
                               # which could not be checked at all)
COINCIDENT_TURNS = 0.1         # [design 7.3, 8.3]: a line on another clock within one bin of the record of a signal
                               # line is left in it only where it turns by no more than this share of a cycle against it
                               # over the whole record, so it moves every block nearly alike; one that turns further
                               # beats through the blocks and is fitted beside the tone (an assumption: [design 8.3]
                               # says only "within the fit's resolution")
ALIGN_BINS = 64                # a periodic signal's blocks start where its cycle is flattest: the cycle read in this
                               # many places (block_check's `own`). This and the constants above with no section are
                               # the program's own choices

# --- The gate [design 8.4] --------------------------------------------------------------------------------------------
GATE_REF_BLOCKS = 60           # [design 8.4]: the block count its figure of what can be seen is stated for
# GATE_FALSE_ALARM, the chance that a clean clock's sigma, over the scatter of a variance read from few blocks, is taken
# for an excess per reading, is set after seen_share below from the figure of [design 8.4]: the rate at which the gate
# sees nothing under GATE_MIN_SEEN (0.6) of the scatter with GATE_REF_BLOCKS blocks, about 1 in 37. The threshold is
# that point of the chi-square distribution of sigma squared, for the degrees of freedom the record leaves
# (BlockReport.dof), as [design errata E16] has it in place of the design's fixed multiple

FLAG_KINDS = ("slip", "gap", "glitch", "departure")   # a flagged block's kind
HARD_KINDS = FLAG_KINDS[:3]    # flags that fail the record: the stream broke; a departure alone can only "cannot tell"


# ------------------------------------------------------------------------------------------------------------ figures

def normal_quantile(p: float) -> float:
    """The point of the standard normal distribution with probability p below it (0 < p < 1), by bisection on
    math.erfc: numpy has no inverse, and the gate needs one figure per reading. Textbook statistics."""
    p = float(p)
    if not 0.0 < p < 1.0:
        raise ValueError("p must lie between 0 and 1")
    lo, hi = -40.0, 40.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if 0.5 * math.erfc(-mid / math.sqrt(2.0)) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-13:
            break
    return 0.5 * (lo + hi)


def chi2_quantile(dof: float, p: float) -> float:
    """The point of the chi-square distribution with dof degrees of freedom (any positive number) that has
    probability p below it, by Wilson and Hilferty's cube-root approximation (E. B. Wilson and M. M. Hilferty, "The
    distribution of chi-square", Proc. Natl. Acad. Sci. 17, 1931): dof (1 - 2/(9 dof) +
    z sqrt(2/(9 dof)))^3 with z the normal point. Within a few per cent at 1 in 20 and 1 in 1000 from one degree of
    freedom up; at 1 in 1000 it errs high (10.83 exact against 11.2 at one degree), which only makes the gate slower to
    fire."""
    v = float(dof)
    if not v > 0:
        raise ValueError("the degrees of freedom must be above 0")
    z = normal_quantile(p)
    a = 2.0 / (9.0 * v)
    return v * max(1.0 - a + z * math.sqrt(a), 0.0) ** 3


def predicted_scatter_s(tone_rms_v: float, density_v_rthz: float, block_s: float, freq_hz: float,
                        between: bool = True) -> float:
    """The timing scatter that [design 7.3] predicts for a tone of RMS level tone_rms_v (volts) in noise of
    density_v_rthz (V per
    root hertz) read over blocks of block_s seconds: n / (S sqrt(2T)) radians for one block against the fit, sqrt(2)
    times that between two blocks (between=True), over 2 pi f in seconds. Infinite for a tone of no level."""
    s, n, t, f = float(tone_rms_v), float(density_v_rthz), float(block_s), float(freq_hz)
    if not t > 0 or not f > 0 or n < 0:
        raise ValueError("block_s and freq_hz must be positive, the density not negative")
    if not s > 0:
        return math.inf
    rad = n / (s * math.sqrt(2.0 * t))
    if between:
        rad *= math.sqrt(2.0)
    return rad / (2.0 * math.pi * f)


def leakage_dbc(freq_hz: float, sigma_s: float) -> float:
    """The leakage a timing scatter sigma_s implies for a tone at freq_hz [design 8.4]: 20 log10(2 pi f sigma) dBc in
    all, spread close to the tone, the pair of sidebands of RMS jitter sigma [Dunn AN-5 p. 23, eq. 9]. 0.16 ns gives
    -120 dBc at 997 Hz; 0.05 ns -104 dBc at 20 kHz. -inf for no scatter."""
    v = 2.0 * math.pi * float(freq_hz) * float(sigma_s)
    if math.isnan(v):
        return math.nan
    if v <= 0:
        return -math.inf
    return 20.0 * math.log10(v)


def _t(s: float, signed: bool = False) -> str:
    """A time in words, in the unit that suits it."""
    s = float(s)
    if not math.isfinite(s):
        return _text.DASH
    a = abs(s)
    if a >= 1e-3:
        return _text.num(s * 1e3, "ms", signed=signed)
    if a >= 1e-6:
        return _text.num(s * 1e6, "µs", signed=signed)
    if a and a < 1e-9:                          # under 1 ns in ps, as app.dacviews' rows print the same scatter
        return _text.num(s * 1e12, "ps", signed=signed)
    return _text.num(s * 1e9, "ns", signed=signed)


def _f(v) -> Optional[float]:
    if v is None:
        return None
    v = float(v)
    return v if math.isfinite(v) else None


# ------------------------------------------------------------------------------------------------- the noise density

def noise_density(x: np.ndarray, fs: int, freq_hz: float, fit: _M.ClockFit, block_s: float = 0.17, *,
                  others: Sequence[float] = (), avoid_hz: Sequence[float] = ()) -> float:
    """The noise density round the tone (V per root hertz), read from the record's remainder: each block's tone,
    other lines and DC fitted on the fit's clock and taken off, the remainder's Hann spectrum read over
    DENSITY_SPAN_BINS either side of the tone, every line's lobe (the lines' multiples and avoid_hz, Hz on the
    analyzer's clock, too) left out. The median over those bins, put back to a mean for noise (a power's median is
    ln 2 of its mean), then the median over the blocks, so a block a slip or a dropout disturbs does not raise it.
    The density's scaling is [Heinzel 2002, §9]'s; the rest is the program's own."""
    x = np.asarray(x, dtype=float)
    fs = int(fs)
    f = float(freq_hz)
    blk = int(round(block_s * fs))
    nb = len(x) // blk if blk > 0 else 0
    if blk < 16 or nb < 1:
        raise ValueError(f"a record of {len(x)} frames holds no block of {block_s} s")
    freqs = np.array([f] + [float(o) for o in others if float(o) > 0 and abs(float(o) - f) > 1e-9 * f])
    k = np.arange(nb * blk, dtype=float)
    cyc = fit.dac_time(k)[:, None] * freqs[None, :]
    th = 2.0 * math.pi * (cyc - np.floor(cyc))
    p = 2 * len(freqs) + 1
    M = np.concatenate([np.cos(th), np.sin(th), np.ones((len(k), 1))], axis=1).reshape(nb, blk, p)
    xx = x[:nb * blk].reshape(nb, blk)
    G = np.einsum("bkp,bkq->bpq", M, M)
    h = np.einsum("bkp,bk->bp", M, xx)
    coef = np.einsum("bpq,bq->bp", np.linalg.pinv(G), h)
    rem = xx - np.einsum("bkp,bp->bk", M, coef)
    w = _S.window(DENSITY_WINDOW, blk)
    s2 = float(np.mean(w * w))
    pwr = (2.0 / (blk * blk * s2)) * np.abs(np.fft.rfft(rem * w, axis=1)) ** 2      # V^2 per bin, power-correct
                                                                                    # [Heinzel 2002, §9]
    bin_hz = fs / float(blk)
    dens2 = pwr / bin_hz                                                            # V^2 per Hz (as spectra.density)
    guard = _S.LOBE_BINS[DENSITY_WINDOW] + 2
    kc = int(round(f * fit.a[1] / bin_hz))
    idx = np.arange(max(0, kc - DENSITY_SPAN_BINS), min(dens2.shape[1] - 1, kc + DENSITY_SPAN_BINS + 1))
    keep = idx > guard
    lines = [m * g * fit.a[1] for g in freqs for m in range(1, DENSITY_HARMONICS + 1)] + [float(a) for a in avoid_hz]
    for g in lines:
        keep &= np.abs(idx - g / bin_hz) > guard
    if not keep.any():
        keep = idx > guard
    vals = dens2[:, idx[keep]]
    if vals.shape[1] == 0:
        raise ValueError("no bins round the tone are free of lines to read the noise from")
    per_block = np.median(vals, axis=1) / math.log(2.0)
    return float(math.sqrt(float(np.median(per_block))))


# ------------------------------------------------------------------------------------------- lines on other clocks

HUM_CHUNK = 1 << 15            # capture frames per chunk of the lines' normal equations


def _hum_cols(u: np.ndarray, hum: np.ndarray) -> np.ndarray:
    """cos, sin, u cos, u sin of each line on the analyzer's clock at times u (s from the record's centre): as
    dac.clock.fit fits them, the slope taking in their own clock being off by a little."""
    cyc = u[:, None] * hum[None, :]
    th = 2.0 * math.pi * (cyc - np.floor(cyc))
    c, s = np.cos(th), np.sin(th)
    return np.concatenate([c, s, u[:, None] * c, u[:, None] * s], axis=1)


def hum_removed(x: np.ndarray, fs: int, freqs: Sequence[float], fit: _M.ClockFit, block_s: float,
                hum: Sequence[float], *, leave_out: Sequence[int] = ()) -> np.ndarray:
    """x (its whole blocks) with the lines on other clocks taken off [design 8.3]. The program's own method. They are
    fitted over the whole record, as
    dac.clock.fit.block_phases does, but with the tone, the other lines at freqs (Hz, DAC grid) and the DC free in
    each block of block_s: a slip or a dropout changes the tone from one block to the next, and a fit that holds the
    tone fixed over the record puts what it can't explain into the 1 kHz USB line 3 Hz from 997 Hz, which then beats
    across every block. Blocks in leave_out (indices) are left out of the fit, and the lines are taken off them too."""
    return _hum_fit(x, fs, freqs, fit, block_s, hum, leave_out=leave_out)[0]


def _fit_terms(nb: int, blk: int, fitted: int, share: float,
               span: Optional[Tuple[int, int]]) -> Optional[np.ndarray]:
    """What a fit made from the record itself takes of its blocks' scatter (nb x nb, in units of one block's variance):
    share blk BX G^-1 BX', with X the fit's phase and its `fitted` timing terms (1: the ratio; 2: and the drift) at
    every capture frame of the span the fit was made over (span: the offset of the first block's first frame in it,
    and its length in frames; the blocks themselves when None), G = X'X over that span and BX each block's mean of X.
    With each frame's phase error alike, a least-squares fit of those terms has covariance G^-1 per frame's variance,
    and takes BX G^-1 BX' of the blocks' errors with it; where only a share of the fit's timing came from the tone read
    here (the same tone on two channels), the rest of it is independent of the blocks, and the cost is that share of
    it. None when the fit took nothing from the record (a fit made elsewhere): no matrix of the blocks is built. The
    linearisation is the program's own; it feeds the gate's degrees of freedom [design errata E16]."""
    if fitted <= 0 or not share > 0 or nb < 1:
        return None
    off, n = (0, nb * blk) if span is None else (int(span[0]), int(span[1]))
    n = float(max(n, off + nb * blk))
    m = 1 + int(fitted)
    # sums over the span of u^p, u = (k - kc) / n: the odd ones vanish
    sums = [n, 0.0, (n * n - 1.0) / (12.0 * n), 0.0, (n * n - 1.0) * (3.0 * n * n - 7.0) / (240.0 * n ** 3)]
    G = np.array([[sums[i + j] for j in range(m)] for i in range(m)])
    c = (off + np.arange(nb) * blk + (blk - 1) / 2.0 - (n - 1.0) / 2.0) / n
    BX = np.stack([np.ones(nb), c, c * c + (blk * blk - 1.0) / (12.0 * n * n)], axis=1)[:, :m]
    return float(share) * blk * (BX @ np.linalg.solve(G, BX.T))


def _plain_dof(nb: int, F: Optional[np.ndarray]) -> Tuple[float, float]:
    """(degrees of freedom, blocks kept) of sigma squared over nb blocks of independent errors, the record's own
    phase taken off and F (_fit_terms) taken by the fit: blocks - 1 and blocks - 1 when F is nothing (None)."""
    if nb < 2 or F is None or not np.any(F):
        return float(max(nb - 1, 0)), float(max(nb - 1, 0))
    P = np.eye(nb) - 1.0 / nb
    CP = P @ (np.eye(nb) - F) @ P
    tr = float(np.trace(CP))
    if not tr > 0:
        return 1.0, 0.0          # the fit took all of it: the gate can see nothing
    return float(min(max(tr * tr / float(np.sum(CP * CP)), 1.0), nb - 1)), tr


def _hum_fit(x: np.ndarray, fs: int, freqs: Sequence[float], fit: _M.ClockFit, block_s: float,
             hum: Sequence[float], *, leave_out: Sequence[int] = (), fitted: int = 0, share: float = 1.0,
             span: Optional[Tuple[int, int]] = None) -> Tuple[np.ndarray, float, float, float]:
    """hum_removed, with what fitting the lines costs the tone's block phases: (x with them taken off, the inflation
    of the scatter's variance, the degrees of freedom of sigma squared, the blocks it keeps: its expectation over the
    one-block scatter squared, blocks - 1 when nothing but the record's own phase is taken off).

    The lines are fitted jointly with the tone free in each block, so each block's tone is read less surely than
    [design 7.3]'s n / (S sqrt(2T)) says, and the blocks' errors are no longer independent: a line a few hertz from the
    tone (the 1 kHz USB frame rate 3 Hz from 997 Hz) looks, over a short record, much like the tone's phase turning from
    block to block. Under white noise the cost is exact: the tone's coefficients in blocks b and c have the covariance
    s^2 ((T_b'T_b)^-1 [b = c] + K_b A^-1 K_c'), with K_b = (T_b'T_b)^-1 T_b'H_b and A the lines' normal matrix with the
    tones taken out (as below). Averaged over the tone's phase, and with the record's own phase taken off (sigma is read
    against it), the variance of sigma squared's sum grows by the trace ratio (the inflation) and its degrees of freedom
    follow Satterthwaite's (tr C)^2 / tr(C^2) (F. E. Satterthwaite, "An approximate distribution of estimates of
    variance components", Biometrics Bulletin 2, 1946). With no lines both are as for independent blocks:
    1 and blocks - 1. A fit made from the record itself (fitted, share and span as _fit_terms takes them) takes its
    ratio and drift from the same errors: that part (_fit_terms) comes off the covariance too, which lowers both the
    degrees of freedom and the blocks kept (five blocks with the ratio and drift fitted over them keep about 2.2 of
    their scatter, not 4). The derivation is the program's own; it feeds the gate's degrees of freedom
    [design errata E16]."""
    x = np.asarray(x, dtype=float)
    fs = int(fs)
    blk = int(round(block_s * fs))
    nb = len(x) // blk
    x = x[:nb * blk]
    hz = np.array([float(h) for h in hum], dtype=float)
    F = _fit_terms(nb, blk, fitted, share, span)
    plain = (x.copy(), 1.0) + _plain_dof(nb, F)
    if not len(hz) or nb < 1:
        return plain
    fr = np.array([float(g) for g in freqs], dtype=float)
    nf = len(fr)
    n = nb * blk
    kc = (n - 1) / 2.0
    nh = 4 * len(hz)
    A = np.zeros((nh, nh))
    r = np.zeros(nh)
    K = np.zeros((nb, 2, nh))                 # the tone's cos and sin rows of (T'T)^-1 T'H, per block
    base = np.zeros(nb)                       # the tone's own variance per block, s^2 units, without the lines
    skip = set(int(i) for i in leave_out)
    per = max(1, HUM_CHUNK // blk)
    for j0 in range(0, nb, per):
        j1 = min(nb, j0 + per)
        k = np.arange(j0 * blk, j1 * blk, dtype=float)
        cyc = fit.dac_time(k)[:, None] * fr[None, :]
        th = 2.0 * math.pi * (cyc - np.floor(cyc))
        Tm = np.concatenate([np.cos(th), np.sin(th), np.ones((len(k), 1))], axis=1).reshape(j1 - j0, blk, -1)
        Hm = _hum_cols((k - kc) / fs, hz).reshape(j1 - j0, blk, nh)
        xx = x[j0 * blk:j1 * blk].reshape(j1 - j0, blk)
        TT = np.einsum("bkp,bkq->bpq", Tm, Tm)
        TH = np.einsum("bkp,bkq->bpq", Tm, Hm)
        iTT = np.linalg.pinv(TT)
        KK = np.einsum("bpq,bqh->bph", iTT, TH)
        K[j0:j1] = KK[:, [0, nf], :]
        base[j0:j1] = 0.5 * (iTT[:, 0, 0] + iTT[:, nf, nf])
        keep = np.array([b not in skip for b in range(j0, j1)])
        if not keep.any():
            continue
        Hm, xx, TH, iTT, Tm = Hm[keep], xx[keep], TH[keep], iTT[keep], Tm[keep]
        Tx = np.einsum("bkp,bk->bp", Tm, xx)
        A += np.einsum("bkp,bkq->pq", Hm, Hm) - np.einsum("bqp,bqr,brs->ps", TH, iTT, TH)
        r += np.einsum("bkp,bk->p", Hm, xx) - np.einsum("bqp,bqr,br->p", TH, iTT, Tx)
    d = np.sqrt(np.abs(np.diag(A)))
    d[d == 0] = 1.0
    c = np.linalg.lstsq(A / d[:, None] / d[None, :], r / d, rcond=1e-12)[0] / d
    out = x.copy()
    for a in range(0, n, HUM_CHUNK):
        z = min(n, a + HUM_CHUNK)
        out[a:z] -= _hum_cols((np.arange(a, z, dtype=float) - kc) / fs, hz) @ c
    if nb < 2:
        return out, 1.0, 0.0, 0.0
    Ainv = np.linalg.pinv(A / d[:, None] / d[None, :], rcond=1e-12) / d[:, None] / d[None, :]
    mean_base = float(np.mean(base))
    H = 0.5 * np.einsum("bjh,hk,cjk->bc", K, Ainv, K)
    P = np.eye(nb) - 1.0 / nb
    # the inflation is the lines' cost on the blocks alone, wherever the fit came from
    tr_lines, tr0 = float(np.trace(P @ (H + np.diag(base)) @ P)), float(np.trace(P @ np.diag(base) @ P))
    if not (tr_lines > 0 and tr0 > 0 and mean_base > 0):
        return (out, 1.0) + _plain_dof(nb, F)
    inflation = max(tr_lines / tr0, 1.0)
    if F is not None and np.any(F):
        # what the lines add moves slowly from block to block (a line a few hertz off the tone), and a fit made from
        # the record takes its share of that as it would any slow wander: its phase, slope and curve over the blocks
        # (the rest of the fit's timing came from other lines, the same tone on the other channel; their errors are
        # independent of these blocks' and, taken to cost as much per unit of timing as this tone's, as timing_share
        # weighs them, add share (1 - share) of the projected cost: a quarter of it for two equal channels)
        Xb = _poly_base(np.arange(nb, dtype=float), False)[:, :1 + int(fitted)]
        Pi = Xb @ np.linalg.pinv(Xb)
        R = np.eye(nb) - float(share) * Pi
        H = R @ H @ R.T + float(share) * (1.0 - float(share)) * (Pi @ H @ Pi.T)
    C = H + np.diag(base)
    if F is not None:
        C -= mean_base * F
    CP = P @ C @ P
    tr = float(np.trace(CP))
    if not tr > 0:
        return out, inflation, 1.0, 0.0
    dof = tr * tr / float(np.sum(CP * CP))
    return out, inflation, float(min(max(dof, 1.0), nb - 1)), tr / (inflation * mean_base)


# --------------------------------------------------------------------------------------------------- the block report

@dataclass
class BlockReport:
    """The block check of one record [design 7.3]. deviations_s: each block's timing against the fit (s, positive where
    the DAC runs ahead); flagged: one dict per flagged block ({"block", "kind" (slip | gap | glitch | departure), "tS",
    "slipAtS", "stepS", "frames", "levelDb", "sinceChangeS", "words"}); threshold_s: the departure a block must exceed
    to be flagged; predicted_s: the scatter between two blocks the tone predicts ([design 7.3, Appendix B]'s figure);
    sigma_s: the RMS of deviations_s ([design 8.4], as ClockFit.sigma_s); smallest_slip_s: the smallest slip the record
    could have shown; frame_s: one frame of the DAC's rate; word: one of dac.model.WORDS; text: one or two plain
    sentences. hum_inflation: how much fitting the lines on other clocks beside the tone raised the predicted scatter's
    variance (already in predicted_s); dof: the degrees of freedom of sigma squared (blocks - 1 with no such lines,
    fewer when they tie the blocks together or the fit was made from the record itself), which the gate's threshold
    takes [design errata E16]; kept: the blocks sigma squared keeps, its expectation on a clean clock over the one-block
    scatter squared over blocks (blocks - 1 for a fit made elsewhere, fewer for one made from the record), which the
    gate's threshold takes too; fitted, fit_share: the fit's timing terms taken from the record itself and the share of
    them its tone gave, as block_check was told; coincident: the
    lines on other clocks left in the tone because they lie within the record's resolution of it and turn by no more
    than COINCIDENT_TURNS of a cycle against it over the record (Hz on the analyzer's clock); those that turn further
    are fitted beside it."""
    deviations_s: np.ndarray
    flagged: List[Dict[str, Any]]
    threshold_s: float
    predicted_s: float
    sigma_s: float
    smallest_slip_s: float
    frame_s: float
    word: str
    text: str
    freq_hz: float = 0.0
    block_s: float = 0.17
    rate: int = 0
    t_s: np.ndarray = field(default_factory=lambda: np.zeros(0))
    levels_v: np.ndarray = field(default_factory=lambda: np.zeros(0))
    density_v_rthz: float = math.nan
    single_clock: bool = False
    since_change_s: Optional[float] = None
    refined: bool = False          # the deviations are against the fit refined on the blocks (a slip pulled it)
    hum_inflation: float = 1.0
    dof: float = math.nan
    coincident: Tuple[float, ...] = ()
    unread_s: Tuple[float, float] = (0.0, 0.0)   # the record's start and end that no block read (s)
    kept: float = math.nan
    fitted: int = 0
    fit_share: float = 0.0
    band_limited: bool = False     # what lies over the audio band was taken off the record first (_band_limited)

    def __post_init__(self):
        if self.word not in _M.WORDS:
            raise ValueError(f"a block check's word is one of {', '.join(_M.WORDS)}, not {self.word!r}")

    @property
    def blocks(self) -> int:
        return int(len(self.deviations_s))

    @property
    def level_db(self) -> np.ndarray:
        """Each block's level against the median of the blocks' levels, dB."""
        lv = np.asarray(self.levels_v, dtype=float)
        if not len(lv):
            return lv
        ref = float(np.median(lv))
        with np.errstate(divide="ignore"):
            return 20.0 * np.log10(lv / ref) if ref > 0 else np.full(len(lv), math.nan)

    def gate(self, *, figure_db: Optional[float] = None, in_band: bool = True, about_clock: bool = False,
             excess_max_s: float = _T.GATE_EXCESS_MAX_S, margin_db: float = _T.GATE_MARGIN_DB) -> "Gate":
        """gate() on this record's sigma, predicted scatter, block count and tone."""
        return gate(self.sigma_s, self.predicted_s, self.blocks, self.freq_hz, figure_db=figure_db, in_band=in_band,
                    about_clock=about_clock, excess_max_s=excess_max_s, margin_db=margin_db,
                    dof=self.dof if math.isfinite(self.dof) else None,
                    kept=self.kept if math.isfinite(self.kept) else None)

    def to_json(self) -> Dict[str, Any]:
        """For Part.blocks and the [design 11.1] record: camelCase, NaN and infinities as null; the per-block lists are
        short (one figure a block) and kept."""
        return {"word": self.word, "text": self.text, "freqHz": _f(self.freq_hz), "blockS": _f(self.block_s),
                "blocks": self.blocks, "rate": int(self.rate), "thresholdS": _f(self.threshold_s),
                "predictedS": _f(self.predicted_s), "sigmaS": _f(self.sigma_s),
                "smallestSlipS": _f(self.smallest_slip_s), "frameS": _f(self.frame_s),
                "densityVRtHz": _f(self.density_v_rthz), "singleClock": bool(self.single_clock),
                "sinceChangeS": _f(self.since_change_s), "refined": bool(self.refined),
                "humInflation": _f(self.hum_inflation), "dof": _f(self.dof), "keptBlocks": _f(self.kept),
                "fitted": int(self.fitted), "fitShare": _f(self.fit_share),
                "coincidentHz": [float(h) for h in self.coincident],
                "unreadS": [_f(v) for v in self.unread_s],
                "deviationsS": [_f(v) for v in np.asarray(self.deviations_s, dtype=float)],
                "tS": [_f(v) for v in np.asarray(self.t_s, dtype=float)],
                "levelDb": [_f(v) for v in self.level_db],
                "flagged": [{k: (_f(v) if isinstance(v, float) else v) for k, v in fl.items()} for fl in self.flagged],
                "label": CLOCK_LABEL, **({"bandLimitHz": _FL.LOWPASS_EDGE_HZ} if self.band_limited else {})}


def _poly_base(t: np.ndarray, single_clock: bool) -> np.ndarray:
    """The fit's own correction on the blocks: a constant, and (two clocks) a slope and a curve in time."""
    if single_clock:
        return np.ones((len(t), 1))
    span = float(t[-1] - t[0]) if len(t) > 1 else 1.0
    u = (t - float(np.mean(t))) / (span if span > 0 else 1.0)
    return np.stack([np.ones(len(t)), u, u * u], axis=1)


def _level_round(lv: np.ndarray) -> np.ndarray:
    """Each block's level as the blocks round it have it: the median of LEVEL_SPAN_BLOCKS centred on it, the window
    kept inside the record at its ends (all the blocks when there are fewer)."""
    lv = np.asarray(lv, dtype=float)
    nb = len(lv)
    w = min(LEVEL_SPAN_BLOCKS, nb)
    out = np.empty(nb)
    for i in range(nb):
        a = min(max(0, i - w // 2), nb - w)
        out[i] = float(np.median(lv[a:a + w]))
    return out


# Why band_limited is, for the person: said beside the smallest slip a run could show (dac.pathcheck)
BAND_LIMIT_WORDS = ("In DSD recordings, everything above {edge} is filtered out before the tone is timed block by block. The DSD "
                    "stream's own noise is strongest there and would shift the timing of each block")


def _band_limited(x: np.ndarray, fs: int) -> Tuple[np.ndarray, int]:
    """(x with what lies over the audio band taken off, the frames cut from each of its ends): AES17's low-pass [AES17
    5.2.5] on the samples, flat to dac.filters.LOWPASS_EDGE_HZ (the band-edge the DSD in-band readings use) and
    LOWPASS_STOP_DB down from LOWPASS_STOP_HZ, as a linear-phase filter: a sinc times a Kaiser window, by
    the same 1974 formulas of Kaiser's as dac.meas.checks.chain_band_fir. It moves nothing in time, and only the frames
    it reads whole are given. A capture that reaches no higher than LOWPASS_STOP_HZ, or is shorter than the filter, is given as it is."""
    if fs / 2.0 <= _FL.LOWPASS_STOP_HZ:
        return x, 0
    a = _FL.LOWPASS_STOP_DB + 20.0 * math.log10(12.0)    # (designed 22 dB further down: its ripple in the band is the
    #                                                       same share, and the tone's gain then stays within 1e-4 of 1)
    half = int(math.ceil((a - 7.95) / (2.285 * 2.0 * math.pi * (_FL.LOWPASS_STOP_HZ - _FL.LOWPASS_EDGE_HZ) / fs) / 2.0))
    if len(x) <= 2 * half:
        return x, 0
    k = np.arange(-half, half + 1)
    cut = (_FL.LOWPASS_EDGE_HZ + _FL.LOWPASS_STOP_HZ) / fs                       # (the middle of the two, twice over fs)
    h = cut * np.sinc(cut * k) * np.kaiser(2 * half + 1, 0.1102 * (a - 8.7))
    return np.convolve(x, h / float(np.sum(h)), mode="valid"), half


def _events(t: np.ndarray, d: np.ndarray, inc: np.ndarray, thr: float, single_clock: bool):
    """The departures modelled as the fit's correction plus abrupt events, taken one at a time (see the module's
    docstring). The program's own method [design 7.3]. Returns (events [(kind "step" | "bump", index, amplitude s)],
    each included block against the fit as given less the constant and the events (NaN where not included), capped: True
    when MAX_EVENTS was reached, the fit's own correction as A0 + A1 s + A2 s^2 in capture seconds, every block against
    the fit less the constant and the events (gaps too))."""
    nb = len(d)
    rows = np.flatnonzero(inc)
    base = _poly_base(t, single_clock)
    cols: List[np.ndarray] = []
    events: List[Tuple[str, int, float]] = []
    capped = False

    def solve(extra):
        X = np.concatenate([base] + [c[:, None] for c in extra], axis=1)[rows]
        coef, *_ = np.linalg.lstsq(X, d[rows], rcond=None)
        return X, coef

    n = len(rows)
    while True:
        X, coef = solve(cols)
        r = d[rows] - X @ coef
        if len(events) >= MAX_EVENTS:
            capped = True
            break
        pinv = np.linalg.pinv(X)
        # the record's movement is read on the deviations less the events already taken, not less the curve, which
        # takes in part of a step it hasn't been told of. The movement elsewhere, between neighbours and across one
        # block: a wandering clock moves alike everywhere and is not taken for slips
        m = d[rows] - X[:, base.shape[1]:] @ coef[base.shape[1]:]
        jumps = np.abs(np.diff(m))
        jump_scale = float(np.median(jumps)) if len(jumps) else 0.0
        jumps2 = np.abs(m[2:] - m[:-2])
        jump2_scale = float(np.median(jumps2)) if len(jumps2) else jump_scale
        bumps = np.abs(m[1:-1] - 0.5 * (m[:-2] + m[2:])) if n > 2 else np.zeros(0)
        bump_scale = float(np.median(bumps)) if len(bumps) else 0.0
        best = None
        taken = {(kind, i) for kind, i, _ in events}
        steps_at = {i: a for kind, i, a in events if kind == "step"}
        # a lasting step between included rows q-1 and q (it starts at block rows[q])
        for q in range(1, n):
            b = int(rows[q])
            if ("step", b) in taken:
                continue
            c = (np.arange(nb) >= b).astype(float)[rows]
            # beside a step already taken (adjacent blocks, both read): together one slip inside the block between
            # (and, as for a pair, two blocks read beyond each of the two steps)
            side = []
            if b - 1 in steps_at and b - 2 not in steps_at and int(rows[q - 1]) == b - 1 and q >= 3 and q + 1 < n:
                side.append(steps_at[b - 1])
            if (b + 1 in steps_at and b + 2 not in steps_at and q + 2 < n and int(rows[q + 1]) == b + 1
                    and q >= 2):
                side.append(steps_at[b + 1])
            if side:
                best = _better(best, ("step", b), c, X, pinv, r, BESIDE_SHARE * thr, sign=side[0])
                continue
            # the jump between neighbours, or across one block either side: a slip inside a block splits its step
            # into two, and each is judged against the movement elsewhere over the same span
            # (across a block k only with two blocks read beyond it on each side, as for a pair)
            near = abs(m[q] - m[q - 1])
            across = 0.0
            if 2 <= q <= n - 3:
                across = abs(m[q + 1] - m[q - 1])
            if 3 <= q <= n - 2:
                across = max(across, abs(m[q] - m[q - 2]))
            if not ((near > TRY_SHARE * thr and near > ABRUPT_TIMES * jump_scale)
                    or (across > TRY_SHARE * thr and across > ABRUPT_TIMES * jump2_scale)):
                continue
            best = _better(best, ("step", b), c, X, pinv, r, thr, cap=AMP_OVER_RAW * max(near, across))
        # one block off and back
        for q in range(1, n - 1):
            if ("bump", int(rows[q])) in taken:
                continue
            o = abs(m[q] - 0.5 * (m[q - 1] + m[q + 1]))
            if o <= TRY_SHARE * thr or o <= ABRUPT_TIMES * bump_scale:
                continue
            c = (np.arange(nb) == rows[q]).astype(float)[rows]
            best = _better(best, ("bump", int(rows[q])), c, X, pinv, r, thr, cap=AMP_OVER_RAW * o)
        # a slip inside block b: steps either side of it, the same way, fitted together and judged on their sum. The
        # block reads between the two sides, so neither step alone need be over the threshold, and a single step
        # leaves the block on one side, which pulls its amplitude under the slip's
        # (two blocks read on each side at least: with one, the curve leaves the pair's amplitude nearly free)
        pair = None
        for q in range(2, n - 2):
            b = int(rows[q])
            if int(rows[q + 1]) != b + 1 or ("step", b) in taken or ("step", b + 1) in taken:
                continue
            across = abs(m[q + 1] - m[q - 1])
            if across <= TRY_SHARE * thr or across <= ABRUPT_TIMES * jump2_scale:
                continue
            C = np.stack([np.arange(nb) >= b, np.arange(nb) >= b + 1], axis=1).astype(float)[rows]
            Cp = C - X @ (pinv @ C)
            if np.linalg.matrix_rank(Cp) < 2:
                continue
            a = np.linalg.lstsq(Cp, r, rcond=None)[0]
            if a[0] * a[1] <= 0 or not thr < abs(a[0] + a[1]) <= AMP_OVER_RAW * across:
                continue
            gain = float(np.sum((Cp @ a) ** 2))
            if pair is None or gain > pair[2]:
                pair = (b, a, gain)
        # the pair is taken where nothing single is, or where both its parts stand out (else the single step is,
        # and a part beside it may follow on the next round)
        if pair is not None and (best is None or (float(np.min(np.abs(pair[1]))) > BESIDE_SHARE * thr
                                                  and pair[2] > best[2])):
            b, a, _ = pair
            for i, amp in ((b, float(a[0])), (b + 1, float(a[1]))):
                events.append(("step", i, amp))
                cols.append((np.arange(nb) >= i).astype(float))
            continue
        if best is None:
            break
        (kind, i), amp, _ = best
        events.append((kind, i, amp))
        cols.append((np.arange(nb) >= i).astype(float) if kind == "step" else (np.arange(nb) == i).astype(float))
    X, coef = solve(cols)
    # the amplitudes as the joint fit gives them, once every event is in
    amps = coef[base.shape[1]:]
    events = [(kind, i, float(a)) for (kind, i, _), a in zip(events, amps)]
    # every block against the fit as given: only the constant (the fit has no phase of its own) and the events taken
    # off, never the curve, so a fit that is off for this record shows as departures ([design 7.3]: against the fit)
    X0 = np.concatenate([np.ones((nb, 1))] + [c[:, None] for c in cols], axis=1)
    c0, *_ = np.linalg.lstsq(X0[rows], d[rows], rcond=None)
    against = d - X0 @ c0
    resid = np.full(nb, math.nan)
    resid[rows] = against[rows]
    # the fit's own correction, c0 + c1 u + c2 u^2 with u = (s - m) / S, as A0 + A1 s + A2 s^2 in capture seconds s
    poly = np.zeros(3)
    c = coef[:base.shape[1]]
    if single_clock:
        poly[0] = c[0]
    else:
        m = float(np.mean(t))
        S = float(t[-1] - t[0]) if len(t) > 1 else 1.0
        S = S if S > 0 else 1.0
        poly[:] = (c[0] - c[1] * m / S + c[2] * m * m / (S * S), c[1] / S - 2.0 * c[2] * m / (S * S), c[2] / (S * S))
    return events, resid, capped, poly, against


def _better(best, key, c, X, pinv, r, thr, sign: Optional[float] = None, cap: float = math.inf):
    """The candidate column c against the best so far: its amplitude in the joint fit and the share of the residual it
    explains; kept when its amplitude is over thr and no more than cap (and, given `sign`, the same way as it) and it
    explains more."""
    cp = c - X @ (pinv @ c)
    den = float(cp @ cp)
    if den < 1e-9:
        return best
    amp = float(cp @ r) / den
    if abs(amp) <= thr or abs(amp) > cap or (sign is not None and amp * sign <= 0):
        return best
    gain = amp * amp * den
    if best is None or gain > best[2]:
        return key, amp, gain
    return best


def block_check(x: np.ndarray, fs: int, freq_hz: float, fit: _M.ClockFit, *, block_s: float = 0.17,
                density_v_rthz: Optional[float] = None, single_clock: bool = False,
                since_change_s: Optional[float] = None, others: Sequence[float] = (),
                rate: Optional[int] = None, own: Sequence[float] = (), fitted: int = 0,
                fit_share: float = 1.0, band_limited: bool = False) -> BlockReport:
    """The record x (one channel, volts at capture rate fs) checked block by block against the clock fit [design 7.3],
    the program's own check, on
    the tone at freq_hz (Hz on the DAC's grid). others: the signal's other strong lines (Hz, DAC grid), fitted in
    each block alongside (unfitted, the 41 Hz of the 41 + 7993 Hz pair moves 7993 Hz blocks by 10 to 20 ns).
    density_v_rthz: the noise round the tone, V per root hertz; read from the record's remainder when not given.
    single_clock: a loopback self-check, one clock (SINGLE_CLOCK_SPAN_S over the record). since_change_s: seconds
    from the last change of rate to the record's first frame, when known (each flag then carries its own). rate: the
    rate whose frame a slip is counted in (default fit.rate). own: the sent signal's own lines (Hz, DAC grid: a
    square's harmonics); when every one is a whole multiple of the tone, the blocks start where the signal's cycle is
    flattest (_aligned), all times still counted from x's first frame. fitted: how many of the fit's timing terms were
    estimated from x itself, as given, all of it (2: the ratio and the drift, as dac.clock.fit.fit_report makes them;
    1: the ratio alone; 0, the default: a fit made elsewhere, the session's, the pilots', one clock); fit_share: the
    share of that fit's timing the tone read here gave (dac.clock.fit.timing_share: 1 for this tone on one channel
    alone, about a half for the same tone on two). A fit made from the record takes part of its blocks' scatter with
    it, and the gate's degrees of freedom and the blocks kept say so [design errata E16]. band_limited: a DSD record: what
    lies over the audio band is taken off x first (_band_limited), its ends cut by the filter's half length, and every
    phase and the noise are read from that."""
    x = np.asarray(x, dtype=float)
    if x.ndim != 1:
        raise ValueError("block_check reads one channel: a 1-D array")
    fs = int(fs)
    f = float(freq_hz)
    if fs <= 0 or not f > 0 or not block_s > 0:
        raise ValueError("fs, freq_hz and block_s must be positive")
    rate = int(rate if rate is not None else fit.rate)
    if rate <= 0:
        raise ValueError("rate must be positive")
    fitted = int(fitted)
    if fitted not in (0, 1, 2) or not 0.0 <= float(fit_share) <= 1.0:
        raise ValueError("fitted is 0, 1 or 2, and fit_share between 0 and 1")
    frame_s = 1.0 / rate
    others = [float(o) for o in others if float(o) > 0 and abs(float(o) - f) > 1e-9 * f]
    given, trim = len(x), 0
    if band_limited:
        x, trim = _band_limited(x, fs)
        fit = _shifted(fit, trim) if trim else fit
    blk = int(round(block_s * fs))
    nb = len(x) // blk if blk > 0 else 0
    if blk < 2 or nb < 1:
        raise ValueError(f"a record of {len(x)} frames holds no block of {block_s} s")
    asked_s = float(block_s)
    shortened = 0.0               # block_s as asked, where the record was too short for MIN_BLOCKS of it (said)
    # Every block a whole number of the tone's cycles (the nearest to block_s), as the short blocks below always were:
    # a signal's own harmonics, which are not among `others` (a square's), then stay out of each block's phase. Off a
    # whole number they leak into it by a share that changes from block to block: a 100 Hz square at 44.1 kHz plays
    # at 100.227 Hz, 17.04 cycles in 0.17 s, and its blocks scattered by 2.6 us on a clean simulated DAC.
    # Never more blocks than block_s gives: the next whole cycle up then (20 Hz in 0.6 s stays three blocks of 0.2 s,
    # so the short reading below still asks its SHORT_BLOCK_MIN_CYCLES)
    cycle_f = fs / (f * fit.a[1])
    whole_n = int(round(blk / cycle_f))
    if whole_n >= 1 and len(x) // int(round(whole_n * cycle_f)) > nb:
        whole_n += 1
    if whole_n >= 1:
        wblk = int(round(whole_n * cycle_f))
        if wblk >= 2 and len(x) // wblk >= 1:
            blk, nb = wblk, len(x) // wblk
            block_s = blk / float(fs)
    few = ""
    if nb < MIN_BLOCKS:
        # a short record (a reading of 0.25 s of 1 kHz is 0.43 s of whole periods): MIN_BLOCKS shorter blocks, where
        # each still holds SHORT_BLOCK_MIN_CYCLES of the lowest line fitted in it
        # each block a whole number of the tone's cycles, so its harmonics (a square's, which are the signal's own
        # and not among `others`) stay out of its phase as they do in the 0.17 s blocks of [design 7.3] of a 100 Hz
        # tone
        cycle = fs / (f * fit.a[1])
        whole = math.floor(len(x) / MIN_BLOCKS / cycle)
        short = int(round(whole * cycle))
        if (whole >= SHORT_BLOCK_MIN_CYCLES and short >= 16 and MIN_BLOCKS * short <= len(x)
                and short / fs * min([f] + others) >= SHORT_BLOCK_MIN_CYCLES):
            shortened = asked_s
            block_s, blk, nb = short / float(fs), short, MIN_BLOCKS
        else:
            # said with the word: the record is too short for MIN_BLOCKS blocks of the lowest line's cycles
            low = min([f] + others)
            few = (f"; {MIN_BLOCKS} shorter blocks would hold {_text.num(len(x) / float(fs) / MIN_BLOCKS * low)} "
                   f"cycles of the {_text.num(low, 'Hz')} line each, under the "
                   f"{_text.num(SHORT_BLOCK_MIN_CYCLES)} a block needs to be read")
    # A periodic signal with harmonics (a square) still leaks them into a block of whole cycles: a block is a whole
    # number of capture frames, up to half a frame off the cycles, and where its ends fall on the square's edges that
    # half frame holds part of an edge, more or less from block to block as they walk (75 to 100 ns of scatter at
    # some DAC offsets on a clean DAC, against 0.03 ns for a sine). So the blocks start where the cycle is flattest,
    # and their ends, which walk by a few frames at most over the record, stay far from an edge
    t0 = 0.0
    x_all, fit_all = x, fit
    k0 = _aligned(x, fs, f, fit, blk, nb, own) if not few else None
    if k0 is not None:
        k0, nb = k0
        x = x[k0:k0 + nb * blk]
        fit = _shifted(fit, k0)
        t0 = k0 / float(fs)
    at = [g * fit.a[1] for g in [f] + others]
    hum = _F.interference_hz(fs, nb * blk, at)
    # mains multiples and USB frame rates within one bin of the record of a signal line. Only one that turns by no
    # more than COINCIDENT_TURNS of a cycle against it over the whole record is left in it: that moves every block
    # (nearly) alike, and a phase common to all blocks is not a departure; said in the report when it is the tone's.
    # One that turns further beats through the blocks (60 Hz beside 63 Hz over a third of a second: a whole cycle),
    # so it is fitted with the tone free in each block like any other, its cost in the prediction (_hum_fit)
    rec_s = nb * blk / float(fs)
    near = [h for h in _F.interference_hz(fs, nb * blk, []) if h not in hum]
    still = [h for h in near if min(abs(h - g) for g in at) * rec_s <= COINCIDENT_TURNS]
    coincident = tuple(h for h in still if abs(h - at[0]) * rec_s <= COINCIDENT_TURNS)
    beside = tuple(h for h in near if h not in still)
    if k0 is not None:
        # a line within one bin of the record of one of the periodic signal's own lines (300 Hz on a 100 Hz square's
        # third) is not fitted over the record: fitted, it takes that harmonic out of the record but not out of the
        # blocks, and left 4 ns of scatter in four blocks of a clean square; left in, it is part of a line the aligned
        # blocks already keep out of the tone's phase
        on_own = [o * fit.a[1] for o in own if 0.0 < float(o) * fit.a[1] < fs / 2.0]
        hum = _F.interference_hz(fs, nb * blk, at + on_own)
    hum = sorted(list(hum) + list(beside))
    def read(x, fit, t0):
        t0 = t0 + trim / float(fs)                        # (times are counted from the first frame of the record as given)
        args = (x, fs, f, block_s, others)
        tail = (density_v_rthz, single_clock, since_change_s, rate)
        # the fit was made over x as given, all of it: the blocks' place in it, for what it took of their scatter
        own_fit = (fitted, float(fit_share), (int(round(t0 * fs)), given))
        rep, _ = _check_once(*args, fit, hum, *tail, t0=t0, leave=(), own_fit=own_fit)
        if not rep.flagged:
            return _noted(rep, shortened, coincident, beside, few)
        # Something is flagged. A slip pulls a fit made over the same record, and what the blocks it disturbs hold
        # is neither the tone as the fit has it nor hum, so the fit of the lines on other clocks takes it in and beats
        # it across every block. So the record is read again: first without those lines, for a timing model the
        # events alone explain; the fit is refined by the slope and curve that model gives, the disturbed blocks are
        # left out of the lines' fit, and the record is read with them again, until nothing more moves.
        used, refined = fit, False
        rep0, poly = _check_once(*args, fit, [], *tail, t0=t0, leave=(), own_fit=own_fit)
        if not _hard(rep0):
            # nothing broke the stream: what is flagged is the clock moving (or nothing), and the fit is left as
            # given, since the gate reads sigma against it. Where the reading without the lines on other clocks finds
            # nothing, or only the reading with them taken off found a break, it was their fit that made the flags
            # (something in a block that is neither tone nor line, a short dropout, goes into the 1 kHz line and beats
            # across the blocks), so the reading without them stands
            # (the lines beside the tone were not fitted in that reading, so it doesn't say they were)
            if not rep0.flagged or _hard(rep):
                return _noted(rep0, shortened, coincident, (), few)
            return _noted(rep, shortened, coincident, beside, few)
        used, moved = _refine(used, poly, rep0, nb, blk, fs)
        refined |= moved
        leave = _leave(rep0, nb)
        for _ in range(MAX_PASSES):
            rep, poly = _check_once(*args, used, hum, *tail, t0=t0, leave=leave, own_fit=own_fit)
            if not _hard(rep):
                break
            used, moved = _refine(used, poly, rep, nb, blk, fs)
            refined |= moved
            nxt = _leave(rep, nb)
            if not moved and nxt == leave:
                break
            leave = nxt
        if refined:
            rep.refined = True
            rep.text += (" The clock fit was refined on the blocks with the flagged ones taken out: a fit made over "
                         "the same record takes part of what they hold into its ratio and drift.")
        return _noted(rep, shortened, coincident, beside, few)

    rep = read(x, fit, t0)
    # The blocks from the start leave the record's last frames, up to a block, unread, and a slip there would change
    # nothing they hold. So a record they don't fail is read again in blocks that end where it ends (for a periodic
    # signal's aligned blocks, moved by whole cycles of the tone, so they still start where its cycle is flattest);
    # the word covers the whole record only when both readings confirm it, a slip either finds fails it, and where
    # both confirm, the smallest slip is the larger of the two [design 7.3]. A periodic signal's blocks, moved by
    # whole cycles only, leave part of a cycle at each end unread: the report says how much (the program's own)
    k_start = int(round(t0 * fs))
    left_over = len(x_all) - (k_start + nb * blk)
    covered = k_start + nb * blk
    if rep.word != "failed" and left_over >= 1:
        if k0 is not None:
            cycle = fs / (f * fit_all.a[1])
            s = k_start + int(round(math.floor(left_over / cycle) * cycle))
        else:
            s = len(x_all) - nb * blk
        if s > k_start:
            end = read(x_all[s:s + nb * blk], _shifted(fit_all, s), s / float(fs))
            covered = s + nb * blk
            if end.word == "failed" or (rep.word == "confirmed" and end.word != "confirmed"):
                rest = len(x_all) - covered
                if trim and rest >= 1:                  # (whole cycles of the tone do not reach the filter's last sample)
                    end.text += (f" These blocks end {_t((trim + rest) / float(fs))} before the end of the record. The "
                                 f"low-pass filter uses the last {_t(trim / float(fs))}, and the blocks move by whole cycles of "
                                 f"the tone, which leaves another {_t(rest / float(fs))} unread. Read from the start of the "
                                 f"record, the blocks left {_t(left_over / float(fs))} unread before the filter's part.")
                elif trim:
                    end.text += (f" These blocks end {_t(trim / float(fs))} before the end of the record, because the "
                                 f"low-pass filter uses that part. Read from the start of the record, the blocks left a "
                                 f"further {_t(left_over / float(fs))} unread.")
                else:
                    end.text += (f" These blocks end where the record ends: read from its start, they left its last "
                                 f"{_t(left_over / float(fs))} unread.")
                rep = end
            elif rep.word == "confirmed" and end.smallest_slip_s > rep.smallest_slip_s:
                rep = end
    unread = (trim + k_start, given - trim - covered)
    rep.band_limited = trim > 0
    rep.unread_s = (unread[0] / float(fs), unread[1] / float(fs))
    if rep.word == "confirmed" and trim:                  # (what the filter cut is no part of a cycle: said on its own)
        rep.text += (f" The first and last {_t(trim / float(fs))} of the record were not timed, because the "
                     f"low-pass filter uses them.")
    if rep.word == "confirmed" and k0 is not None and max(unread) - trim >= 1:
        rep.text += (f" The blocks start where the signal's cycle is flattest and move by whole cycles only, so "
                     f"{'the first' if trim else 'its first'} {_t((unread[0] - trim) / float(fs))} and last "
                     f"{_t((unread[1] - trim) / float(fs))}{' of the remaining record' if trim else ''}, each under one cycle of the "
                     f"tone, were not read.")
    return rep


def _line_name(h: float) -> str:
    """A line on another clock in words: a USB frame rate or a mains multiple."""
    if any(abs(h - u) < 1e-6 for u in _T.USB_FRAME_HZ):
        return f"the USB frame rate at {_text.num(h, 'Hz', n=4)}"
    for m in _T.MAINS_HZ:
        k = h / m
        if abs(k - round(k)) < 1e-6:
            return f"the mains multiple at {_text.num(h, 'Hz', n=4)} ({int(round(k))} × {_text.num(m, 'Hz')})"
    return f"the line at {_text.num(h, 'Hz', n=4)}"


def _noted(rep: BlockReport, asked_s: float, coincident: Sequence[float], beside: Sequence[float] = (),
           few: str = "") -> BlockReport:
    """The report with what the reader should know of how it was read: shorter blocks than asked for want of record
    (asked_s: the length asked, 0 when the record held MIN_BLOCKS of it, for a block a little off it, a whole number
    of the tone's cycles, is not said; or why the record could not be read in them: few), the lines on other clocks
    left in the tone, and those within one bin of the record of it that beat with it through the blocks and were
    fitted beside it."""
    rep.coincident = tuple(float(h) for h in coincident)
    if few and rep.blocks < MIN_BLOCKS and rep.text.endswith("."):
        rep.text = rep.text[:-1] + few + "."
    if rep.block_s < asked_s * (1.0 - 1e-9):
        rep.text += (f" The record holds fewer than {MIN_BLOCKS} blocks of {_t(asked_s)}, so it was read in "
                     f"{rep.blocks} blocks of {_t(rep.block_s)}.")
    if rep.coincident:
        names = ", ".join(_line_name(h) for h in rep.coincident)
        rep.text += (f" {names[0].upper()}{names[1:]} lies within the record's resolution of the tone, so it is read as "
                     f"part of the tone and not taken off: it turns by no more than "
                     f"{_text.num(COINCIDENT_TURNS)} of a cycle against the tone over the record, so it moves every "
                     f"block nearly alike.")
    near = [h for h in beside if abs(h - rep.freq_hz) * rep.blocks * rep.block_s < _F.INTERFERENCE_MIN_SEP_BINS]
    if near and rep.blocks >= MIN_BLOCKS:
        names = ", ".join(_line_name(h) for h in near)
        rep.text += (f" {names[0].upper()}{names[1:]} lies within one bin of the record of the tone and beats with it "
                     f"through the blocks, so it is fitted beside the tone; that raises the scatter the tone predicts "
                     f"{_text.num(math.sqrt(rep.hum_inflation))} times.")
    return rep


def _hard(rep: BlockReport) -> List[Dict[str, Any]]:
    return [fl for fl in rep.flagged if fl["kind"] in HARD_KINDS]


def _leave(rep: BlockReport, nb: int) -> Tuple[int, ...]:
    """The blocks left out of the fit of the lines on other clocks: each slip's block and its neighbours, and the
    gaps and glitches, as long as MIN_BLOCKS are left."""
    hard = _hard(rep)
    slips = {fl["block"] for fl in hard if fl["kind"] == "slip"}
    near = sorted({b + o for b in slips for o in (-1, 0, 1) if 0 <= b + o < nb})
    wide = sorted(set(near) | {fl["block"] for fl in hard})
    return tuple(wide if len(wide) <= nb - MIN_BLOCKS else near if len(near) <= nb - MIN_BLOCKS else ())


def _shifted(fit: _M.ClockFit, k0: int) -> _M.ClockFit:
    """The same clock for a record that starts at capture frame k0 of the one the fit is for."""
    s0 = k0 / float(fit.fs_capture)
    a0, a1, a2 = fit.a
    return dataclasses.replace(fit, a=(a0 + a1 * s0 + a2 * s0 * s0, a1 + 2.0 * a2 * s0, a2))


def _aligned(x: np.ndarray, fs: int, f: float, fit: _M.ClockFit, blk: int, nb: int,
             own: Sequence[float]) -> Optional[Tuple[int, int]]:
    """(k0, blocks): where the blocks of a periodic signal start, the capture frame within the first of its cycles
    at which the record less the tone (fitted over the whole record) changes least from frame to frame, taken over
    every cycle at ALIGN_BINS places in it; one block fewer when the record has no cycle to spare and more than
    MIN_BLOCKS of them. None when `own` is empty or a line of it is not a whole multiple of the tone (the record is
    then not periodic in the tone's cycle) or the record has no cycle to spare at all."""
    own = [float(o) for o in own if float(o) > 0]
    if not own or any(abs(o / f - round(o / f)) > 1e-6 * (o / f) for o in own):
        return None
    cycle = fs / (f * fit.a[1])
    spare = len(x) - nb * blk
    if spare < cycle and nb > MIN_BLOCKS and blk >= cycle:
        nb -= 1
        spare += blk
    if spare < 1:
        return None
    k = np.arange(len(x), dtype=float)
    cyc = fit.dac_time(k) * f
    ph = cyc - np.floor(cyc)
    th = 2.0 * math.pi * ph
    A = np.stack([np.cos(th), np.sin(th), np.ones(len(x))], axis=1)
    coef, *_ = np.linalg.lstsq(A, x, rcond=None)
    step = np.abs(np.diff(x - A @ coef))
    where = np.minimum((ph[:-1] * ALIGN_BINS).astype(int), ALIGN_BINS - 1)
    count = np.bincount(where, minlength=ALIGN_BINS)
    mean = np.bincount(where, weights=step, minlength=ALIGN_BINS) / np.maximum(count, 1)
    mean[count == 0] = np.inf
    reach = int(min(spare, math.ceil(cycle)))
    k0 = int(np.argmin(mean[where[:reach + 1]]))
    return k0, nb


def _refine(fit: _M.ClockFit, poly: np.ndarray, rep: BlockReport, nb: int, blk: int, fs: int):
    """The fit moved by the blocks' own slope and curve (poly, capture seconds) when that moves the record's timing
    by more than the threshold over REFINE_SHARE; (fit, moved)."""
    sb = (np.arange(nb) * blk + (blk - 1) / 2.0) / fs
    q = poly[1] * sb + poly[2] * sb * sb
    if not np.all(np.isfinite(q)) or float(np.ptp(q)) <= rep.threshold_s / REFINE_SHARE:
        return fit, False
    a0, a1, a2 = fit.a
    return dataclasses.replace(fit, a=(a0 + float(poly[0]), a1 + float(poly[1]), a2 + float(poly[2]))), True


def _check_once(x, fs, f, block_s, others, fit, hum, density_v_rthz, single_clock, since_change_s, rate, *,
                leave, t0=0.0, own_fit=(0, 0.0, None)):
    """One reading of the record against `fit`: (BlockReport, the blocks' own correction to the fit). t0: seconds
    from the first frame of the record as given to that of x (block_check's aligned blocks); the times reported
    count from the record's, the correction from x's. own_fit: (fitted, share, span) as _fit_terms takes them."""
    frame_s = 1.0 / rate
    blk = int(round(block_s * fs))
    block_s_real = blk / float(fs)
    fitted, share, span = own_fit
    xc, inflation, dof, kept = _hum_fit(x, fs, [f] + list(others), fit, block_s, hum, leave_out=leave,
                                        fitted=fitted, share=share, span=span)
    # the blocks block_check chose, never rounded afresh on this fit: a refined or moved fit can put a length within a
    # hair of half a frame over to the next frame, and fewer, longer blocks would leave the record's end unread
    bp = _F.block_phases(xc, fs, f, fit, block_s, others=others, frames=blk)
    d = np.asarray(bp["time_s"], dtype=float)
    lv = np.asarray(bp["level"], dtype=float)
    t_x = np.asarray(bp["t"], dtype=float)
    t = t_x + float(t0)
    nb = len(d)
    sigma = float(np.sqrt(np.mean(d * d))) if nb >= 2 else math.nan
    if density_v_rthz is None:
        density = noise_density(xc, fs, f, fit, block_s, others=others, avoid_hz=hum)
    else:
        density = float(density_v_rthz)
        if not density >= 0:
            raise ValueError("density_v_rthz must not be negative")
    ref_level = float(np.median(lv)) if nb else 0.0
    # the scatter of [design 7.3], raised by what fitting the lines on other clocks beside the tone costs (_hum_fit):
    # over a short record a line a few hertz away takes part of each block's tone with it
    predicted = predicted_scatter_s(ref_level / math.sqrt(2.0), density, block_s_real, f, between=True)
    predicted *= math.sqrt(inflation)
    floor = _T.SINGLE_CLOCK_SPAN_S if single_clock else _T.BLOCK_FLOOR_S
    thr = max(_T.BLOCK_SCATTER_TIMES * predicted, floor)
    common = dict(freq_hz=f, block_s=block_s_real, rate=rate, t_s=t, levels_v=lv, density_v_rthz=density,
                  single_clock=bool(single_clock), since_change_s=since_change_s, hum_inflation=float(inflation),
                  dof=float(dof) if nb >= 2 else math.nan, kept=float(kept) if nb >= 2 else math.nan,
                  fitted=int(fitted), fit_share=float(share) if fitted else 0.0)

    if nb < MIN_BLOCKS or not math.isfinite(thr):
        why = (f"the record holds {nb} blocks of {_t(block_s_real)}; {MIN_BLOCKS} or more are needed to check it "
               f"block by block" if nb < MIN_BLOCKS else "the tone stands too little over the noise to time")
        return BlockReport(d, [], thr, predicted, sigma, math.inf, frame_s, "cannot tell",
                           f"Cannot tell: {why}.", **common), np.zeros(3)

    # gaps: a block's level falls away from the blocks round it (frames zeroed), not from the record's median, which
    # a level drifting by a few hundredths of a dB over the record leaves behind. The predicted scatter in radians
    # between two blocks is also the relative scatter of a level
    rel = 2.0 * math.pi * f * predicted
    lev_thr = max(_T.BLOCK_SCATTER_TIMES * rel, 10 ** (BLOCK_LEVEL_FLOOR_DB / 20.0) - 1.0)
    round_lv = _level_round(lv)
    with np.errstate(divide="ignore", invalid="ignore"):
        lev_dev = np.where(round_lv > 0, lv / np.where(round_lv > 0, round_lv, 1.0) - 1.0, 0.0)
    gap = np.abs(lev_dev) > lev_thr
    inc = ~gap
    events, resid, capped, poly, against = (_events(t_x, d, inc, thr, single_clock) if inc.sum() >= MIN_BLOCKS
                                            else ([], np.full(nb, math.nan), False, np.zeros(3), np.full(nb, math.nan)))
    lev_db = 20.0 * np.log10(np.maximum(1.0 + lev_dev, 1e-300))
    starts = t - (blk - 1) / 2.0 / fs

    def since(ts):
        return None if since_change_s is None else float(since_change_s) + float(ts)

    def flag(block, kind, words, **kw):
        out = {"block": int(block), "kind": kind, "tS": float(t[block]), "slipAtS": None, "stepS": None,
               "frames": None, "levelDb": _f(lev_db[block]), "sinceChangeS": since(t[block])}
        out.update(kw)
        out["words"] = words
        return out

    flags: Dict[int, Dict[str, Any]] = {}
    if capped:
        # too many events to be slips: the clock moves away from the fit, and the gate speaks to it
        for q in np.flatnonzero(inc):
            if abs(d[q]) > thr:
                flags[int(q)] = flag(q, "departure", f"block {int(q) + 1} at {_text.num(t[q], 's')} departs from the "
                                                     f"clock fit by {_t(d[q], True)}", stepS=float(d[q]))
    else:
        bumps = {i: a for kind, i, a in events if kind == "bump"}
        steps = sorted((i, a) for kind, i, a in events if kind == "step")
        used = set()
        slips: List[Tuple[int, float, float]] = []           # (block, step, where in the block, 0 to 1)
        k = 0
        while k < len(steps):
            j, amp = steps[k]
            if k + 1 < len(steps) and steps[k + 1][0] == j + 1:
                # two steps either side of block j: one slip inside it (the block reads between the sides), or a
                # glitch when the second takes the first back
                a2 = steps[k + 1][1]
                k += 2
                if amp * a2 < 0 and abs(amp + a2) <= thr:
                    bumps.setdefault(j, amp)
                    continue
                tot = amp + a2
                slips.append((j, tot, min(1.0, max(0.0, 1.0 - amp / tot))))
                continue
            k += 1
            # where the slip lies: a block left between the two sides (a bump, or a gap whose phase still reads
            # between its neighbours'), else the start of the block after the step
            b, frac = j, 0.0
            for cand in (j - 1, j):
                if cand in bumps and cand not in used:
                    phi = bumps[cand] / amp if cand == j - 1 else 1.0 + bumps[cand] / amp
                    b, frac = cand, min(1.0, max(0.0, 1.0 - phi))
                    used.add(cand)
                    break
                if 0 <= cand < nb and gap[cand]:
                    lo = [q for q in range(cand - 1, -1, -1) if inc[q]][:1]
                    hi = [q for q in range(cand + 1, nb) if inc[q]][:1]
                    phi = (d[cand] - d[lo[0]]) / (d[hi[0]] - d[lo[0]]) if lo and hi and d[hi[0]] != d[lo[0]] else 0.5
                    b, frac = cand, min(1.0, max(0.0, 1.0 - phi))
                    break
            slips.append((b, amp, frac))
        for b, amp, frac in slips:
            at = float(starts[b] + frac * block_s_real)
            frames = amp * rate
            words = (f"block {b + 1} at {_text.num(t[b], 's')}: the time steps by {_t(amp, True)} against the clock "
                     f"fit, {_text.num(frames, 'frames', signed=True)} of {_text.num(rate / 1000.0, 'kHz')} (known "
                     f"modulo the tone's cycle, {_text.num(rate / f, 'frames')}): a slip")
            if since_change_s is not None:
                words += f", {_text.num(since(at), 's')} after the rate last changed"
            flags[b] = flag(b, "slip", words, slipAtS=at, stepS=float(amp), frames=float(frames),
                            sinceChangeS=since(at))
        for i, amp in bumps.items():
            if i in used or i in flags:
                continue
            flags[i] = flag(i, "glitch", f"block {i + 1} at {_text.num(t[i], 's')} is off the clock fit by "
                                         f"{_t(amp, True)} and the next is back: a glitch", stepS=float(amp))
        read = np.flatnonzero(inc)
        for i in np.flatnonzero(gap):
            i = int(i)
            if i in flags:
                continue
            words = (f"block {i + 1} at {_text.num(t[i], 's')} reads {_text.db(lev_db[i], signed=True)} against the "
                     f"blocks round it")
            off = float(against[i]) if math.isfinite(float(against[i])) else math.nan
            end = len(read) and (i < read[0] or i > read[-1])
            if end and abs(off) > thr:
                # a slip inside the first or last block leaves it between the two sides, but the record holds only
                # one of them: the block's timing is off the rest, and how far the other side lies is not seen
                side = "start" if i < read[0] else "end"
                flags[i] = flag(i, "gap", f"{words}, and its timing is off the rest by {_t(off, True)} "
                                          f"({_text.num(off * rate, 'frames', signed=True)} of "
                                          f"{_text.num(rate / 1000.0, 'kHz')}): a block that differs from its "
                                          f"neighbours in level and timing. Nothing was recorded beyond the record's "
                                          f"{side}, so a lasting shift in timing cannot be ruled out",
                                stepS=off)
                continue
            flags[i] = flag(i, "gap", f"{words}: a block that differs from its neighbours")
        explained = set(flags) | {i for _, i, _ in events}
        for i in np.flatnonzero(inc):
            i = int(i)
            if i in explained or not abs(resid[i]) > thr:
                continue
            flags[i] = flag(i, "departure", f"block {i + 1} at {_text.num(t[i], 's')} departs from the clock fit "
                                            f"by {_t(resid[i], True)}", stepS=float(resid[i]))
        if single_clock and not any(fl["kind"] == "departure" for fl in flags.values()):
            ok = np.flatnonzero(inc & ~np.isin(np.arange(nb), list(explained)))
            span = float(np.ptp(resid[ok])) if len(ok) > 1 else 0.0
            if span > thr:
                q = int(ok[int(np.argmax(np.abs(resid[ok])))])
                flags[q] = flag(q, "departure", f"the blocks' timings span {_t(span)} over the record, more than the "
                                                f"{_t(thr)} one clock allows", stepS=float(resid[q]))

    flagged = [flags[k] for k in sorted(flags)]
    # the smallest slip wherever it falls: inside a block near either end it shows only in parts, and a fit made from
    # the record takes part of it (_weakest_place) [design 7.3]
    off, span_n = (0, nb * blk) if own_fit[2] is None else (int(own_fit[2][0]), int(own_fit[2][1]))
    weakest = _weakest_place(nb, bool(single_clock), int(fitted), round(float(share), 12) if fitted else 0.0, off,
                             span_n, blk)
    smallest = _smallest_slip(thr, predicted) * weakest
    hard = [fl for fl in flagged if fl["kind"] in HARD_KINDS]
    if hard:
        word = "failed"
        listed = "; ".join(fl["words"] for fl in hard[:3])
        more = f" ({len(hard) - 3} more)" if len(hard) > 3 else ""
        text = (f"Failed: {listed}{more}. The record is to be taken again or the block dropped.")
    elif flagged:
        word = "cannot tell"
        worst = max(abs(fl["stepS"]) for fl in flagged)
        text = (f"Cannot tell: the tone's timing departs from the clock fit by up to {_t(worst)} "
                f"over the record, more than the {_t(thr)} a block may, and no slip explains it: the clock moved, or "
                f"the fit is off for this record, and either can't be told from slips ({CLOCK_LABEL}: "
                f"σ {_t(sigma)}).")
    elif not math.isfinite(smallest):
        word = "cannot tell"
        top = SLIP_SHARES[-1]
        text = (f"Cannot tell: in these {nb} blocks a slip at some places would not show at "
                f"{_text.num(top, n=2)} times the threshold ({_t(top * thr)}), the largest size tried, so a slip of "
                f"one frame ({_t(frame_s)}) might not have shown.")
    elif smallest > frame_s:
        word = "cannot tell"
        text = (f"Cannot tell: the smallest slip this record could show is {_t(smallest)}, more than one frame of the "
                f"DAC's rate ({_t(frame_s)} at {_text.num(rate / 1000.0, 'kHz')}).")
    else:
        word = "confirmed"
        k = len(_slip_blocks(nb))
        tried = ("each block" if k == nb else f"each of {k} of the {nb} blocks (the {SLIP_EDGE_BLOCKS} at either end "
                                              f"and {SLIP_INNER_BLOCKS} spread between)")
        text = (f"Confirmed: no block departs from the clock fit by more than {_t(thr)} (six times the scatter of "
                f"{_t(predicted)} the tone predicts, or the {_t(floor)} floor); the smallest slip the record could "
                f"show is {_t(smallest)}, so a slip of one frame ({_t(frame_s)}) would have shown at every place "
                f"tried: {len(SLIP_PLACES)} places evenly in {tried}, and between neighbouring places where a slip "
                f"needs the most, none within half a block of the blocks' ends.")
    return BlockReport(d, flagged, thr, predicted, sigma, smallest, frame_s, word, text, **common), poly


def _smallest_slip(thr: float, scatter: float) -> float:
    """The smallest slip a record (or the pilots) could have shown [design 7.3]: the threshold, or SLIP_SEEN_MARGIN
    scatters over six, whichever is larger, so one that size is over the threshold whatever its own scatter does (the
    margin the program's own)."""
    return max(float(thr), (_T.BLOCK_SCATTER_TIMES + SLIP_SEEN_MARGIN) * float(scatter))


def _slip_shows(d: np.ndarray, thr: float, single_clock: bool) -> bool:
    """Whether departures d (one a block, no noise) would be flagged at all by _check_once's reading of them: an event
    taken, or a block off the fit by more than thr that no event explains (or, one clock, a span over thr)."""
    nb = len(d)
    events, resid, capped, _, _ = _events(np.arange(nb, dtype=float), d, np.ones(nb, dtype=bool), thr, single_clock)
    if capped or events:
        return True
    if np.any(np.abs(resid) > thr):
        return True
    return bool(single_clock and float(np.ptp(resid)) > thr)


@functools.lru_cache(maxsize=64)
def _weakest_place(nb: int, single_clock: bool, fitted: int, share: float, off: int, n: int, blk: int) -> float:
    """How many thresholds a slip must be to be flagged wherever it falls in nb blocks of blk frames: SLIP_PLACES of the
    way into each of _slip_blocks, and round each place that set the worst so far (within SLIP_REFINE of the worst
    found) the worst place between its neighbours, to SLIP_REFINE_TO of a block; no bound is had between, only what was
    tried, and the confirmed text says so. No nearer either end of the blocks than half a block (there less than half
    of any slip shows, however large), the departures it leaves read as _check_once reads them, without noise. A
    slip inside a block splits its step in two; with fewer than two blocks beyond that block on either side the two
    parts are judged one by one, each about half the slip. A fit made from the record (fitted, share, span as
    _fit_terms takes them) takes its share of a lasting step into its ratio and drift first: a least-squares fit of its
    terms over every frame of its span. 1 at least; infinite when some place shows nothing at SLIP_SHARES' largest.
    The program's own method [design 7.3]."""
    span_n = max(int(n), int(off) + nb * blk)
    m = 1 + int(fitted) if fitted > 0 and share > 0 else 0
    kc = (span_n - 1) / 2.0

    def sums(a: int, z: int) -> np.ndarray:
        """Sums of the fit's terms 1, u, u^2 (u = (k - kc) / span_n) over frames a to z - 1, in closed form."""
        a, z = float(a), float(z)
        c0 = z - a
        c1 = (z * (z - 1.0) - a * (a - 1.0)) / 2.0
        c2 = ((z - 1.0) * z * (2.0 * z - 1.0) - (a - 1.0) * a * (2.0 * a - 1.0)) / 6.0
        return np.array([c0, (c1 - kc * c0) / span_n, (c2 - 2.0 * kc * c1 + kc * kc * c0) / span_n ** 2])[:m]

    if m:
        # sums of u^p over the span, as _fit_terms has them: the odd ones vanish
        nn = float(span_n)
        pw = [nn, 0.0, (nn * nn - 1.0) / (12.0 * nn), 0.0, (nn * nn - 1.0) * (3.0 * nn * nn - 7.0) / (240.0 * nn ** 3)]
        G = np.array([[pw[i + j] for j in range(m)] for i in range(m)])
        starts = int(off) + np.arange(nb) * blk
        BX = np.stack([sums(a, a + blk) for a in starts]) / blk        # each block's mean of the terms

    def departures(x: float) -> np.ndarray:
        """A slip of one threshold x blocks in, as the blocks read it after the fit's share is taken off."""
        b = min(int(math.floor(x)), nb - 1)
        d = (np.arange(nb) > b).astype(float)
        d[b] = 1.0 - (x - b)
        if m:
            at = int(off) + int(round(x * blk))
            d = d - float(share) * (BX @ np.linalg.solve(G, sums(at, span_n)))
        return d

    def need(x: float, lo: float) -> float:
        """How many thresholds a slip at x must be to be flagged, to a per cent: lo when one of lo is; infinite when
        none of SLIP_SHARES' largest is."""
        d = departures(x)
        if _slip_shows(d, 1.0 / lo, single_clock):
            return lo
        # the next of SLIP_SHARES that shows it, then halved in between (in the logarithm) to a per cent
        hi = next((v for v in SLIP_SHARES if v > lo and _slip_shows(d, 1.0 / v, single_clock)), None)
        if hi is None:
            return math.inf
        while hi / lo > 1.01:
            mid = math.sqrt(lo * hi)
            if _slip_shows(d, 1.0 / mid, single_clock):
                hi = mid
            else:
                lo = mid
        return hi

    worst = 1.0
    raised: List[Tuple[float, float]] = []
    for b in _slip_blocks(nb):
        for ph in SLIP_PLACES:
            x = b + ph
            if x < 0.5 or x > nb - 0.5:
                continue
            v = need(x, worst)
            if not math.isfinite(v):
                return math.inf
            if v > worst:
                worst = v
                raised.append((x, v))
    # between the places tried: round each that set the worst so far, the worst place between its two neighbours
    step = 1.0 / len(SLIP_PLACES)
    g = (math.sqrt(5.0) - 1.0) / 2.0
    for x0, v0 in raised:
        if v0 * SLIP_REFINE < worst:
            continue
        a, z = max(0.5, x0 - step), min(nb - 0.5, x0 + step)
        p, q = z - g * (z - a), a + g * (z - a)
        vp, vq = need(p, 1.0), need(q, 1.0)
        while z - a > SLIP_REFINE_TO and math.isfinite(vp) and math.isfinite(vq):
            if vp >= vq:
                z, q, vq = q, p, vp
                p = z - g * (z - a)
                vp = need(p, 1.0)
            else:
                a, p, vp = p, q, vq
                q = a + g * (z - a)
                vq = need(q, 1.0)
        if not (math.isfinite(vp) and math.isfinite(vq)):
            return math.inf
        worst = max(worst, vp, vq)
    return worst


def _slip_blocks(nb: int) -> List[int]:
    """The blocks _weakest_place puts a slip in: every one within SLIP_EDGE_BLOCKS of either end, where the parts of a
    slip are judged one by one; between, where every block reads alike but for what a fit made from the record takes
    (which changes slowly along it), SLIP_INNER_BLOCKS of them spread evenly. The program's own."""
    inner = range(SLIP_EDGE_BLOCKS, nb - SLIP_EDGE_BLOCKS)
    return sorted(set(range(min(nb, SLIP_EDGE_BLOCKS))) | set(range(max(0, nb - SLIP_EDGE_BLOCKS), nb))
                  | ({int(round(v)) for v in np.linspace(inner[0], inner[-1], SLIP_INNER_BLOCKS)} if len(inner) else
                     set()))


# ------------------------------------------------------------------------------------------------------------ the gate

@dataclass
class Gate:
    """The gate of [design 8.4; design errata E16] on one reading, the program's own. ok: the reading stands (False: it
    is a dash with `reason`); excess_s: sigma's excess over the predicted scatter of one block, in power (NaN when sigma
    is not known); leakage_dbc: the leakage sigma implies at the tone (printed with every result, [design 8.4]); reason:
    the dash's reason, always with sigma and the leakage under CLOCK_LABEL; sigma_s; predicted_s: as given (the scatter
    between two blocks, [design 7.3]). seen_s: the smallest excess this many blocks can show; seen: sigma squared stands
    over its chi-square point [design errata E16] (an excess is then at least seen_s, and may be none where that point
    lies under one block's variance); excess_leakage_dbc: the leakage the excess implies (-inf when not seen or none);
    note: a plain sentence for the record."""
    ok: bool
    excess_s: float
    leakage_dbc: float
    reason: Optional[str]
    sigma_s: float
    predicted_s: float
    seen_s: float = math.nan
    seen: bool = False
    excess_leakage_dbc: float = -math.inf
    freq_hz: float = 0.0
    blocks: int = 0
    about_clock: bool = False
    label: str = CLOCK_LABEL
    note: str = ""

    def apply(self, reading: _M.Reading) -> _M.Reading:
        """The reading as the gate leaves it: unchanged when ok, else a dash with the gate's reason."""
        if self.ok:
            return reading
        return dataclasses.replace(reading, value=None, bound=None, interval=None, vector_range=None, standing=None,
                                   reason=self.reason)

    def to_json(self) -> Dict[str, Any]:
        return {"ok": bool(self.ok), "excessS": _f(self.excess_s), "leakageDbc": _f(self.leakage_dbc),
                "reason": self.reason, "sigmaS": _f(self.sigma_s), "predictedS": _f(self.predicted_s),
                "seenS": _f(self.seen_s), "seen": bool(self.seen), "excessLeakageDbc": _f(self.excess_leakage_dbc),
                "freqHz": _f(self.freq_hz), "blocks": int(self.blocks), "aboutClock": bool(self.about_clock),
                "label": self.label, "note": self.note}


def seen_share(blocks: int, dof: Optional[float] = None, false_alarm: Optional[float] = None,
               kept: Optional[float] = None) -> float:
    """The smallest excess the gate sees, as a share of the one-block scatter, for sigma read over `blocks` blocks with
    `dof` degrees of freedom, of which it keeps `kept` (BlockReport.kept; both default to blocks - 1: the record's own
    phase taken off, nothing else; a fit made from the record keeps fewer). sigma squared on a clean clock is the
    scatter squared times kept / blocks times a chi-square over its degrees of freedom; the gate sees an excess when
    sigma squared stands over that distribution's point with `false_alarm` above it, c one-block scatters squared, and
    the excess there is sqrt(c - 1) of the scatter. At GATE_FALSE_ALARM (the default) 0.6 at 60 blocks, the figure of
    [design 8.4], and 1.09 at 5. The chi-square point is [design errata E16]'s correction of the design's fixed
    multiple."""
    c = _chi2_point(blocks, dof, false_alarm, kept)
    return math.sqrt(max(c - 1.0, 0.0)) if math.isfinite(c) else math.inf


def _chi2_point(blocks: int, dof: Optional[float] = None, false_alarm: Optional[float] = None,
                kept: Optional[float] = None) -> float:
    """The point sigma squared of a clean clock passes once in 1 / false_alarm readings, in one-block scatters squared:
    kept / blocks times the chi-square point for dof over dof (as seen_share takes them) [design errata E16]. Under 1
    where a fit made from the record keeps little of the scatter; infinite where nothing can be judged."""
    if false_alarm is None:
        false_alarm = GATE_FALSE_ALARM
    blocks = int(blocks)
    if blocks < 2:
        return math.inf
    k = float(blocks - 1) if kept is None else float(kept)
    v = k if dof is None else float(dof)
    if not v > 0 or not k > 0:
        return math.inf
    return k / float(blocks) * chi2_quantile(v, 1.0 - float(false_alarm)) / v


def false_alarm_for(share: float = _T.GATE_MIN_SEEN, blocks: int = GATE_REF_BLOCKS) -> float:
    """The false-alarm rate at which the gate sees nothing under `share` of the one-block scatter over `blocks`
    blocks (blocks - 1 degrees of freedom): bisection, in the logarithm of the rate, on seen_share, which falls as the
    rate rises. [design 8.4] gives the figure (0.6 with 60 blocks), not the rate; this turns the one into the other
    [design errata E16]."""
    share, blocks = float(share), int(blocks)
    if not share > 0 or blocks < 2:
        raise ValueError("the share must be above 0 and the blocks two or more")
    lo, hi = math.log(1e-12), math.log(0.5)
    if seen_share(blocks, false_alarm=math.exp(hi)) > share or seen_share(blocks, false_alarm=math.exp(lo)) < share:
        raise ValueError(f"no false-alarm rate between 1e-12 and 0.5 gives {share} with {blocks} blocks")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if seen_share(blocks, false_alarm=math.exp(mid)) > share:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-12:
            break
    return math.exp(0.5 * (lo + hi))


# [design 8.4]: with GATE_REF_BLOCKS blocks nothing under GATE_MIN_SEEN of the predicted scatter is seen (3.8 ns at
# -60 dB from a DAC of 110 dB). The rate that gives it is about 1 in 37: a clean clock passes the threshold that often,
# which is the cost of keeping the design's 0.6. Other block counts and degrees of freedom take the chi-square point at
# this same rate [design errata E16]
GATE_FALSE_ALARM = false_alarm_for(_T.GATE_MIN_SEEN, GATE_REF_BLOCKS)


def gate(sigma_s: float, predicted_s: float, blocks: int, freq_hz: float, *, figure_db: Optional[float] = None,
         in_band: bool = True, about_clock: bool = False, excess_max_s: float = _T.GATE_EXCESS_MAX_S,
         margin_db: float = _T.GATE_MARGIN_DB, dof: Optional[float] = None,
         false_alarm: Optional[float] = None, kept: Optional[float] = None) -> Gate:
    """The gate of [design 8.4], the program's own, with [design errata E16]'s chi-square threshold. sigma_s: the RMS of
    the blocks' timing against the fit (ClockFit.sigma_s or BlockReport.sigma_s); predicted_s: the scatter between two
    blocks the tone predicts (BlockReport.predicted_s, predicted_scatter_s(..., between=True)): sigma is read one block
    at a time against the fit, so the scatter it is compared with is predicted_s / sqrt(2). blocks: how many blocks
    sigma was read over; freq_hz: the tone in use. figure_db: the figure the reading reports, in dB against the tone
    (THD+N -104 dB), or None; in_band: the leakage close to the tone falls inside that figure's band. about_clock: a
    reading about the clock itself [design 10.2 X14, X15, X18], never gated [design 8.4]. The excess is sqrt(sigma^2 -
    (predicted_s / sqrt 2)^2), against one block's predicted scatter, not against sigma's own expectation on a clean
    clock (that scatter times sqrt(kept / blocks), which the note prints beside it); [design 8.4]'s 0.6 is on this
    footing. It counts only where sigma squared stands over its chi-square point (seen), and is then
    at least seen_s. seen_s (seen_share) is where sigma
    squared, read over few blocks, leaves the spread a clean clock gives it: the chi-square point for dof degrees of
    freedom (BlockReport.dof; default blocks - 1) with false_alarm (default GATE_FALSE_ALARM, about 1 in 37) above it,
    over the blocks sigma squared keeps (BlockReport.kept; default blocks - 1; fewer for a fit made from the record).
    With 60 blocks that is 0.6 of the scatter, [design 8.4]'s figure; with 5, 1.09 [design errata E16]."""
    f = float(freq_hz)
    if not f > 0:
        raise ValueError("freq_hz must be positive")
    blocks = int(blocks)
    sigma = float(sigma_s)
    one = float(predicted_s) / math.sqrt(2.0)
    lk = leakage_dbc(f, sigma) if math.isfinite(sigma) else math.nan
    common = dict(sigma_s=sigma, predicted_s=float(predicted_s), freq_hz=f, blocks=blocks,
                  about_clock=bool(about_clock))
    if not math.isfinite(sigma) or blocks < 2:
        return Gate(True, math.nan, lk, None, seen_s=math.inf,
                    note="The timing against the fit was not read (fewer than two blocks): the gate can't judge "
                         "the clock.", **common)
    excess = math.sqrt(max(sigma * sigma - one * one, 0.0)) if math.isfinite(one) else 0.0
    seen_s = seen_share(blocks, dof, false_alarm, kept) * one if math.isfinite(one) else math.inf
    # significance is sigma squared against its chi-square point [design errata E16], apart from the excess in power
    # [design 8.4]: where a fit made from the record keeps little of the scatter the point lies under one block's
    # variance, and a sigma between the two stands out with no excess to report
    point = _chi2_point(blocks, dof, false_alarm, kept)
    seen = math.isfinite(one) and sigma > 0 and sigma * sigma >= point * one * one
    ex_lk = leakage_dbc(f, excess) if seen and excess > 0 else -math.inf
    # the excess stands on one block's predicted scatter, the footing of [design 8.4]'s figure; sigma's own
    # expectation on a clean clock is that scatter times sqrt(kept / blocks) [design errata E16], printed beside it
    k = float(blocks - 1) if kept is None else float(kept)
    clean = f"; a clean clock's σ here: about {_t(one * math.sqrt(k / blocks))}" if k > 0 and math.isfinite(one) \
        else ""
    clock = (f"{CLOCK_LABEL}: σ {_t(sigma)}, leakage {_text.db(lk, 'dBc')} at {_text.num(f, 'Hz')}; "
             f"an excess of {_t(excess)}, taken in power, over the {_t(one)} the tone's level and noise predict for one block{clean}")
    if about_clock:
        return Gate(True, excess, lk, None, seen_s=seen_s, seen=seen, excess_leakage_dbc=ex_lk,
                    note=f"A reading about the clock: the gate does not apply. {clock}.", **common)
    reason = None
    if seen and excess > float(excess_max_s):
        reason = (f"the clock is being steered: its excess scatter, {_t(excess)}, is over {_t(excess_max_s)} "
                  f"({clock})")
    elif seen and figure_db is not None and in_band and ex_lk > float(figure_db) - float(margin_db):
        reason = (f"the clock's leakage, {_text.db(ex_lk, 'dBc')}, is within {_text.db(margin_db)} of this figure "
                  f"({_text.db(float(figure_db))}) and inside its band ({clock})")
    if reason is not None:
        return Gate(False, excess, lk, reason, seen_s=seen_s, seen=seen, excess_leakage_dbc=ex_lk, note=clock + ".",
                    **common)
    if seen:
        note = clock + "."
    elif seen_s > 0:
        note = clock + f"; an excess under {_t(seen_s)} can't be seen over {blocks} blocks."
    else:
        note = clock + (f"; σ under {_t(math.sqrt(point) * one)} can't be told from the predicted scatter over "
                        f"{blocks} blocks.")
    return Gate(True, excess, lk, None, seen_s=seen_s, seen=seen, excess_leakage_dbc=ex_lk, note=note, **common)


# ------------------------------------------------------------------------------------------------------------ pilots

# what two pilots can't show, said wherever a record is timed or checked by them (dac.pathcheck's continuity too)
PILOTS_LIMIT_WORDS = ("The two pilot tones give the clock's rate at the start and at the end of the recording. A clock that "
                      "moved between them and came back is not detected, and the drift between them is assumed to be "
                      "steady")


def pilot_slip(phase1: float, phase2: float, predicted: float, freq_hz: float, rate: int, *,
               scatter_s: Optional[float] = None) -> Dict[str, Any]:
    """The pilots' check [design 7.3, 8.5; design errata E19] for a signal with no tone to time, the program's own: the
    second pilot's phase (phase2, radians, a
    cosine phase) against where the first predicts it, phase1 + predicted, where predicted is the phase the pilot
    tone advances by on the fit's clock from the first pilot's reference instant to the second's (any number of whole
    turns). The departure, over 2 pi f, is a time, positive where the second pilot arrives ahead (frames lost);
    a slip between the pilots shows as a whole number of frames of `rate`, known modulo the tone's cycle.
    scatter_s: the scatter between the two pilots' phases the fit allows (from_pilots' sigma_s, or the pilots' own),
    which sets the smallest slip seen with BLOCK_SCATTER_TIMES and BLOCK_FLOOR_S, as for blocks; not given, the floor
    alone. "failed" only for a departure over the threshold that lies within it of a whole number of frames other than
    none (and only where the threshold is under half a frame, so whole numbers can be told apart). One over the
    threshold that is not a whole number of frames is the clock moving between the pilots beyond what the
    interpolation allows [design 8.5], not frames lost or played twice: "cannot tell". "confirmed" rests on the rate
    taking one step, or moving steadily, from the first pilot's to the second's, which is what scatter_s bounds: a rate
    that left and came back between them moves neither pilot's own rate (4.167 ppm for 5 s is one frame at 48 kHz), so
    the words say it is not covered.
    Returns {"departureS", "frames", "wholeFrames", "whole" (bool: within the threshold of a whole number),
    "cycleFrames", "thresholdS", "smallestSlipS", "frameS", "departs" (bool: over the threshold), "slip" (bool: a
    slip of whole frames found, the word "failed"), "word", "text"}."""
    f = float(freq_hz)
    rate = int(rate)
    if not f > 0 or rate <= 0:
        raise ValueError("freq_hz and rate must be positive")
    dep = math.remainder(float(phase2) - float(phase1) - float(predicted), 2.0 * math.pi)
    dep_s = dep / (2.0 * math.pi * f)
    frame_s = 1.0 / rate
    frames = dep_s * rate
    whole = int(round(frames))
    scatter = 0.0 if scatter_s is None else float(scatter_s)
    if not scatter >= 0:
        raise ValueError("scatter_s must not be negative")
    thr = max(_T.BLOCK_SCATTER_TIMES * scatter, _T.BLOCK_FLOOR_S)
    departs = abs(dep_s) > thr
    near_whole = abs(dep_s - whole * frame_s) <= thr
    told = thr < 0.5 * frame_s            # whole numbers of frames can be told apart
    smallest = _smallest_slip(thr, scatter)
    cycle = rate / f
    slip = departs and near_whole and whole != 0 and told
    lands = f"the second pilot lands {_t(dep_s, True)} from where the first predicts it"
    if slip:
        word = "failed"
        text = (f"Failed: {lands}, {_text.num(whole, 'frames', signed=True)} of {_text.num(rate / 1000.0, 'kHz')} "
                f"(known modulo the tone's cycle, {_text.num(cycle, 'frames')}): a slip between the pilots.")
    elif departs:
        word = "cannot tell"
        if told:
            why = (f"{_text.num(frames, 'frames', signed=True)}, not a whole number: the clock moved between the "
                   f"pilots by more than the {_t(thr)} the interpolation allows, and frames lost or played twice can't "
                   f"be told from that")
        else:
            why = (f"more than the {_t(thr)} the pilots allow, which is half a frame or more, so a whole number of "
                   f"frames can't be told from the clock moving between them")
        text = f"Cannot tell: {lands}, {why}."
    elif smallest > frame_s:
        word = "cannot tell"
        text = (f"Cannot tell: the smallest slip the pilots could show is {_t(smallest)}, more than one frame of the "
                f"DAC's rate ({_t(frame_s)}).")
    else:
        word = "confirmed"
        text = (f"Confirmed: the second pilot lands {_t(dep_s, True)} from where the first predicts it, inside "
                f"{_t(thr)}; the smallest slip the pilots could show is {_t(smallest)}, so a slip of one frame "
                f"({_t(frame_s)}) would have shown. {PILOTS_LIMIT_WORDS}.")
    return {"departureS": dep_s, "frames": frames, "wholeFrames": whole, "whole": bool(near_whole),
            "cycleFrames": cycle, "thresholdS": thr, "smallestSlipS": smallest, "frameS": frame_s,
            "departs": bool(departs), "slip": bool(slip),
            "word": word, "text": text}
