"""Resampling a capture onto the DAC's grid [design 8.2]. AES17 asks for an acquisition on another clock to be
resampled at the stimulus rate before the FFT, typically by asynchronous rate conversion [AES17 A.3.3]; the method here
is the program's own [design 8.2], built from textbook parts: a windowed-sinc interpolator with Kaiser's window and
Kaiser's formula for its shape, read from a table by four-point Lagrange interpolation.

The DAC converts on its own clock and the analyzer captures on another. Once the fit of [design 8.1] gives the DAC's
time at every capture frame, each output sample is computed on its own, at the capture instant the fit gives it: a sum
over the input samples either side of that instant, weighted by a Kaiser-windowed sinc. Nothing assumes a fixed ratio,
so a ratio that changes along the record (the fit's drift term) needs nothing more.

- The grid (``grid_rate``) is a whole multiple of the DAC's rate, at or above the capture rate, so the signal's
  period is a whole number of grid samples and the capture is never narrowed: 220500 Hz for a 44.1 kHz DAC captured
  at 192 kHz, 192000 Hz for a 48 kHz one. A DSD rate maps to its PCM family (44100 or 48000).
- The kernel's cut-off is the capture's own half rate when the grid is at or above the capture rate; where a grid
  below the capture rate is asked for, the cut-off is the grid's and the kernel is stretched by the ratio.
- The kernel is read from a table at finely spaced fractions of a frame (``N_FRAC`` rows a frame), interpolated
  between rows by four-point Lagrange (``ORDER``) [design 8.2 "Speed"]. The table's layout (KernelTable) is the one
  the compiled loop (``dac.native.resample_rows``) reads directly; ``resample_numpy`` here is the definition that loop
  is tested against (to rounding, not bit for bit, since the two sum in different orders).

What [design T15] shows of these choices (tests/test_dac_resample.py): with the starting values of [design 8.2] (160
input samples either side, a window for 160 dB) a 20 kHz and a 997 Hz tone at every offset of [design 13.3, T3] (0.01
to 1000 ppm, round and not) leave nothing above -150 dBc away from the tone in the exact spectrum of whole periods;
tones from 1 to 80 kHz at 192 kHz capture keep their level within 0.001 dB on each family's grid; the level does not
move with the fractional delay, on the table's rows or between them; the table's own error, summed over every tap,
stays under -150 dB of full scale; and the speed of [design 8.2] (a 60 s record at 384 kHz in no longer than it
lasted) is checked scaled from 5 s through the compiled loop.
The stretched kernel (a grid below the capture rate) is not reached by to_grid, whose grid is never below the
capture rate; it is there, and tested, for a caller that asks for such a grid.

The program's block-by-block resampler for analogue sources (``qa403.measure.resample_onto_bin``) stays as it is;
this one shares none of its code [design 8.2], and the simulated DAC's own interpolator (``dac.sim.interp``) shares
nothing with it either [design 13.1].
"""
from __future__ import annotations

import functools
import math
import warnings
from dataclasses import dataclass
from typing import Optional

import numpy as np

from dac import thresholds as _T
from dac.model import Capture, ClockFit, GridRecord

# --- The kernel [design 8.2] -----------------------------------------------------------------------------------------
# The starting values of [design 8.2] meet its acceptance [design T15], so they are not raised: these names are the
# thresholds' own objects.
REACH = _T.RESAMPLER_REACH            # [design 8.2]: input samples either side of the instant (160): under 1 ms at
                                      # 192 kHz
ATTEN_DB = _T.RESAMPLER_ATTEN_DB      # [design 8.2]: the Kaiser window is designed for this stopband (160 dB)
ACCEPT_DBC = _T.RESAMPLER_ACCEPT_DBC  # [design 8.2]: nothing above -150 dBc away from the tone
FLAT_DB = _T.RESAMPLER_FLAT_DB        # [design 8.2]: flat within 0.001 dB to the top of the band in use

N_FRAC = 512
# [design 8.2 "Speed"]: rows of the table a frame. Four-point Lagrange between rows spaced 1/512 of a frame misses the
# exact kernel, summed over all 320 taps, by about -203 dB of full scale against the -150 dBc acceptance ([design T15]
# checks the sum is under -190 dB). 256 rows give about -179 dB and 128 rows -155 dB, too close; linear interpolation
# (order 1) gives -62 dB at 64 rows and would need some 10000 rows to pass.
ORDER = 3                             # [design 8.2 "Speed"]: four-point Lagrange between rows (the compiled loop also
                                      # has 1)
ORDERS = (1, 3)

CHUNK = 2048                          # outputs the NumPy reference handles at once (about 5 MB an array at 320 taps)

GUARD_FRAMES = 64
# margin_frames: the floor of the first and last positions (a frame each), the start moved onto a whole DAC frame (at
# most fs_capture / rate frames: 48 for an 8 kHz DAC at 384 kHz capture), and to_grid's frame of spare at each end.


@dataclass(eq=False)
class KernelTable:
    """The kernel at fractions of a frame, laid out as the compiled loop reads it: ``table`` is [n_frac + 4, 2 reach]
    float64, row r holding the taps at fraction (r - 1) / n_frac, so that tap j weights input frame
    floor(p) - reach + 1 + j for an output at fractional frame p. ``reach`` is in capture frames (stretched when the
    grid is below the capture rate); ``cutoff`` is the sinc's cut-off in cycles per capture frame (0.5: the capture's
    own half rate)."""
    table: np.ndarray
    n_frac: int
    reach: int
    order: int
    cutoff: float
    beta: float = 0.0                 # the Kaiser window's shape parameter (kaiser_beta)
    atten_db: float = 0.0             # the stopband it was designed for
    fs_capture: int = 0
    fs_grid: int = 0


def _family_base(rate: int) -> int:
    """The PCM family of a DSD rate (44100 or 48000)."""
    for base in (44100, 48000):
        if rate % base == 0:
            return base
    raise ValueError(f"{rate} Hz is not a DSD rate of the 44.1 kHz or 48 kHz family")


def grid_rate(rate: int, fs_capture: int, kind: str) -> int:
    """The grid for a DAC at ``rate`` captured at ``fs_capture``: the smallest whole multiple of the DAC's rate at or
    above the capture rate [design 8.2], so the signal's period is a whole number of grid samples and the capture is
    never narrowed. 220500 for a 44.1 kHz DAC at 192 kHz capture, 192000 for 48 kHz; at 384 kHz capture 396900 and
    384000. `kind` says what the rate is: "pcm", or "dsd" for a DSD stream's bit rate, which maps to its PCM family, 44100
    or 48000 Hz: a DSD64 stream at 192 kHz capture has the 220500 Hz grid. It is always said: a DSD rate taken for a PCM
    one would give a grid of megahertz.

    For the 44.1 kHz family at 384 kHz capture this is 396900 (9 x 44100), not twice the 220500 grid: [design 8.2]
    asks only for a multiple at or above the capture rate, and the smallest such multiple keeps the kernel's work
    least. The acceptance of [design T15] holds on it. An 88.2 kHz DAC at 384 kHz does get 441000."""
    rate, fs_capture = int(rate), int(fs_capture)
    if rate <= 0 or fs_capture <= 0:
        raise ValueError(f"rates must be above 0 Hz, not {rate} and {fs_capture}")
    if kind not in ("pcm", "dsd"):
        raise ValueError(f"a rate is of the kind pcm or dsd, not {kind!r}")
    base = _family_base(rate) if kind == "dsd" else rate
    return base * -(-fs_capture // base)


def kaiser_beta(atten_db: float) -> float:
    """Kaiser's shape parameter for a stopband of ``atten_db``: Kaiser's empirical formula for windowed-sinc filter
    design, as the signal-processing textbooks give it; 16.67 for
    160 dB."""
    a = float(atten_db)
    if a > 50.0:
        return 0.1102 * (a - 8.7)
    if a >= 21.0:
        return 0.5842 * (a - 21.0) ** 0.4 + 0.07886 * (a - 21.0)
    return 0.0


def _kernel(d: np.ndarray, cutoff: float, reach: int, beta: float) -> np.ndarray:
    """The kernel at distances ``d`` (capture frames from the output instant to the input sample): a sinc cut off at
    ``cutoff`` cycles a frame under a Kaiser window, I0(beta sqrt(1 - x^2)) / I0(beta), reaching ``reach`` frames
    either side, zero beyond it (the textbook Kaiser-windowed sinc [design 8.2]; Heinzel gives the same window in
    terms of alpha = beta / pi [Heinzel 2002, C.8, eq. 111])."""
    d = np.asarray(d, dtype=np.float64)
    x = d / float(reach)
    inside = np.abs(x) <= 1.0
    w = np.zeros_like(d)
    w[inside] = np.i0(beta * np.sqrt(1.0 - x[inside] * x[inside])) / np.i0(beta)
    return 2.0 * cutoff * np.sinc(2.0 * cutoff * d) * w


def _design(fs_capture: int, fs_grid: int, reach: int) -> tuple:
    """(cut-off in cycles a capture frame, reach in capture frames): the capture's own half rate for a grid at or above
    the capture rate; below it the grid's, with the kernel stretched by the ratio [design 8.2 "Method"]."""
    if fs_grid >= fs_capture:
        return 0.5, int(reach)
    ratio = fs_grid / fs_capture
    return 0.5 * ratio, int(math.ceil(reach / ratio))


def kernel_table(fs_capture: int, fs_grid: int, reach: int = REACH, atten_db: float = ATTEN_DB, *,
                 n_frac: int = N_FRAC, order: int = ORDER) -> KernelTable:
    """The kernel's table for resampling a capture at ``fs_capture`` onto a grid at ``fs_grid`` [design 8.2]. ``n_frac``
    and ``order`` are the defaults chosen for the acceptance; other values are for tests that show why. The same
    arguments give the same (read-only) table object."""
    fs_capture, fs_grid, reach, n_frac, order = int(fs_capture), int(fs_grid), int(reach), int(n_frac), int(order)
    if fs_capture <= 0 or fs_grid <= 0:
        raise ValueError(f"rates must be above 0 Hz, not {fs_capture} and {fs_grid}")
    if reach < 1 or n_frac < 1:
        raise ValueError(f"reach and n_frac must be 1 or more, not {reach} and {n_frac}")
    if order not in ORDERS:
        raise ValueError(f"order must be 1 (linear) or 3 (Lagrange), not {order}")
    if not float(atten_db) > 0.0:
        raise ValueError(f"the window's attenuation must be above 0 dB, not {atten_db}")
    return _table(fs_capture, fs_grid, reach, float(atten_db), n_frac, order)


@functools.lru_cache(maxsize=8)
def _table(fs_capture: int, fs_grid: int, reach: int, atten_db: float, n_frac: int, order: int) -> KernelTable:
    cutoff, r = _design(fs_capture, fs_grid, reach)
    beta = kaiser_beta(atten_db)
    u = (np.arange(n_frac + 4, dtype=np.float64) - 1.0) / n_frac
    j = np.arange(2 * r, dtype=np.float64)
    table = _kernel(u[:, None] + (r - 1) - j[None, :], cutoff, r, beta)
    table.flags.writeable = False
    return KernelTable(table=table, n_frac=n_frac, reach=r, order=order, cutoff=cutoff, beta=beta,
                       atten_db=atten_db, fs_capture=fs_capture, fs_grid=fs_grid)


def kernel_exact(kt: KernelTable, u) -> np.ndarray:
    """The kernel evaluated afresh at fractions ``u`` in [0, 1): [len(u), 2 reach], tap j at distance
    u + reach - 1 - j. What the table stands for ([design T15] compares the two)."""
    u = np.atleast_1d(np.asarray(u, dtype=np.float64))
    j = np.arange(2 * kt.reach, dtype=np.float64)
    return _kernel(u[:, None] + (kt.reach - 1) - j[None, :], kt.cutoff, kt.reach, kt.beta)


def _rows(kt: KernelTable, u: np.ndarray) -> np.ndarray:
    """The kernel read from the table at fractions ``u`` as the compiled loop reads it: linear between rows, or the
    four-point Lagrange interpolation of the textbooks between rows r0 - 1 .. r0 + 2 [design 8.2 "Speed"]."""
    sf = u * kt.n_frac
    rf = np.floor(sf)
    t = (sf - rf)[:, None]
    r0 = rf.astype(np.int64) + 1
    tab = kt.table
    if kt.order == 1:
        return (1.0 - t) * tab[r0] + t * tab[r0 + 1]
    wm = -t * (t - 1.0) * (t - 2.0) / 6.0
    w0 = (t + 1.0) * (t - 1.0) * (t - 2.0) / 2.0
    w1 = -(t + 1.0) * t * (t - 2.0) / 2.0
    w2 = (t + 1.0) * t * (t - 1.0) / 6.0
    return wm * tab[r0 - 1] + w0 * tab[r0] + w1 * tab[r0 + 1] + w2 * tab[r0 + 2]


def kernel_from_table(kt: KernelTable, u) -> np.ndarray:
    """The kernel at fractions ``u`` in [0, 1) as read from the table: [len(u), 2 reach]."""
    u = np.atleast_1d(np.asarray(u, dtype=np.float64))
    if u.size and not (np.all(u >= 0.0) and np.all(u < 1.0)):
        raise ValueError("fractions of a frame must lie in [0, 1)")
    return _rows(kt, u)


def table_error(kt: KernelTable, n: int = 4001) -> float:
    """The table's own error: the largest, over ``n`` fractions spread across a frame, of the sum over every tap of
    |kernel read from the table - kernel evaluated afresh|. It bounds what the table adds to an output for an input of
    peak 1 ([design 8.2 "Speed"]; [design T15] asserts it under the acceptance)."""
    u = (np.arange(n, dtype=np.float64) + 0.5) / n
    err = 0.0
    for s in range(0, n, CHUNK):
        uu = u[s:s + CHUNK]
        err = max(err, float(np.max(np.sum(np.abs(_rows(kt, uu) - kernel_exact(kt, uu)), axis=1))))
    return err


# --- Positions and the resampler -------------------------------------------------------------------------------------

def positions(fit: ClockFit, fs_grid: int, start_t: float, n: int) -> np.ndarray:
    """The capture frames (fractional) of grid samples 0 .. n - 1: grid sample m is at DAC time start_t + m / fs_grid,
    taken back to the capture through the fit [design 8.1]."""
    n = int(n)
    if n < 0:
        raise ValueError(f"n must be 0 or more, not {n}")
    t = float(start_t) + np.arange(n, dtype=np.float64) / float(fs_grid)
    return np.asarray(fit.capture_frame(t), dtype=np.float64)


def _check_inputs(x, pos, kt: KernelTable):
    xa = np.ascontiguousarray(x, dtype=np.float64)
    if xa.ndim != 1:
        raise ValueError(f"x must be one-dimensional, not of shape {xa.shape}")
    p = np.ascontiguousarray(pos, dtype=np.float64)
    if p.ndim != 1:
        raise ValueError(f"positions must be one-dimensional, not of shape {p.shape}")
    if p.size and not (np.all(np.isfinite(p)) and float(np.max(np.abs(p))) < 2.0 ** 52):
        raise ValueError("positions must be finite frame numbers")
    if kt.order not in ORDERS:
        raise ValueError(f"order must be 1 (linear) or 3 (Lagrange), not {kt.order}")
    if kt.table.shape != (kt.n_frac + 4, 2 * kt.reach):
        raise ValueError(f"the table must have shape ({kt.n_frac + 4}, {2 * kt.reach}), not {kt.table.shape}")
    return xa, p


def resample_numpy(x: np.ndarray, pos: np.ndarray, kt: KernelTable, *, chunk: int = CHUNK) -> np.ndarray:
    """The definition of the resampler, which the compiled loop follows [design 8.2]: for each output position p,
    i = floor(p), u = p - i,
    y = sum over j < 2 reach of x[i - reach + 1 + j] K(u, j), with x outside [0, len) taken as zero and K read from
    the table as ``kernel_from_table`` reads it. Vectorised over ``chunk`` outputs at a time."""
    xa, p = _check_inputs(x, pos, kt)
    n, taps = xa.size, 2 * kt.reach
    out = np.zeros(p.size, dtype=np.float64)
    if n == 0 or p.size == 0:
        return out
    j = np.arange(taps, dtype=np.int64)
    for s in range(0, p.size, int(chunk)):
        pp = p[s:s + chunk]
        fl = np.floor(pp)
        k = _rows(kt, pp - fl)
        idx = fl.astype(np.int64)[:, None] - (kt.reach - 1) + j[None, :]
        inside = (idx >= 0) & (idx < n)
        xs = np.where(inside, xa[np.clip(idx, 0, n - 1)], 0.0)
        out[s:s + pp.size] = np.einsum("ij,ij->i", xs, k)
    return out


def resample(x: np.ndarray, pos: np.ndarray, kt: KernelTable, *, native: Optional[bool] = None) -> np.ndarray:
    """``x`` (one channel of capture frames) at the fractional frames ``pos``, through the kernel table.

    ``native`` None: the compiled loop when the library is available, else the NumPy reference with a notice
    (``dac.native.SlowFallback``). True: the compiled loop, or ``dac.native.NativeUnavailable`` saying why not. False:
    the NumPy reference without a notice. The two agree to rounding [design T15]."""
    xa, p = _check_inputs(x, pos, kt)
    if native is False:
        return resample_numpy(xa, p, kt)
    from dac import native as N
    if N.available():
        try:
            return N.resample_rows(xa, p, kt.table, kt.n_frac, kt.reach, kt.order)
        except N.NativeUnavailable:
            if native is True:
                raise
    if native is True:
        raise N.NativeUnavailable(N.unavailable_reason() or "the compiled library is not available")
    why = N.unavailable_reason() or "the compiled library is not available"
    warnings.warn(f"The compiled resampler is not available ({why}); the NumPy reference runs instead, which is slow.",
                  N.SlowFallback, stacklevel=2)
    return resample_numpy(xa, p, kt)


# --- The record on the grid -------------------------------------------------------------------------------------------

def margin_frames(fs: int, reach: int, lead_s: float, offset_max_ppm: float, record_frames: int) -> int:
    """Capture frames needed beyond a record of ``record_frames`` [design 8.2 "Margin"]: the kernel's reach off each
    end, the lead-in before the DAC's tone is steady [design 7.4], the largest clock offset allowed for times the
    record, and GUARD_FRAMES for the rounding at the ends. ``reach`` is the table's (capture frames)."""
    if fs <= 0 or reach < 0 or lead_s < 0 or record_frames < 0:
        raise ValueError("margin_frames needs a rate above 0 and a reach, lead-in and record of 0 or more")
    return (2 * int(reach) + int(math.ceil(float(lead_s) * fs))
            + int(math.ceil(abs(float(offset_max_ppm)) * 1e-6 * record_frames)) + GUARD_FRAMES)


def grid_period(period_dac: int, rate: int, fs_grid: int) -> int:
    """The signal's period in grid samples; ValueError when it is not a whole number (a DSD period that is not a
    whole number of PCM-family frames)."""
    num = int(period_dac) * int(fs_grid)
    if num % int(rate):
        raise ValueError(f"a period of {int(period_dac)} frames at {int(rate)} Hz is not a whole number of samples "
                         f"on the {int(fs_grid)} Hz grid")
    return num // int(rate)


def to_grid(capture: Capture, fit: ClockFit, period_dac: int, rate: int, *, kind: str, periods: Optional[int] = None,
            lead_s: float = 0.0, native: Optional[bool] = None) -> GridRecord:
    """The capture on the DAC's grid [design 8.2]: both channels resampled at the instants the fit gives, a whole number
    of the signal's periods long.

    The grid starts on a whole DAC frame (start_t a whole number of 1/rate seconds, so frame round(start_t rate) of
    the signal as sent is at grid sample 0) after ``lead_s`` seconds of capture and the kernel's reach. ``periods``
    None takes as many whole periods as the capture holds; a number asks for exactly that many, and a capture too short
    for them is a ValueError saying how many frames more it needs. ``period_dac`` 0 (a signal with no period) takes
    every grid sample the capture holds, with ``periods`` 0. ``kind``: what ``rate`` is ("pcm" or "dsd", grid_rate)."""
    fs_c, rate, period_dac = int(capture.fs), int(rate), int(period_dac)
    if int(fit.fs_capture) != fs_c:
        raise ValueError(f"the fit is for {fit.fs_capture} Hz capture, the capture is at {fs_c} Hz")
    if int(fit.rate) != rate:
        raise ValueError(f"the fit is for a DAC at {fit.rate} Hz, not {rate} Hz")
    if period_dac < 0 or (periods is not None and int(periods) < 1):
        raise ValueError("period_dac must be 0 or more and periods 1 or more")
    if period_dac == 0 and periods is not None:
        raise ValueError("a signal with no period cannot be asked for a number of periods")
    if lead_s < 0:
        raise ValueError(f"the lead-in must be 0 s or more, not {lead_s}")
    left = np.asarray(capture.left, dtype=np.float64)
    right = np.asarray(capture.right, dtype=np.float64)
    if left.shape != right.shape or left.ndim != 1:
        raise ValueError("the capture's two channels must be one-dimensional and of one length")
    fs_g = grid_rate(rate, fs_c, kind)
    kt = kernel_table(fs_c, fs_g)
    p_grid = grid_period(period_dac, rate, fs_g) if period_dac else 0
    n_c = left.size
    # every tap of the first and last outputs inside the capture, with a frame to spare at each end
    p_lo = int(math.ceil(lead_s * fs_c)) + kt.reach
    p_hi = n_c - kt.reach - 2
    if p_hi <= p_lo:
        raise ValueError(f"a capture of {n_c} frames is too short for the kernel's reach ({kt.reach} frames each "
                         f"side) and the lead-in")
    t_lo, t_hi = (float(v) for v in fit.dac_time(np.array([p_lo, p_hi], dtype=np.float64)))
    start_t = math.ceil(t_lo * rate) / rate
    if start_t < t_lo:                 # the division rounded under the lead-in: the next frame
        start_t = (math.ceil(t_lo * rate) + 1) / rate
    avail = int(math.floor((t_hi - start_t) * fs_g)) + 1 if t_hi >= start_t else 0
    if p_grid:
        most = avail // p_grid
        want = most if periods is None else int(periods)
        if want < 1 or want > most:
            need = int(math.ceil((max(want, 1) * p_grid - avail) * fs_c / fs_g)) + 1
            raise ValueError(f"the capture holds {most} whole periods of {p_grid} grid samples after the lead-in and "
                             f"the kernel's reach; {max(want, 1)} need about {need} capture frames more")
        n_out, got = want * p_grid, want
    else:
        if avail < 1:
            raise ValueError("the capture holds no grid samples after the lead-in and the kernel's reach")
        n_out, got = avail, 0
    pos = positions(fit, fs_g, start_t, n_out)
    return GridRecord(fs=fs_g, left=resample(left, pos, kt, native=native), right=resample(right, pos, kt, native=native),
                      period=p_grid, periods=got, fit=fit, start_t=float(start_t))
