"""The compiled library [design 5.5 and 8.2 "Speed", design 14, Decision 10]: the modulator loops bit for bit
against dac.dsd.reference [design T28], the resampler's row kernel against its definition in NumPy (part of
[design T15]: a Kaiser-windowed sinc read from a table, rows at fractions of a frame, the layout dac.clock.resample's
KernelTable gives and the compiled loop reads [design 8.2]), the cache and the fallbacks. Everything here is the
program's own; the only published thing is SplitMix64 (Steele, Lea and Flood, OOPSLA 2014), which is
compared with the reference module's own generator, not with printed values. Every test points TIMBRESCOPE_NATIVE_DIR at
a temporary folder before anything can build, and the ones that need a compiler skip, saying so, when there is none."""
import hashlib
import math
import os
import re
import stat
import subprocess
import sys
import threading
import time
import warnings
from pathlib import Path

import numpy as np
import pytest

from dac import native as N
from dac.dsd import reference as R
from dac.dsd.modulate import modulate
from dac.dsd.reference import ChainLoop, Dither, ErrorFeedbackLoop
from dac.dsd.referees import FIFTH_ORDER_FF, SEVENTH_ORDER, SEVENTH_ORDER_0DB_SACD_AMP

DSD64 = 2822400
N_BITS = 50000                   # [design T28]: samples per bit-for-bit comparison (the length is this test's choice)


def _need_compiler():
    cc, why = N.find_compiler()
    if cc is None:
        pytest.skip(f"no C compiler, so the compiled library cannot be built here: {why}")
    return cc


@pytest.fixture(scope="module")
def built_dir(tmp_path_factory):
    """One build for the module's comparison tests, in a temporary folder."""
    _need_compiler()
    d = tmp_path_factory.mktemp("native")
    N.build(d)
    return d


@pytest.fixture
def lib(built_dir, monkeypatch):
    monkeypatch.setenv(N.ENV_DIR, str(built_dir))
    monkeypatch.delenv(N.ENV_SWITCH, raising=False)
    monkeypatch.delenv(N.ENV_CC, raising=False)
    assert N.available(), N.unavailable_reason()
    return N


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    """An empty cache of this test's own, the switch and the compiler choice cleared, nothing remembered."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path))
    monkeypatch.delenv(N.ENV_SWITCH, raising=False)
    monkeypatch.delenv(N.ENV_CC, raising=False)
    N.reset()
    yield tmp_path
    N.reset()


def _same(a, b):
    """Every output of the reference and the compiled loop identical: bits, clips, overloads, largest state and
    quantiser input, and the state watch per block."""
    assert a.bits.dtype == b.bits.dtype == np.uint8
    assert a.bits.shape == b.bits.shape
    diff = np.flatnonzero(a.bits != b.bits)
    assert diff.size == 0, f"first differing bit at sample {diff[:1]}"
    assert a.clips == b.clips
    assert a.overloads == b.overloads
    assert a.max_state == b.max_state
    assert a.q_max == b.q_max
    assert np.array_equal(a.state_trace_max, b.state_trace_max)
    assert b.q is None


def _tone(amp, n=N_BITS, f=997.0, rate=DSD64, dc=0.0, quiet=200):
    """A tone plus DC, with exact zeros at the start (so the quantiser meets an input of exactly 0.0)."""
    x = amp * np.sin(2 * np.pi * f / rate * np.arange(n)) + dc
    x[:quiet] = 0.0
    return x


DITHERS = (Dither(), Dither(pp=0.3, seed=12345), Dither(pp=0.05, seed=-7), Dither(pp=1.0, seed=2 ** 64 + 3))


# --- [design T28]: bit for bit ----------------------------------------------------------------------------------------

def test_compiled_dither_generator_is_splitmix64(lib):
    s = 1
    want = []
    for _ in range(1000):
        s, u = R.splitmix64_uniform(s)
        want.append(u)
    assert np.array_equal(lib.splitmix(1, 1000), np.asarray(want))


@pytest.mark.parametrize("dither", DITHERS[:2], ids=["undithered", "dithered"])
def test_seventh_order_referee_bit_for_bit(lib, dither):
    x = _tone(SEVENTH_ORDER_0DB_SACD_AMP * 0.5)        # -6 dB SA-CD
    a = R.run(x, SEVENTH_ORDER, dither)
    b = lib.mod_error_feedback(x, SEVENTH_ORDER, dither)
    _same(a, b)
    assert b.clips == [] and b.bits.mean() == pytest.approx(0.5, abs=0.01)


def test_seventh_order_overloading_bit_for_bit(lib):
    # a DC far beyond the loop's limit: overloads counted, states large; both versions must agree on all of it
    x = np.full(20000, 0.45)
    a = R.run(x, SEVENTH_ORDER)
    b = lib.mod_error_feedback(x, SEVENTH_ORDER)
    _same(a, b)
    assert b.overloads > 1000


@pytest.mark.parametrize("dither", DITHERS[:2], ids=["undithered", "dithered"])
def test_fifth_order_referee_bit_for_bit(lib, dither):
    x = _tone(0.5, dc=0.01)            # 0 dB SA-CD on +-1 outputs, with a small offset
    a = R.run(x, FIFTH_ORDER_FF, dither)
    b = lib.mod_chain(x, FIFTH_ORDER_FF, dither)
    _same(a, b)
    assert b.clips == [0] * 5


def test_fifth_order_running_away_bit_for_bit(lib):
    # 1.1 of full modulation: the states grow without bound (to about 1e20 here) and the counts must still agree
    x = np.full(N_BITS, 1.1)
    a = R.run(x, FIFTH_ORDER_FF)
    b = lib.mod_chain(x, FIFTH_ORDER_FF)
    _same(a, b)
    assert b.max_state > 1e15


def _random_chain(seed, step=2.0, first_pair=False, clip_scale=1.0):
    """A stable chain with random small coefficients, resonators on two pairs and a clipper on every state, the
    later states clipping first. ``first_pair`` puts the resonators on states 0-1 and 2-3 (so g[0] acts) instead of
    1-2 and 3-4; ``step`` scales the clip levels with the outputs (+-step/2), so the loop behaves alike at any step;
    ``clip_scale`` loosens the clippers, letting the quantiser's input pass one step."""
    rng = np.random.default_rng(seed)
    c = tuple(float(v) for v in FIFTH_ORDER_FF.c * (1.0 + 0.05 * rng.standard_normal(5)))
    ga, gb = float(1e-3 * rng.uniform(0.5, 1.5)), float(2e-3 * rng.uniform(0.5, 1.5))
    g = (ga, 0.0, gb, 0.0, 0.0) if first_pair else (0.0, ga, 0.0, gb, 0.0)
    clip = tuple(float(v) for v in (4.0, 3.0, 2.0, 1.5, 1.0) * rng.uniform(0.8, 1.2, 5) * (step / 2.0 * clip_scale))
    return ChainLoop(c=c, g=g, clip=clip, b0=float(rng.uniform(0.9, 1.1)), step=step)


def _random_error_feedback(seed, step, loop_gain):
    """An error-feedback loop that is not the referee: three random sections with poles inside the unit circle, the
    gain set to ``loop_gain`` over the sum of |h| of their impulse response, so the loop stays bounded when below 1."""
    rng = np.random.default_rng(seed)
    sos = []
    for _ in range(3):
        p1, p2 = rng.uniform(0.3, 0.9, 2)
        sos.append((1.0, float(rng.uniform(-1.0, 1.0)), float(rng.uniform(-0.5, 0.5)), float(-(p1 + p2)),
                    float(p1 * p2)))
    h = np.zeros(3000)
    h[0] = 1.0
    for b0, b1, b2, a1, a2 in sos:          # the sections' impulse response, the same recursion as the loop's
        out = np.zeros(h.size)
        s1 = s2 = 0.0
        for i, u in enumerate(h):
            out[i] = b0 * u + s1
            s1 = b1 * u - a1 * out[i] + s2
            s2 = b2 * u - a2 * out[i]
        h = out
    return ErrorFeedbackLoop(sos=tuple(sos), gain=loop_gain / float(np.sum(np.abs(h))), step=step)


def _overloads_over(q, level):
    return int(np.count_nonzero(np.abs(np.asarray(q)) > level))


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize("dither", DITHERS[1:], ids=["dither-a", "dither-b", "dither-c"])
def test_random_stable_chains_bit_for_bit(lib, seed, dither):
    loop = _random_chain(seed)
    x = _tone(0.55, f=2311.0)
    a = R.run(x, loop, dither)
    b = lib.mod_chain(x, loop, dither)
    _same(a, b)
    assert sum(b.clips) > 0, "the clippers must act, or their counting is not tested"


def test_random_chain_undithered_bit_for_bit(lib):
    loop = _random_chain(7)
    x = _tone(0.5, f=5003.0)
    _same(R.run(x, loop), lib.mod_chain(x, loop))


@pytest.mark.parametrize("seed", [4, 5])
def test_resonator_on_the_first_pair_bit_for_bit(lib, seed):
    # g[0] feeds state 1 back into state 0 (the input's integrator), a separate line of the loop from g[1..]
    loop = _random_chain(seed, first_pair=True)
    assert loop.g[0] != 0.0
    x = _tone(0.55, f=2311.0)
    d = Dither(pp=0.3, seed=seed)
    a = R.run(x, loop, d)
    _same(a, lib.mod_chain(x, loop, d))
    # the term really acts: without it the reference gives other bits, so a wrong sign or index would be seen
    without = ChainLoop(c=loop.c, g=(0.0,) + loop.g[1:], clip=loop.clip, b0=loop.b0, step=loop.step)
    assert not np.array_equal(a.bits, R.run(x, without, d).bits)
    assert sum(a.clips) > 0


@pytest.mark.parametrize("step", [1.0, 4.0])
def test_chain_at_another_step_bit_for_bit(lib, step):
    # every other chain here has step 2, so a half-step, dither amount or overload level fixed in the C would pass
    # them; at step 1 and 4 each of those changes the outcome
    loop = _random_chain(8, step=step, clip_scale=8.0)
    x = _tone(0.9 * step / 2.0, f=2311.0)
    d = Dither(pp=0.3, seed=21)
    a = R.run(x, loop, d, keep_q=True)
    _same(a, lib.mod_chain(x, loop, d))
    assert a.overloads == _overloads_over(a.q, step) > 0
    assert a.overloads != _overloads_over(a.q, 2.0)         # an overload level of 2 would count differently


@pytest.mark.parametrize("step", [0.25, 3.0])
def test_error_feedback_not_the_referee_bit_for_bit(lib, step):
    # the seventh-order referee has step 1 and gain 0.67: here both differ (gain about 0.03), dithered and overloading
    loop = _random_error_feedback(25, step, 0.8)
    assert abs(loop.gain - SEVENTH_ORDER.gain) > 0.5
    n = 20000
    x = step * (0.8 * np.sin(np.arange(n) * 0.01) + 0.3)
    x[:100] = 0.0
    d = Dither(pp=0.4, seed=77)
    a = R.run(x, loop, d, keep_q=True)
    _same(a, lib.mod_error_feedback(x, loop, d))
    assert a.overloads == _overloads_over(a.q, step) > 0
    assert a.overloads != _overloads_over(a.q, 1.0)         # an overload level of 1 would count differently
    assert np.all(np.isfinite(a.q)) and a.max_state < 1e3


def test_a_planted_change_in_the_order_is_seen(lib):
    # the comparison can fail: one coefficient moved by a part in 10^12 changes the bits within 50,000 samples
    x = _tone(SEVENTH_ORDER_0DB_SACD_AMP * 0.5)
    moved = ErrorFeedbackLoop(sos=SEVENTH_ORDER.sos, gain=SEVENTH_ORDER.gain * (1 + 1e-12), step=SEVENTH_ORDER.step)
    a = R.run(x, SEVENTH_ORDER, Dither(pp=0.3, seed=5))
    b = lib.mod_error_feedback(x, moved, Dither(pp=0.3, seed=5))
    assert not np.array_equal(a.bits, b.bits) or a.q_max != b.q_max


def test_empty_and_short_inputs(lib):
    for n in (0, 1, R.TRACE_BLOCK, R.TRACE_BLOCK + 1):
        x = _tone(0.1, n=n, quiet=0)
        _same(R.run(x, SEVENTH_ORDER), lib.mod_error_feedback(x, SEVENTH_ORDER))
        _same(R.run(x, FIFTH_ORDER_FF), lib.mod_chain(x, FIFTH_ORDER_FF))


def test_bindings_refuse_bad_input(lib):
    with pytest.raises(ValueError):
        lib.mod_error_feedback(np.zeros((10, 2)), SEVENTH_ORDER)
    with pytest.raises(ValueError):
        lib.mod_chain(np.array([0.0, np.nan]), FIFTH_ORDER_FF)
    with pytest.raises(ValueError):
        lib.mod_chain(np.zeros(10), SEVENTH_ORDER)
    with pytest.raises(ValueError):
        lib.mod_error_feedback(np.zeros(10), SEVENTH_ORDER, dither=0.1)


def test_modulate_uses_the_compiled_loop_and_matches(lib):
    x = _tone(0.2)
    with warnings.catch_warnings():
        warnings.simplefilter("error", N.SlowFallback)
        got = modulate(x, FIFTH_ORDER_FF, Dither(pp=0.2, seed=9))
    assert got.q is None                                  # the compiled loop ran (the reference fills no q either,
    _same(R.run(x, FIFTH_ORDER_FF, Dither(pp=0.2, seed=9)), got)  # but it ran without any notice)
    _same(modulate(x, SEVENTH_ORDER, native=True), R.run(x, SEVENTH_ORDER))


SPEED_UP_LEAST = 10.0             # [design 5.5 "Speed", Decision 10]: the loop needs compiled code; it runs about 65
                                 # times faster than the reference here; held at 10 (this test's judgement), so a
                                 # loaded machine slowing both alike cannot fail it


def _per_sample_speed_up(fast, slow, n_fast, n_slow, repeats=3):
    """How many times faster per sample `fast` runs the seventh-order loop than `slow`, the two timed in turn (each
    pair together, the best of `repeats`), so the machine's own speed and load cancel out."""
    x = SEVENTH_ORDER_0DB_SACD_AMP * 0.5 * np.sin(2 * np.pi * 997.0 / DSD64 * np.arange(max(n_fast, n_slow)))
    best = 0.0
    for _ in range(repeats):
        t0 = time.perf_counter()
        a = fast(x[:n_fast], SEVENTH_ORDER, Dither(pp=0.1, seed=3))
        t1 = time.perf_counter()
        b = slow(x[:n_slow], SEVENTH_ORDER, Dither(pp=0.1, seed=3))
        t2 = time.perf_counter()
        assert a.bits.size == n_fast and b.bits.size == n_slow
        best = max(best, ((t2 - t1) / n_slow) / max((t1 - t0) / n_fast, 1e-12))
    return best


def test_speed_one_second_of_dsd64_through_the_seventh_order(lib):
    """One second of DSD64 through the compiled seventh-order loop against a hundredth of it through the reference:
    a ratio of two timings taken together, not a wall-clock limit (which a loaded machine could fail)."""
    up = _per_sample_speed_up(lib.mod_error_feedback, R.run, DSD64, DSD64 // 100)
    assert up >= SPEED_UP_LEAST, f"the compiled loop is only {up:.1f} times the reference's speed"


def test_the_speed_ratio_catches_a_loop_that_is_not_compiled():
    # planted: the reference standing in for the compiled loop runs at its own speed, about 1 times
    up = _per_sample_speed_up(R.run, R.run, DSD64 // 200, DSD64 // 200)
    assert up < SPEED_UP_LEAST


# --- the resampler's row kernel [design 8.2 "Speed"] ------------------------------------------------------------------

def _kernel_table(n_frac, reach, beta=14.0):
    """A Kaiser-windowed sinc laid out as dac.clock.resample's KernelTable and the compiled loop have it: row r at
    fraction (r - 1) / n_frac. The windowed sinc is a textbook technique; the layout is the program's own."""
    r = np.arange(n_frac + 4)
    u = (r - 1) / n_frac
    j = np.arange(2 * reach)
    d = (j[None, :] - reach + 1) - u[:, None]            # tap j sits at input i - R + 1 + j, i.e. d frames from p
    w = np.i0(beta * np.sqrt(np.clip(1.0 - (d / (reach + 1)) ** 2, 0.0, None))) / np.i0(beta)
    return np.sinc(d * 0.9) * 0.9 * w


def _rows_numpy(x, pos, table, n_frac, reach, order):
    """A direct NumPy evaluation of the row kernel's definition (rows interpolated by Lagrange of the order asked for,
    [design 8.2 "Speed"]); also the scale of each sum, sum |x K|."""
    out = np.zeros(pos.size)
    scale = np.zeros(pos.size)
    taps = 2 * reach
    for o, p in enumerate(pos):
        i = math.floor(p)
        u = p - i
        s = u * n_frac
        r = math.floor(s)
        t = s - r
        r0 = r + 1
        if order == 1:
            k = (1 - t) * table[r0] + t * table[r0 + 1]
        else:
            w = (-t * (t - 1) * (t - 2) / 6, (t + 1) * (t - 1) * (t - 2) / 2, -(t + 1) * t * (t - 2) / 2,
                 (t + 1) * t * (t - 1) / 6)
            k = sum(w[m] * table[r0 - 1 + m] for m in range(4))
        idx = i - reach + 1 + np.arange(taps)
        ok = (idx >= 0) & (idx < x.size)
        out[o] = np.sum(x[idx[ok]] * k[ok])
        scale[o] = np.sum(np.abs(x[idx[ok]] * k[ok]))
    return out, scale


@pytest.mark.parametrize("order", [1, 3])
def test_resample_rows_against_the_definition(lib, order):
    n_frac, reach = 64, 16
    table = _kernel_table(n_frac, reach)
    rng = np.random.default_rng(order)
    x = rng.standard_normal(3000)
    nx = x.size
    pos = np.concatenate([
        rng.uniform(-reach - 3, reach + 3, 60),                 # near the start, partly and wholly before it
        rng.uniform(nx - reach - 3, nx + reach + 3, 60),        # near the end, partly and wholly after it
        rng.uniform(0, nx, 200),
        [0.0, 1.0 - 2 ** -52, 5.0, nx - 1.0, nx - 1e-9, -0.5, 17.999999999999996, 100 + (n_frac - 1e-13) / n_frac],
    ])
    got = lib.resample_rows(x, pos, table, n_frac, reach, order)
    want, scale = _rows_numpy(x, pos, table, n_frac, reach, order)
    # 1e-12 relative to the size of the sum's terms (a sum that cancels to near zero has no relative error of its own)
    err = np.abs(got - want)
    assert np.all(err <= 1e-12 * np.maximum(scale, 1e-300)), float(np.max(err / np.maximum(scale, 1e-300)))
    # wholly outside the input: exactly zero
    far = (pos <= -reach) | (pos >= nx + reach)
    assert far.any() and np.all(got[far] == 0.0)
    # inside, the sum is not trivially small, so the comparison means something
    assert np.median(np.abs(got[(pos > reach) & (pos < nx - reach)])) > 0.1


def test_resample_rows_orders_differ_and_reconstruct_a_tone(lib):
    # with a real kernel the row kernel puts a band-limited tone back at fractional positions; linear rows on a
    # coarse table do measurably worse than Lagrange, so the order asked for is the order used
    n_frac, reach = 32, 24
    table = _kernel_table(n_frac, reach)
    f = 0.05
    x = np.cos(2 * np.pi * f * np.arange(4000))
    pos = np.linspace(500.0, 3500.0, 2001) + 0.123
    truth = np.cos(2 * np.pi * f * pos)
    e1 = np.max(np.abs(lib.resample_rows(x, pos, table, n_frac, reach, 1) - truth))
    e3 = np.max(np.abs(lib.resample_rows(x, pos, table, n_frac, reach, 3) - truth))
    assert e3 < 1e-3
    assert e1 > 3 * e3


def test_resample_rows_refuses_bad_arguments(lib):
    t = _kernel_table(8, 4)
    x = np.zeros(100)
    with pytest.raises(ValueError):
        lib.resample_rows(x, np.array([1.0]), t, 8, 4, 2)
    with pytest.raises(ValueError):
        lib.resample_rows(x, np.array([1.0]), t[:-1], 8, 4, 3)
    with pytest.raises(ValueError):
        lib.resample_rows(x, np.array([np.inf]), t, 8, 4, 3)
    with pytest.raises(ValueError):
        lib.resample_rows(np.zeros((10, 2)), np.array([1.0]), t, 8, 4, 3)


# --- the cache, the build and the fallbacks ------------------------------------------------------------------------

def test_cache_file_is_named_by_the_source_hash_and_reused(fresh, monkeypatch):
    _need_compiler()
    assert N.available(), N.unavailable_reason()
    h = hashlib.sha256(N.SOURCE.read_bytes()).hexdigest()[:12]
    path = N.library_path()
    assert path == fresh / f"libdacnative-{h}-{N.machine()}{N.EXT}"
    assert sorted(p.name for p in fresh.iterdir()) == sorted([path.name, N.DIGESTS_NAME])   # no temporary file left
    st = path.stat()

    # a second look (as a new process would make) finds the file and builds nothing
    N.reset()

    def no_build(*a, **k):
        raise AssertionError("built again although the cached library was there")
    monkeypatch.setattr(N, "build", no_build)
    assert N.available()
    assert N.library_path() == path
    st2 = path.stat()
    assert (st2.st_ino, st2.st_mtime_ns) == (st.st_ino, st.st_mtime_ns)


def test_each_processor_has_its_own_cached_file(fresh, monkeypatch):
    # an Apple silicon Python and an Intel one (Rosetta) may share the cache: with one name for both, each would find
    # the other's file, fail to load it and build over it, every time
    names = {}
    for m in ("arm64", "x86_64", "", "AMD64 (x)"):
        monkeypatch.setattr(N.platform, "machine", lambda m=m: m)
        names[m] = N.library_name()
    assert names["arm64"].endswith(f"-arm64{N.EXT}") and names["x86_64"].endswith(f"-x86_64{N.EXT}")
    assert names[""].endswith(f"-unknown{N.EXT}") and names["AMD64 (x)"].endswith(f"-amd64_x{N.EXT}")
    assert len(set(names.values())) == len(names)
    assert all(re.fullmatch(r"libdacnative-[0-9a-f]{12}-[a-z0-9_]+" + re.escape(N.EXT), v) for v in names.values())


def test_a_damaged_cached_file_is_built_again(fresh):
    _need_compiler()
    bad = fresh / N.library_name()
    bad.write_bytes(b"not a library")
    assert N.available(), N.unavailable_reason()
    assert bad.stat().st_size > 1000


def test_builds_at_once_never_leave_a_half_written_file(fresh):
    _need_compiler()
    errors = []

    def one():
        try:
            N.build(fresh)
        except Exception as e:          # noqa: BLE001 (reported below)
            errors.append(e)
    threads = [threading.Thread(target=one) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert sorted(p.name for p in fresh.iterdir()) == sorted([N.library_name(), N.DIGESTS_NAME])
    assert N.available()


_CHILD = """
import sys
import numpy as np
from dac import native as N
from dac.dsd import reference as R
from dac.dsd.referees import FIFTH_ORDER_FF
failed_loads = []
real_load = N._load
def counted_load(path):
    try:
        return real_load(path)
    except OSError as e:
        failed_loads.append(str(e))
        raise
N._load = counted_load
if not N.available():
    print("unavailable:", N.unavailable_reason())
    sys.exit(1)
if failed_loads:
    print("loaded a damaged or half-written file:", failed_loads)
    sys.exit(3)
x = 0.4 * np.sin(np.arange(3000) * 0.01)
same = np.array_equal(N.mod_chain(x, FIFTH_ORDER_FF).bits, R.run(x, FIFTH_ORDER_FF).bits)
print("ok" if same else "different bits")
sys.exit(0 if same else 2)
"""

# A stand-in compiler: runs the real one, then writes its output in two halves. The first build to get here stops
# after the first half (saying so with a "half" file) until the test lets it finish, so a library is certainly being
# written while the other processes look for one.
_SLOW_CC = """#!{python}
import os, subprocess, sys, time
sync = os.environ["SLOW_CC_SYNC"]
args = sys.argv[1:]
i = args.index("-o")
out = args[i + 1]
args[i + 1] = out + ".whole"
r = subprocess.run([os.environ["SLOW_CC_REAL"], *args])
if r.returncode:
    sys.exit(r.returncode)
with open(out + ".whole", "rb") as f:
    data = f.read()
os.unlink(out + ".whole")
try:
    os.close(os.open(os.path.join(sync, "first"), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    first = True
except FileExistsError:
    first = False
with open(out, "wb") as f:
    f.write(data[: len(data) // 2])
    f.flush()
    if first:
        open(os.path.join(sync, "half"), "w").close()
        give_up = time.monotonic() + 60
        while not os.path.exists(os.path.join(sync, "release")) and time.monotonic() < give_up:
            time.sleep(0.01)
    f.write(data[len(data) // 2:])
"""


def _wait_for(path, proc, what):
    give_up = time.monotonic() + 60         # a guard against hanging only; nothing is measured by it
    while not path.exists():
        if proc.poll() is not None:
            pytest.fail(f"{what} ended before it got there: {proc.communicate()[0]}")
        assert time.monotonic() < give_up, f"{what} never got there"
        time.sleep(0.01)


def test_processes_never_load_a_library_another_is_still_writing(fresh, tmp_path_factory):
    # separate processes on one empty cache: the first stops halfway through writing its library while three more
    # start, find or build the library and load it. Builds go to a temporary name and are renamed into place, so none
    # of them may ever try to load a half-written file, and one library is left at the end
    real_cc = _need_compiler()
    sync = tmp_path_factory.mktemp("slowcc")
    cc = sync / "slow-cc"
    cc.write_text(_SLOW_CC.replace("{python}", sys.executable))
    cc.chmod(cc.stat().st_mode | stat.S_IXUSR)
    root = Path(__file__).resolve().parents[1]
    env = {k: v for k, v in os.environ.items() if k != N.ENV_SWITCH}
    env.update({N.ENV_DIR: str(fresh), N.ENV_CC: str(cc), "PYTHONPATH": str(root), "SLOW_CC_REAL": real_cc,
                "SLOW_CC_SYNC": str(sync)})

    def child():
        return subprocess.Popen([sys.executable, "-c", _CHILD], cwd=str(sync), env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
    first = child()
    try:
        _wait_for(sync / "half", first, "the first build")
        others = [child() for _ in range(3)]
        outs = [p.communicate(timeout=N.BUILD_TIMEOUT_S + 60)[0] for p in others]
    finally:
        (sync / "release").touch()
        out_first = first.communicate(timeout=N.BUILD_TIMEOUT_S + 60)[0]
    assert [p.returncode for p in others] == [0, 0, 0], outs
    assert first.returncode == 0, out_first
    assert sorted(p.name for p in fresh.iterdir()) == sorted([N.library_name(), N.DIGESTS_NAME])   # one library


def test_the_flags_are_written_in_the_source():
    # the library's name hashes the source, so the source must carry the flags that build it
    head = N.SOURCE.read_text().split("*/", 1)[0]
    line = re.search(r"Built with: (.*)", head).group(1)
    words = re.split(r"[\s,]+", line)
    for flag in N.CFLAGS:
        assert flag in words, flag
    assert "-ffp-contract=off" in N.CFLAGS and not any("fast-math" in f and "no" not in f for f in N.CFLAGS)


def test_the_source_is_plain_c99_shipped_as_package_data():
    src = N.SOURCE.read_text()
    includes = set(re.findall(r"#include\s*<([^>]+)>", src))
    # standard C headers only (the audio ring allocates its buffer and copies frames: stdlib.h, string.h); no
    # system framework's header: the device callback mirrors the one structure it reads
    assert includes <= {"math.h", "stddef.h", "stdint.h", "stdlib.h", "string.h"}
    assert "Python.h" not in src
    assert '"dac.native" = ["*.c"]' in (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
    here = N.SOURCE.parent
    assert not list(here.glob("*.dylib")) and not list(here.glob("*.so"))     # no binary beside the source


def test_switched_off_gives_the_reference_and_a_warning(fresh, monkeypatch):
    monkeypatch.setenv(N.ENV_SWITCH, "off")
    assert not N.available()
    assert N.library_path() is None
    assert "off" in N.unavailable_reason()
    x = _tone(0.2, n=3000)
    with pytest.warns(N.SlowFallback, match="slow"):
        got = modulate(x, SEVENTH_ORDER, Dither(pp=0.1, seed=4))
    _same(R.run(x, SEVENTH_ORDER, Dither(pp=0.1, seed=4)), got)
    with pytest.raises(N.NativeUnavailable):
        modulate(x, SEVENTH_ORDER, native=True)
    with pytest.raises(N.NativeUnavailable):
        N.resample_rows(np.zeros(10), np.array([1.0]), np.zeros((12, 8)), 8, 4, 3)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        modulate(x, FIFTH_ORDER_FF, native=False)            # asked for the reference: no notice
    assert list(fresh.iterdir()) == []                       # nothing built


def test_missing_compiler_leaves_it_unavailable_without_raising(fresh, monkeypatch):
    missing = fresh / "no-such-cc"
    monkeypatch.setenv(N.ENV_CC, str(missing))
    assert N.available() is False
    why = N.unavailable_reason()
    assert "compiler" in why and str(missing) in why
    with pytest.raises(N.BuildFailed):
        N.build(fresh, cc=str(missing))
    x = _tone(0.2, n=2000)
    with pytest.warns(N.SlowFallback):
        got = modulate(x, FIFTH_ORDER_FF)
    assert np.array_equal(got.bits, R.run(x, FIFTH_ORDER_FF).bits)
    assert list(fresh.iterdir()) == []


def test_failing_compiler_leaves_it_unavailable_with_its_words(fresh, monkeypatch):
    fake = fresh / "fake-cc"
    fake.write_text("#!/bin/sh\necho 'planted compiler failure' >&2\nexit 3\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv(N.ENV_CC, str(fake))
    assert not N.available()
    why = N.unavailable_reason()
    assert "planted compiler failure" in why and "exit 3" in why
    assert sorted(p.name for p in fresh.iterdir()) == ["fake-cc"]            # the temporary file was removed
