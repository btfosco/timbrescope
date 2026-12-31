"""[design T15], the resampler [design 8.2]: the grid, the kernel's table, the NumPy reference against
the compiled loop, and the acceptance [design 8.2]: nothing above -150 dBc away from a tone at every clock offset, flat
within 0.001 dB to the top of the band in use, and no dependence on the fractional delay. Each acceptance is also shown
to fail for a kernel that is too short or a table that is too coarse, so the checks can catch what they are for.

The tones are computed exactly at the analyzer's instants through a ClockFit, so the only error is the resampler's.
Every test runs with TIMBRESCOPE_NATIVE_DIR pointed at a temporary folder (the compiled library may be built there).

Where the expected figures come from: -150 dBc, 0.001 dB, the offsets of [design 13.3, T3], the reach of 160 samples
and a window for 160 dB (starting values), the grids of 220.5 and 192 kHz, and the speed asked for (a 60 s record at
384 kHz in no longer than it lasted) are all [design 8.2]. Kaiser's window and his formula for its shape,
beta = 0.1102 (A - 8.7) (J. F. Kaiser, 1974; a textbook technique), make the kernel. The method is
the program's own [design 8.2]; AES17 asks only that a capture on another clock be resampled at the stimulus rate
[AES17 A.3.3]. The other figures (table errors, the short kernel's droop, the speed-up ratios) were read from this
program's own runs and are held with margins this file chose.
"""
from __future__ import annotations

import math
import time
import warnings

import numpy as np
import pytest

from dac import native as N
from dac import thresholds as T
from dac.clock import resample as R
from dac.model import Capture, ClockFit, GridRecord, spec
from conftest import run_native_dir  # noqa: E402

FS = 192000
ACCEPT = T.RESAMPLER_ACCEPT_DBC      # -150 dBc
FLAT = T.RESAMPLER_FLAT_DB           # 0.001 dB
OFFSETS = T.OFFSETS_PPM              # [design 8.2]'s "every offset of section 13": [design 13.3, T3]'s list
# [design 13.3, T3] in its own words: 0, ±0.01, ±0.1, ±1, ±50, ±200 and ±1000 parts in a million (and values that are
# not round)
T3_ROUND_OFFSETS = (0, 0.01, -0.01, 0.1, -0.1, 1, -1, 50, -50, 200, -200, 1000, -1000)
AMP = 0.5


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    """The compiled library, if it is built at all, goes to a temporary folder of this module's own."""
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    mp.delenv(N.ENV_SWITCH, raising=False)
    mp.delenv(N.ENV_CC, raising=False)
    N.reset()
    yield
    mp.undo()
    N.reset()


def _need_native():
    """Skipped only where no C compiler is found; with one, a build or known-answer check that fails is a failure."""
    if N.available():
        return
    compiler, why = N.find_compiler()
    if compiler is None:
        pytest.skip(f"the compiled library cannot be built here: {why}")
    pytest.fail(f"a C compiler ({compiler}) is here but the compiled library is not available: "
                f"{N.unavailable_reason()}")


def _tones(fit: ClockFit, n: int, tones) -> np.ndarray:
    """Tones (freq Hz on the DAC's grid, peak, phase) computed exactly at capture frames 0 .. n - 1."""
    t = fit.dac_time(np.arange(n, dtype=np.float64))
    x = np.zeros(n)
    for f, a, ph in tones:
        x += a * np.cos(2.0 * np.pi * f * t + ph)
    return x


def _capture(fit: ClockFit, n: int, left, right=()) -> Capture:
    return Capture(fs=fit.fs_capture, left=_tones(fit, n, left), right=_tones(fit, n, right), input_range=0,
                   overloaded=False, spec=spec("sine", fit.rate), digest="")


def _spectrum(y: np.ndarray, fs: int, f: float):
    """(the tone's peak, the worst other line in dBc, the amplitude spectrum, the tone's bin) of a record of whole
    periods: the exact DFT, no window."""
    a = np.abs(np.fft.rfft(y)) * 2.0 / y.size
    b = int(round(f * y.size / fs))
    assert abs(f * y.size / fs - b) < 1e-9, "the tone must sit on a bin of the record"
    others = a.copy()
    others[b] = 0.0
    return a[b], 20.0 * math.log10(max(float(others.max()), 1e-300) / a[b]), a, b


def _capture_frames(seconds: float, ppm: float, lead_s: float = 0.0, reach: int = R.REACH) -> int:
    """A capture long enough for ``seconds`` of DAC time at any offset up to ``ppm``: the record plus margin_frames."""
    record = int(math.ceil(seconds * FS))
    return record + R.margin_frames(FS, reach, lead_s, abs(ppm), record)


# --- the grid ---------------------------------------------------------------------------------------------------------

def test_grid_rate_for_both_families_at_192_and_384_khz():
    assert R.grid_rate(44100, 192000, kind="pcm") == 220500       # [design 8.2]: the 44.1 kHz family at 192 kHz
    assert R.grid_rate(48000, 192000, kind="pcm") == 192000       # [design 8.2]: the 48 kHz family
    assert R.grid_rate(44100, 384000, kind="pcm") == 396900       # the smallest multiple at or above 384 kHz
    assert R.grid_rate(48000, 384000, kind="pcm") == 384000
    assert R.grid_rate(88200, 192000, kind="pcm") == 264600
    assert R.grid_rate(96000, 192000, kind="pcm") == 192000
    assert R.grid_rate(176400, 192000, kind="pcm") == 352800
    assert R.grid_rate(192000, 192000, kind="pcm") == 192000
    assert R.grid_rate(88200, 384000, kind="pcm") == 441000
    assert R.grid_rate(44100, 48000, kind="pcm") == 88200         # a [design 10.4] K3 comparison capture: never narrowed
    # every grid is a whole multiple of the DAC's rate and at or above the capture rate
    for rate in (32000, 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000):
        for fs in (48000, 96000, 192000, 384000):
            g = R.grid_rate(rate, fs, kind="pcm")
            assert g % rate == 0 and g >= fs and g - rate < fs
    # a DSD rate maps to its PCM family
    assert R.grid_rate(2822400, 192000, kind="dsd") == 220500
    assert R.grid_rate(5644800, 192000, kind="dsd") == 220500
    assert R.grid_rate(3072000, 192000, kind="dsd") == 192000
    assert R.grid_rate(12288000, 384000, kind="dsd") == 384000
    assert R.grid_rate(11289600, 384000, kind="dsd") == 396900
    with pytest.raises(ValueError):
        R.grid_rate(0, 192000, kind="pcm")
    with pytest.raises(ValueError):
        R.grid_rate(48000, -1, kind="pcm")
    with pytest.raises(ValueError):
        R.grid_rate(3000000, 192000, kind="dsd")                  # neither family


def test_grid_period_whole_or_refused():
    assert R.grid_period(441, 44100, 220500) == 2205
    assert R.grid_period(12, 48000, 192000) == 48
    assert R.grid_period(6400, 2822400, 220500) == 500     # a DSD period of whole PCM-family frames
    with pytest.raises(ValueError, match="whole number"):
        R.grid_period(100, 2822400, 220500)


# --- the kernel's table -----------------------------------------------------------------------------------------------

def test_table_layout_is_the_contracts():
    # the layout the compiled loop reads [design 8.2 "Speed"]; 160 taps either side [design 8.2]; Kaiser's beta for
    # 160 dB, 0.1102 (A - 8.7) (Kaiser 1974, textbook)
    kt = R.kernel_table(FS, 220500)
    assert (kt.n_frac, kt.reach, kt.order) == (R.N_FRAC, T.RESAMPLER_REACH, R.ORDER) == (512, 160, 3)
    assert kt.table.shape == (kt.n_frac + 4, 2 * kt.reach)
    assert kt.cutoff == 0.5                                  # the capture's own cut-off: the grid is above it
    assert abs(kt.beta - 0.1102 * (160.0 - 8.7)) < 1e-12
    # row r holds the kernel at fraction (r - 1) / n_frac; tap j weights frame floor(p) - reach + 1 + j
    for r in (0, 1, 2, 257, kt.n_frac + 1, kt.n_frac + 3):
        u = (r - 1) / kt.n_frac
        j = np.arange(2 * kt.reach)
        want = R._kernel(u + kt.reach - 1 - j, kt.cutoff, kt.reach, kt.beta)
        assert np.array_equal(kt.table[r], want)
    # at fraction 0 the sinc cut at the capture's half rate passes the frame itself and nothing else
    row1 = kt.table[1]
    assert abs(row1[kt.reach - 1] - 1.0) < 1e-15
    assert np.max(np.abs(np.delete(row1, kt.reach - 1))) < 1e-15
    # the same arguments give the same read-only table
    assert R.kernel_table(FS, 220500) is kt
    assert not kt.table.flags.writeable
    # the constants are the thresholds' own objects
    assert R.REACH is T.RESAMPLER_REACH and R.ATTEN_DB is T.RESAMPLER_ATTEN_DB
    assert R.ACCEPT_DBC is T.RESAMPLER_ACCEPT_DBC and R.FLAT_DB is T.RESAMPLER_FLAT_DB


def test_a_grid_below_the_capture_rate_takes_its_own_cut_off_and_stretches_the_kernel():
    kt = R.kernel_table(FS, 176400)
    assert abs(kt.cutoff - 0.5 * 176400 / FS) < 1e-15
    assert kt.reach == math.ceil(160 * FS / 176400) == 175
    assert kt.table.shape == (kt.n_frac + 4, 350)


@pytest.mark.parametrize("fs_c, fs_g", [(192000, 192000), (192000, 220500), (384000, 396900), (192000, 176400)])
def test_the_tables_own_error_is_under_the_acceptance(fs_c, fs_g):
    """[design 8.2 "Speed"]: the table's spacing and the interpolation's order keep the kernel's error, summed over
    every tap (what it can add to an output of a full-scale input), under -150 dB; with N_FRAC = 512 and Lagrange it
    is under -190 dB."""
    kt = R.kernel_table(fs_c, fs_g)
    err_db = 20.0 * math.log10(R.table_error(kt))
    assert err_db < ACCEPT
    assert err_db < -190.0


def test_a_coarse_table_fails_the_same_check():
    """The same check catches a table too coarse for it: linear between 64 rows misses by about -62 dB, Lagrange
    between 64 rows by about -130 dB."""
    assert 20.0 * math.log10(R.table_error(R.kernel_table(FS, FS, n_frac=64, order=1))) > ACCEPT
    assert 20.0 * math.log10(R.table_error(R.kernel_table(FS, FS, n_frac=64, order=3))) > ACCEPT


def test_kernel_table_refuses_bad_arguments():
    for bad in (dict(fs_capture=0, fs_grid=FS), dict(fs_capture=FS, fs_grid=FS, reach=0),
                dict(fs_capture=FS, fs_grid=FS, n_frac=0), dict(fs_capture=FS, fs_grid=FS, order=2),
                dict(fs_capture=FS, fs_grid=FS, atten_db=0.0)):
        with pytest.raises(ValueError):
            R.kernel_table(**bad)


# --- the NumPy reference and the compiled loop ------------------------------------------------------------------------

def _random_positions(n_in: int, n_out: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    pos = rng.uniform(-400.0, n_in + 400.0, n_out)        # inside, near both ends and off them
    pos[:6] = [0.0, 0.5, n_in - 1.0, n_in - 0.25, -1e-12, 1.0 - 2.0 ** -40]
    return pos


@pytest.mark.parametrize("order", [1, 3])
@pytest.mark.parametrize("fs_g", [220500, 176400])
def test_compiled_and_numpy_paths_agree(order, fs_g):
    _need_native()
    kt = R.kernel_table(FS, fs_g, order=order)
    x = np.random.default_rng(3).standard_normal(6000)
    pos = _random_positions(x.size, 5000, 4)
    ref = R.resample(x, pos, kt, native=False)
    got = R.resample(x, pos, kt, native=True)
    assert np.max(np.abs(got - ref)) <= 1e-9 * np.max(np.abs(ref))
    # a position wholly off the capture reads zero on both paths
    far = np.array([-1000.0, x.size + 1000.0])
    assert np.all(R.resample(x, far, kt, native=False) == 0.0)
    assert np.all(R.resample(x, far, kt, native=True) == 0.0)


def test_compiled_and_numpy_to_grid_agree():
    _need_native()
    fit = ClockFit.of(FS, 44100, ppm=-123.7, drift_ppm_per_s=0.01, a0=0.37)
    cap = _capture(fit, 30000, [(20000.0, AMP, 0.3)], [(997.0, AMP, 1.1)])
    a = R.to_grid(cap, fit, 441, 44100, native=False, kind="pcm")
    b = R.to_grid(cap, fit, 441, 44100, native=True, kind="pcm")
    for u, v in ((a.left, b.left), (a.right, b.right)):
        assert u.shape == v.shape and np.max(np.abs(u - v)) <= 1e-9 * np.max(np.abs(u))


def test_without_the_library_the_reference_runs_with_a_notice(monkeypatch):
    kt = R.kernel_table(FS, 220500)
    x = np.random.default_rng(5).standard_normal(2000)
    pos = np.linspace(200.0, 1700.0, 900)
    want = R.resample_numpy(x, pos, kt)
    monkeypatch.setenv(N.ENV_SWITCH, "off")
    N.reset()
    try:
        with pytest.warns(N.SlowFallback):
            got = R.resample(x, pos, kt)
        assert np.array_equal(got, want)
        with pytest.raises(N.NativeUnavailable):
            R.resample(x, pos, kt, native=True)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert np.array_equal(R.resample(x, pos, kt, native=False), want)
    finally:
        monkeypatch.delenv(N.ENV_SWITCH)
        N.reset()


def test_resample_refuses_bad_input():
    kt = R.kernel_table(FS, FS)
    with pytest.raises(ValueError):
        R.resample(np.zeros((10, 2)), np.array([1.0]), kt, native=False)
    with pytest.raises(ValueError):
        R.resample(np.zeros(10), np.array([np.nan]), kt, native=False)
    with pytest.raises(ValueError):
        R.resample(np.zeros(10), np.zeros((2, 2)), kt, native=False)


# --- the acceptance of [design 8.2] -----------------------------------------------------------------------------------

def test_the_offsets_tried_are_every_offset_of_section_13():
    """[design 8.2] asks for every offset of [design 13.3, T3], the smallest (0.01 and 0.1 ppm, which still move the
    instants off whole frames because the fit's a0 is not zero) among them, and values that are not round."""
    assert set(T3_ROUND_OFFSETS) <= set(OFFSETS)
    assert any(abs(p) != round(abs(p)) and abs(p) > 1 for p in OFFSETS)


@pytest.mark.parametrize("rate, f_hi, period", [(48000, 20000.0, 48000), (44100, 20000.0, 44100)])
def test_nothing_above_minus_150_dbc_at_every_offset(rate, f_hi, period):
    """[design 8.2]'s acceptance: a 20 kHz tone (left) and a 997 Hz one (right), exact at the analyzer's instants for a
    DAC at each offset, on the grid for one second of whole periods (the 997 Hz tone's own): nothing above -150 dBc away
    from the tone in the exact spectrum. The capture is the record plus margin_frames, no more."""
    for ppm in OFFSETS:
        fit = ClockFit.of(FS, rate, ppm=ppm, a0=0.0123)
        cap = _capture(fit, _capture_frames(period / rate, ppm), [(f_hi, AMP, 0.3)], [(997.0, AMP, -0.7)])
        g = R.to_grid(cap, fit, period, rate, periods=1, kind="pcm")
        assert g.fs == R.grid_rate(rate, FS, kind="pcm") and g.left.size == g.period == period * g.fs // rate
        for y, f in ((g.left, f_hi), (g.right, 997.0)):
            a, worst, _, _ = _spectrum(y, g.fs, f)
            assert worst < ACCEPT, (rate, ppm, f, worst)
            assert abs(20.0 * math.log10(a / AMP)) < FLAT, (rate, ppm, f)


def test_a_changing_ratio_needs_nothing_more():
    """The fit's drift term moves every output instant on its own: 0.1 ppm a second across the record still leaves
    nothing above -150 dBc."""
    fit = ClockFit.of(FS, 48000, ppm=-37.3, drift_ppm_per_s=0.1, a0=0.2)
    cap = _capture(fit, _capture_frames(0.5, 40), [(20000.0, AMP, 0.0)])
    g = R.to_grid(cap, fit, 24000, 48000, periods=1, kind="pcm")
    assert _spectrum(g.left, g.fs, 20000.0)[1] < ACCEPT


def test_a_grid_below_the_capture_rate_meets_the_acceptance():
    """The stretched kernel (grid 176400 Hz from a 192 kHz capture) at a non-round offset."""
    kt = R.kernel_table(FS, 176400)
    fit = ClockFit.of(FS, 176400, ppm=-123.7)
    n_out = 176400 // 10                                  # 0.1 s: 20 kHz on a bin
    x = _tones(fit, int(0.1 * FS) + 2 * kt.reach + 400, [(20000.0, AMP, 0.4)])
    y = R.resample(x, R.positions(fit, 176400, 0.001, n_out), kt)
    a, worst, _, _ = _spectrum(y, 176400, 20000.0)
    assert worst < ACCEPT and abs(20.0 * math.log10(a / AMP)) < FLAT


@pytest.mark.parametrize("f", [92000.0, 95000.0])
def test_a_grid_below_the_capture_rate_keeps_out_what_lies_above_its_half_rate(f):
    """What the lower cut-off is for: a tone between the grid's half rate (88.2 kHz) and the capture's (96 kHz) would
    fold back into the grid's band. Through the stretched kernel nothing of it is left above -150 dBc anywhere on the
    grid; through a kernel that kept the capture's cut-off it folds back at nearly its full level."""
    fs_g = 176400
    fit = ClockFit.of(FS, fs_g, ppm=-123.7)
    n_out = fs_g // 10
    for kt, kept_out in ((R.kernel_table(FS, fs_g), True), (R.kernel_table(FS, FS), False)):
        x = _tones(fit, int(0.1 * FS) + 2 * kt.reach + 400, [(f, AMP, 0.4)])
        y = R.resample(x, R.positions(fit, fs_g, 0.001, n_out), kt, native=False)
        worst = 20.0 * math.log10(max(float(np.max(np.abs(np.fft.rfft(y)) * 2.0 / y.size)), 1e-300) / AMP)
        assert (worst < ACCEPT) is kept_out, (f, kept_out, worst)
        if not kept_out:
            assert worst > -3.0


def _grid_tone(rate: int, f: float, ppm: float, seconds: float, *, a0: float = 0.0, kt=None, start_t: float = 0.002):
    """A tone through the resampler onto the grid, ``seconds`` of whole periods, with a table of choice."""
    fs_g = R.grid_rate(rate, FS, kind="pcm")
    kt = kt or R.kernel_table(FS, fs_g)
    fit = ClockFit.of(FS, rate, ppm=ppm, a0=a0)
    n_out = int(round(seconds * fs_g))
    x = _tones(fit, int((seconds + start_t) * FS * 1.002) + 2 * kt.reach + 64, [(f, AMP, 0.3)])
    return R.resample(x, R.positions(fit, fs_g, start_t, n_out), kt), fs_g


@pytest.mark.parametrize("rate", [192000, 176400, 44100])
def test_flat_to_the_top_of_the_band(rate):
    """Tones at 1, 10, 20, 40 and 80 kHz at 192 kHz capture keep their level within 0.001 dB, at round and non-round
    offsets (which walk the output instants across every fraction of a frame), on the 192000, 352800 and 220500 Hz
    grids (the last the one every 44.1 kHz-family DAC is measured on)."""
    assert R.grid_rate(rate, FS, kind="pcm") in (192000, 352800, 220500)
    for f in (1000.0, 10000.0, 20000.0, 40000.0, 80000.0):
        for ppm in (0, 37.3, -123.7, 1000):
            y, fs_g = _grid_tone(rate, f, ppm, 0.05)
            a, worst, _, _ = _spectrum(y, fs_g, f)
            assert abs(20.0 * math.log10(a / AMP)) < FLAT, (rate, f, ppm)
            assert worst < ACCEPT, (rate, f, ppm, worst)


def test_a_short_kernel_fails_flatness_and_the_acceptance():
    """The checks can fail: a kernel reaching 16 samples with a window for 60 dB droops by about 0.006 dB at 80 kHz
    and leaves lines near -64 dBc."""
    crude = R.kernel_table(FS, FS, 16, 60.0)
    y, fs_g = _grid_tone(FS, 80000.0, 37.3, 0.05, kt=crude)
    a, worst, _, _ = _spectrum(y, fs_g, 80000.0)
    assert abs(20.0 * math.log10(a / AMP)) > FLAT
    assert worst > ACCEPT


@pytest.mark.parametrize("f", [20000.0, 80000.0])
def test_no_dependence_on_the_fractional_delay(f):
    """The same tone with the capture's instants moved by 0, 0.1, 0.25, 1/3, 0.5 and 0.999 of a frame reads within
    0.0005 dB (0.1, 1/3 and 0.999 fall between the table's rows, so the interpolation is read as well as the rows);
    and at 250 ppm, where the fraction walks round once every 4000 frames (48 Hz), nothing shows at 48 Hz or its
    multiples either side of the tone."""
    fracs = (0.0, 0.1, 0.25, 1.0 / 3.0, 0.5, 0.999)
    assert any(abs(o * R.N_FRAC - round(o * R.N_FRAC)) > 0.01 for o in fracs)    # not only on table rows
    levels = []
    for off in fracs:
        y, fs_g = _grid_tone(FS, f, 0.0, 0.05, a0=-off / FS)
        a, worst, _, _ = _spectrum(y, fs_g, f)
        assert worst < ACCEPT
        levels.append(20.0 * math.log10(a / AMP))
    assert max(levels) - min(levels) < 0.0005, levels
    y, fs_g = _grid_tone(FS, f, 250.0, 0.25)
    a, _, spec_, b = _spectrum(y, fs_g, f)
    step = int(round(250e-6 * FS * 0.25))                  # 48 Hz in bins of 4 Hz
    assert step == 12
    for k in range(1, 9):
        for side in (-1, 1):
            assert 20.0 * math.log10(max(spec_[b + side * k * step], 1e-300) / a) < ACCEPT, (k, side)


def test_a_table_too_coarse_shows_the_fractional_delay():
    """The checks can fail: a kernel read linearly between two rows a frame reads differently at 0.25 of a frame than
    at 0 and puts sidebands at multiples of 48 Hz at 250 ppm."""
    coarse = R.kernel_table(FS, FS, n_frac=2, order=1)
    levels = [20.0 * math.log10(_spectrum(_grid_tone(FS, 20000.0, 0.0, 0.05, a0=-off / FS, kt=coarse)[0], FS,
                                          20000.0)[0] / AMP) for off in (0.0, 0.25, 0.5)]
    assert max(levels) - min(levels) > 0.0005
    y, fs_g = _grid_tone(FS, 20000.0, 250.0, 0.25, kt=coarse)
    a, _, spec_, b = _spectrum(y, fs_g, 20000.0)
    worst_side = max(spec_[b + s * k * 12] for k in range(1, 9) for s in (-1, 1))
    assert 20.0 * math.log10(worst_side / a) > ACCEPT


# --- the record on the grid -------------------------------------------------------------------------------------------

def test_margin_frames_adds_reach_lead_offset_and_guard():
    assert R.margin_frames(192000, 160, 0.5, 1000, 192000) == 2 * 160 + 96000 + 192 + R.GUARD_FRAMES
    assert R.margin_frames(192000, 160, 0.0, -50, 1000000) == 320 + 50 + R.GUARD_FRAMES
    assert R.margin_frames(384000, 175, 0.0, 0, 0) == 350 + R.GUARD_FRAMES
    with pytest.raises(ValueError):
        R.margin_frames(0, 160, 0.0, 0, 10)


def test_to_grid_starts_on_a_whole_dac_frame_after_the_lead_in_and_the_reach():
    rate, period, lead = 44100, 441, 0.05
    fit = ClockFit.of(FS, rate, ppm=-1000, a0=1.234567)
    phase = 0.9
    n = _capture_frames(0.2, 1000, lead_s=lead)
    cap = _capture(fit, n, [(20000.0, AMP, phase)], [(997.0, 0.1, 0.0)])
    g = R.to_grid(cap, fit, period, rate, lead_s=lead, kind="pcm")
    assert isinstance(g, GridRecord)
    assert g.fs == 220500 and g.period == period * 5 and g.left.size == g.periods * g.period
    assert g.right.size == g.left.size and g.fit is fit
    k = g.start_t * rate
    assert abs(k - round(k)) < 1e-6                          # a whole DAC frame
    p = R.positions(fit, g.fs, g.start_t, g.left.size)
    kt = R.kernel_table(FS, g.fs)
    assert p[0] >= lead * FS + kt.reach - 1                  # after the lead-in and the reach
    assert p[-1] <= n - kt.reach - 1                         # every tap inside the capture
    assert p[0] - (lead * FS + kt.reach) < FS / rate + 1     # and no later than it need be
    # as many whole periods as the capture holds: one more would not fit
    with pytest.raises(ValueError, match="capture frames more"):
        R.to_grid(cap, fit, period, rate, periods=g.periods + 1, lead_s=lead, kind="pcm")
    # phases compare with the signal as sent: the tone's phase at grid sample 0 is its phase at DAC time start_t
    X = np.fft.rfft(g.left)
    b = int(round(20000.0 * g.left.size / g.fs))
    want = phase + 2.0 * np.pi * 20000.0 * g.start_t
    assert abs((np.angle(X[b]) - want + np.pi) % (2.0 * np.pi) - np.pi) < 1e-6


def test_record_plus_margin_is_enough_at_the_largest_offset():
    """A capture of exactly the record plus margin_frames holds the periods asked for at either extreme offset; one
    tenth shorter it does not, and says so."""
    rate, period, periods = 48000, 4800, 3
    record = int(math.ceil(periods * period * FS / rate))
    for ppm in (1000, -1000):
        fit = ClockFit.of(FS, rate, ppm=ppm)
        n = record + R.margin_frames(FS, R.REACH, 0.02, 1000, record)
        g = R.to_grid(_capture(fit, n, [(1000.0, AMP, 0.0)]), fit, period, rate, periods=periods, lead_s=0.02,
                      kind="pcm")
        assert g.periods == periods and g.left.size == periods * period * 4
        short = _capture(fit, int(0.9 * n), [(1000.0, AMP, 0.0)])
        with pytest.raises(ValueError, match="capture frames more"):
            R.to_grid(short, fit, period, rate, periods=periods, lead_s=0.02, kind="pcm")


def test_to_grid_with_no_period_and_refusals():
    fit = ClockFit.of(FS, 48000, ppm=12.0)
    cap = _capture(fit, 4000, [(1000.0, AMP, 0.0)])
    g = R.to_grid(cap, fit, 0, 48000, kind="pcm")
    assert g.period == 0 and g.periods == 0 and g.left.size > 3000
    with pytest.raises(ValueError):
        R.to_grid(cap, fit, 0, 48000, periods=2, kind="pcm")
    with pytest.raises(ValueError, match="not 44100"):
        R.to_grid(cap, fit, 48, 44100, kind="pcm")                       # the fit is for another rate
    with pytest.raises(ValueError):
        R.to_grid(cap, ClockFit.of(96000, 48000), 48, 48000, kind="pcm")  # the fit is for another capture rate
    with pytest.raises(ValueError, match="too short"):
        R.to_grid(_capture(fit, 300, [(1000.0, AMP, 0.0)]), fit, 48, 48000, kind="pcm")
    dsd = ClockFit.of(FS, 2822400)
    with pytest.raises(ValueError, match="whole number"):
        R.to_grid(_capture(dsd, 4000, [(1000.0, AMP, 0.0)]), dsd, 100, 2822400, kind="dsd")


# --- speed [design 8.2 "Speed"] ---------------------------------------------------------------------------------------
# [design 8.2] asks that resampling take no longer than the capture lasted (a 60 s record at 384 kHz). What makes it so,
# and what these tests hold without timing anything (a wall-clock limit fails on a loaded machine): both channels go
# through the compiled row kernel in one call each, whatever the record's length; each output costs 2 reach taps read
# from the kernel's table, which is made once for a pair of rates and reused, never evaluated afresh for a product; the
# NumPy reference is not touched. So the work is a fixed count per grid sample, linear in the record. (A full 60 s at
# 384 kHz took about 9 s on a current machine when it was timed.) The counts do not bound what each output costs, so the
# compiled kernel is also timed against the NumPy reference doing the same 2 reach taps an output on the same block, the
# two taken together and each the best of several: a ratio, which the machine's speed and load cancel out of.

class _Work:
    """Counts what to_grid does: the compiled row kernel's calls and outputs, the kernel's evaluations (points) and
    the NumPy reference's calls."""

    def __init__(self, monkeypatch):
        self.rows, self.kernel_points, self.numpy_calls = [], 0, 0
        rows, kernel, ref = N.resample_rows, R._kernel, R.resample_numpy

        def counted_rows(x, positions, table, n_frac, reach, order):
            self.rows.append((int(np.size(positions)), int(np.shape(table)[1])))
            return rows(x, positions, table, n_frac, reach, order)

        def counted_kernel(d, *a, **k):
            self.kernel_points += int(np.size(d))
            return kernel(d, *a, **k)

        def counted_numpy(*a, **k):
            self.numpy_calls += 1
            return ref(*a, **k)

        monkeypatch.setattr(N, "resample_rows", counted_rows)
        monkeypatch.setattr(R, "_kernel", counted_kernel)
        monkeypatch.setattr(R, "resample_numpy", counted_numpy)


def _check_work(work, g, reach):
    """Both channels in one compiled call each, every output 2 reach taps from a table made earlier."""
    assert work.numpy_calls == 0
    assert work.kernel_points == 0, "the kernel was evaluated afresh, not read from its table"
    assert work.rows == [(g.left.size, 2 * reach), (g.right.size, 2 * reach)], work.rows[:4]


def test_a_192_khz_capture_goes_through_the_compiled_path_one_call_a_channel(monkeypatch):
    """Both channels of a capture at 192 kHz onto the 220500 Hz grid (the larger of the two families'): one compiled
    call a channel, 2 reach taps an output, the table made once and reused (two seconds here: the counts do not depend
    on the length, as the 384 kHz test shows)."""
    _need_native()
    fit = ClockFit.of(FS, 44100, ppm=37.3)
    cap = _capture(fit, 2 * FS, [(997.0, AMP, 0.0)], [(20000.0, AMP, 0.0)])
    kt = R.kernel_table(FS, 220500)                          # the table once, before the work is counted
    assert R.kernel_table(FS, 220500) is kt                  # ... and the same object again: made once, kept
    work = _Work(monkeypatch)
    g = R.to_grid(cap, fit, 44100, 44100, native=True, kind="pcm")
    assert g.periods == 1 and g.fs == 220500
    _check_work(work, g, kt.reach)
    assert kt.reach == R.REACH and kt.table.shape == (R.N_FRAC + 4, 2 * R.REACH)


def test_the_speed_requirement_at_384_khz_is_linear_in_the_record():
    """[design 8.2]'s requirement as it is stated is for a 60 s record at 384 kHz. Here 2 s and 4 s of 384 kHz capture,
    both channels, onto the 396900 Hz grid (the larger of the two families' at that rate): the same two compiled calls
    for either, the outputs in proportion to the record's whole periods, every one 2 reach taps, and the table made once
    for both, so a 60 s record does thirty times the 2 s record's work and nothing more."""
    _need_native()
    fs = 384000
    fit = ClockFit.of(fs, 44100, ppm=-123.7, a0=0.0123)
    assert R.grid_rate(44100, fs, kind="pcm") == 396900
    kt = R.kernel_table(fs, 396900)                          # the table once, before the work is counted
    outs = {}
    for seconds in (2, 4):
        t = fit.dac_time(np.arange(seconds * fs, dtype=np.float64))
        cap = Capture(fs=fs, left=AMP * np.cos(2.0 * np.pi * 997.0 * t), right=AMP * np.cos(2.0 * np.pi * 20000.0 * t),
                      input_range=0, overloaded=False, spec=spec("sine", 44100), digest="")
        del t
        with pytest.MonkeyPatch.context() as mp:
            work = _Work(mp)
            g = R.to_grid(cap, fit, 44100, 44100, native=True, kind="pcm")
            _check_work(work, g, kt.reach)
        assert g.fs == 396900 and g.periods == seconds - 1
        outs[seconds] = g.left.size
    assert outs == {2: 396900, 4: 3 * 396900}                # a period of the loop is a second of the grid


SPEED_UP_LEAST = 3.0      # [design 8.2 "Speed"]: the compiled kernel against the NumPy reference, per output. About 10
                          # here; at 3 it still meets 60 s of 384 kHz in under the capture's 60 s (the reference itself
                          # would take about two to three times the capture), and a kernel several times slower fails


def _per_output_speed_up(fast, slow, n=20000, repeats=5):
    """How many times faster per output `fast` resamples than `slow`: the same block of n positions on the 396900 Hz
    grid from a 384 kHz capture, the two timed in turn on each repeat, the best time of each kept."""
    kt = R.kernel_table(384000, 396900)
    x = np.random.default_rng(5).standard_normal(n + 4 * kt.reach)
    pos = 2.0 * kt.reach + np.arange(n) * (384000 / 396900) + 0.123
    fast(x, pos[:64], kt)                                     # the library loaded before anything is timed
    best_fast = best_slow = math.inf
    for _ in range(repeats):
        t0 = time.perf_counter()
        a = fast(x, pos, kt)
        t1 = time.perf_counter()
        b = slow(x, pos, kt)
        t2 = time.perf_counter()
        assert a.shape == b.shape == (n,)
        best_fast, best_slow = min(best_fast, t1 - t0), min(best_slow, t2 - t1)
    return best_slow / max(best_fast, 1e-12)


def _compiled(x, pos, kt):
    return N.resample_rows(x, pos, kt.table, kt.n_frac, kt.reach, kt.order)


def test_the_compiled_kernel_is_several_times_the_references_speed_per_output():
    """What the counts leave open: the cost of each output. The compiled kernel against the NumPy reference doing the
    same multiply-adds, a ratio of two timings taken together, not a wall-clock limit."""
    _need_native()
    up = _per_output_speed_up(_compiled, R.resample_numpy)
    assert up >= SPEED_UP_LEAST, f"the compiled resampler is only {up:.1f} times the reference's speed"


def test_the_speed_ratio_catches_a_kernel_that_is_not_compiled_or_is_slow():
    # planted: the NumPy reference standing in for the compiled kernel, about 1 times its own speed
    assert _per_output_speed_up(R.resample_numpy, R.resample_numpy, n=5000, repeats=3) < SPEED_UP_LEAST
    _need_native()

    def slow(x, pos, kt):                                     # planted: the compiled kernel doing each output 40 times
        for _ in range(39):
            _compiled(x, pos, kt)
        return _compiled(x, pos, kt)

    assert _per_output_speed_up(slow, R.resample_numpy, n=5000, repeats=2) < SPEED_UP_LEAST


def test_the_work_counts_catch_a_table_made_afresh_and_a_loop_in_python(monkeypatch):
    """The counts above can fail: a table made again for a call is seen as kernel evaluations, and a resampler that
    calls the compiled kernel a period at a time is seen as more calls."""
    _need_native()
    fit = ClockFit.of(FS, 44100, ppm=37.3)
    cap = _capture(fit, 2 * FS, [(997.0, AMP, 0.0)], [(20000.0, AMP, 0.0)])
    work = _Work(monkeypatch)
    R._table.cache_clear()                                   # planted: the table forgotten, so made inside to_grid
    g = R.to_grid(cap, fit, 44100, 44100, native=True, kind="pcm")
    with pytest.raises(AssertionError, match="evaluated afresh"):
        _check_work(work, g, R.REACH)
    work = _Work(monkeypatch)
    resample = R.resample

    def by_halves(x, pos, kt, *, native=None):              # planted: the outputs in two calls, not one
        h = len(pos) // 2
        return np.concatenate((resample(x, pos[:h], kt, native=native), resample(x, pos[h:], kt, native=native)))

    monkeypatch.setattr(R, "resample", by_halves)
    g = R.to_grid(cap, fit, 44100, 44100, native=True, kind="pcm")
    with pytest.raises(AssertionError):
        _check_work(work, g, R.REACH)
    assert len(work.rows) == 4
