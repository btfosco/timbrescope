"""Long DSD runs made in pieces (dac.dsd.pieces, the chain loop's ChainRun in dac.dsd.reference and dac.native,
chainprobe.c) are the runs held whole, bit for bit: bits, counts, trace, decimated samples, figures and digests, for
awkward piece sizes, on both kinds of loop at every rate from DSD64 to DSD256."""
import importlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

from conftest import need_native, run_native_dir

from dac import model as M
from dac.dsd import figures as F
from dac.dsd import pieces as PC
from dac.dsd import profiles as P
from dac.dsd import reference as R
from dac.dsd import render as RD
from dac.dsd.modulate import modulate
from dac.dsd.reference import TRACE_BLOCK, ChainLoop, Dither

FOLDER = Path(__file__).resolve().parents[1] / "scripts" / "dac_profiles"
OLD_RATES = (2822400, 3072000, 5644800, 6144000, 11289600, 12288000)
KEYS = [(n, r) for r in OLD_RATES for n in P.NAMES]


@pytest.fixture(scope="module", autouse=True)
def native():
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(run_native_dir()))
        from dac import native as N
        N.reset()
        need_native("the compiled modulator loop")
        yield N
        N.reset()


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    prior = sys.modules.get("profile_probe")
    with pytest.MonkeyPatch.context() as mp:
        mp.syspath_prepend(str(FOLDER))
        pr = importlib.import_module("profile_probe")
        mp.setattr(pr, "_SCRATCH", tmp_path_factory.mktemp("probe"))
        mp.setattr(pr, "_LIB", None)
        yield pr
        if prior is None:
            sys.modules.pop("profile_probe", None)
        else:
            sys.modules["profile_probe"] = prior


def _same(a, b):
    assert np.array_equal(a.bits, b.bits)
    assert a.clips == b.clips and a.overloads == b.overloads
    assert a.max_state == b.max_state and a.q_max == b.q_max
    assert np.array_equal(a.state_trace_max, b.state_trace_max)


def _wild(n, seed=5):
    """An input that clips, overloads and recovers: a sine with a stretch far over full modulation."""
    x = 0.6 * np.sin(np.arange(n) * 0.002)
    x[n // 3:n // 3 + 400] = 1.4
    return x


@pytest.mark.parametrize("key", KEYS)
def test_a_run_in_pieces_is_the_run_held_whole(native, key):
    p = P.profile(*key)
    n = 40 * TRACE_BLOCK + 1234                                     # ends inside a block of the trace
    x = _wild(n)
    d = Dither(p.dither.pp, 77)
    whole = modulate(x, p.loop, d, native=True)
    assert whole.overloads > 0
    for piece in (TRACE_BLOCK, 3 * TRACE_BLOCK, 7 * TRACE_BLOCK, 64 * TRACE_BLOCK):
        _same(whole, PC.modulate(lambda a, b: x[a:b], n, p.loop, d, piece=piece))
    none = PC.modulate(lambda a, b: x[a:b], n, p.loop, d, piece=5 * TRACE_BLOCK, keep_bits=False)
    assert none.bits is None and none.clips == whole.clips and none.max_state == whole.max_state
    assert np.array_equal(none.state_trace_max, whole.state_trace_max)


@pytest.mark.parametrize("cuts", [(1, 4095, 4096, 4097, 9000), (0, 0, 13, 20000), (12288,), ()])
def test_the_loop_goes_on_from_any_cut_in_the_compiled_loop_and_in_its_definition(native, cuts):
    p = P.profile("quiet", 2822400)
    x = _wild(6 * TRACE_BLOCK)                                       # a whole number of blocks: no short one at the end
    d = Dither(p.dither.pp, 3)
    whole = R.run(x, p.loop, d)
    _same(whole, modulate(x, p.loop, d, native=True))
    edges = [0, *cuts, x.size]
    for run in (native.ChainRun(p.loop, d), R.ChainRun(p.loop, d)):
        bits = [run.piece(x[a:b], last=b == x.size and i == len(edges) - 2)
                for i, (a, b) in enumerate(zip(edges, edges[1:]))]
        _same(whole, run.result(np.concatenate(bits)))
        with pytest.raises(ValueError):
            run.piece(x[:1])
    started = native.ChainRun(p.loop, d)
    started.piece(x[:10])
    with pytest.raises(ValueError):
        started.result(None)


def test_a_state_that_is_not_a_number_reads_infinite_in_pieces_too(native):
    loop = ChainLoop(c=(1e200, 1e200, 1e200), g=(0.0, 0.0, 0.0), step=1e300)
    x = np.full(3 * TRACE_BLOCK + 5, 1e307)
    with np.errstate(all="ignore"):
        whole = R.run(x, loop)
        for nat in (True, False):
            got = PC.modulate(lambda a, b: x[a:b], x.size, loop, piece=TRACE_BLOCK, native=nat)
            _same(whole, got)
    assert whole.max_state == math.inf


def test_a_piece_that_is_not_whole_trace_blocks_is_refused():
    loop = P.profile("quiet", 2822400).loop
    for bad in (0, 1000, TRACE_BLOCK + 1):
        with pytest.raises(ValueError):
            PC.modulate(lambda a, b: np.zeros(b - a), 10000, loop, piece=bad)
    assert PC.PIECE_SAMPLES % TRACE_BLOCK == 0
    with pytest.raises(ValueError):
        PC.modulate(lambda a, b: np.zeros(b - a + 1), 10000, loop)


def test_without_the_compiled_loop_the_definition_runs_in_pieces_and_says_so(native, monkeypatch):
    p = P.profile("high-level", 2822400)
    x = _wild(2 * TRACE_BLOCK + 9)
    whole = R.run(x, p.loop, p.dither)
    monkeypatch.setattr(native, "available", lambda: False)
    with pytest.warns(native.SlowFallback):
        _same(whole, PC.modulate(lambda a, b: x[a:b], x.size, p.loop, p.dither, piece=TRACE_BLOCK))
    with pytest.raises(native.NativeUnavailable):
        PC.modulate(lambda a, b: x[a:b], x.size, p.loop, p.dither, native=True)


@pytest.mark.parametrize("rate", OLD_RATES + (22579200, 49152000))
def test_a_stream_decimated_in_pieces_gives_the_same_samples_and_readings(rate):
    rng = np.random.default_rng(rate)
    bits = (rng.random(rate // 8) < 0.5).astype(np.uint8)
    fam = 44100 if rate % 44100 == 0 else 48000
    whole = F.decimate(bits, rate, fam)
    for piece in (37, 1000, 4096):
        assert np.array_equal(PC.decimate(bits, rate, fam, piece=piece), whole), piece
    # an odd length, and a rate on the way with the last stages' pass band
    odd = bits[:rate // 16 + 77]
    p = F.PASS_SHARE * fam
    assert np.array_equal(PC.decimate(odd, rate, 4 * fam, pass_hz=p, piece=501), F.decimate(odd, rate, 4 * fam, pass_hz=p))
    period = rate // 100
    m = rate // fam
    reduced = []
    for top in (20000.0, 21609.0, 40000.0):
        for per in (period // m * m, 0):
            sp, how = F.in_band_spectrum(bits, rate, period=per, band=(20.0, top))
            y, r = PC.reduced(bits, rate, top, per)
            reduced.append(r)
            sq, how2 = F.in_band_spectrum(y, r, period=per // (rate // r), band=(20.0, top))
            assert how == how2 and sp.fs == sq.fs and np.array_equal(sp.pwr, sq.pwr) and np.array_equal(sp.f, sq.f)
    assert min(reduced) < rate                                    # and some reading did take the shorter way


def test_the_modulation_peak_in_stretches_is_the_whole_streams():
    rng = np.random.default_rng(1)
    bits = (rng.random(30000) < 0.5).astype(np.uint8)
    for at in (0, 4090, 4096 - 14, 8191, 30000 - 28):               # a run of ones across, on and beside a cut
        b = bits.copy()
        b[at:at + 28] = 1
        assert PC.modulation_peak(b, piece=4096) == F.modulation_peak(b) == 1.0
        b[at + 5] = 0
        assert PC.modulation_peak(b, piece=4096) == F.modulation_peak(b)
    for n in (5, 28, 4096 + 27, 4096 + 28, 4096 + 29):
        assert PC.modulation_peak(bits[:n], piece=4096) == F.modulation_peak(bits[:n])


def test_the_input_in_stretches_is_the_unit_period_times_the_level_and_the_fades():
    rng = np.random.default_rng(2)
    unit = rng.standard_normal(977)
    fade, n_sig, scale = 5000, 23456, 0.123456789
    up = 0.5 - 0.5 * np.cos(np.pi * (np.arange(fade) + 0.5) / fade)
    env = np.concatenate([up, np.ones(n_sig), up[::-1]])
    want = unit[np.arange(-fade, n_sig + fade) % unit.size] * (scale * env)
    x = RD._Input(unit, scale, fade, n_sig)
    assert x.n == want.size and np.array_equal(x(0, x.n), want)
    for piece in (1, 4096, 4999, 28456):
        if piece > 1:
            assert np.array_equal(np.concatenate([x(a, min(x.n, a + piece)) for a in range(0, x.n, piece)]), want)
    assert np.array_equal(x(fade - 1, fade + 1), want[fade - 1:fade + 1])


SPECS = [dict(kind="sine", level=0.0), dict(kind="sine", level=-60.0, seed=3), dict(kind="sine", level=-3.0, channels="L"),
         dict(kind="zero"), dict(kind="pair", params={"name": "hf"}, level=-6.0), dict(kind="multitone"), dict(kind="noise"),
         dict(kind="polarity-burst"), dict(kind="polarity-two-tone")]


@pytest.mark.parametrize("name, rate", KEYS)
def test_a_rendered_stream_is_the_same_whole_and_in_pieces(native, monkeypatch, name, rate):
    specs = SPECS if rate < 5e6 else SPECS[:1] + SPECS[2:4] + SPECS[6:7]
    for kw in specs:
        kw = dict(kw)
        sp = M.spec(kw.pop("kind"), rate, bits=1, fmt="dsd", profile=name, **kw)
        out = []
        for piece in (1 << 30, 5 * TRACE_BLOCK, 97 * TRACE_BLOCK):
            monkeypatch.setattr(PC, "PIECE_SAMPLES", piece)
            monkeypatch.setattr(PC.modulate, "__kwdefaults__", dict(PC.modulate.__kwdefaults__, piece=piece))
            monkeypatch.setattr(PC.modulation_peak, "__defaults__", (piece,))
            st = RD.render(sp, seconds=0.15)
            out.append((st.digest, json.dumps(st.to_json(), sort_keys=True)))
        assert out[0] == out[1] == out[2], (name, rate, sp.kind)


@pytest.mark.parametrize("key", [("quiet", 2822400), ("high-level", 6144000)])
def test_the_probe_in_pieces_is_the_probe_and_the_loop(native, probe, key):
    p = P.profile(*key)
    x = _wild(9 * TRACE_BLOCK + 321)
    whole = probe.run(x, p.loop, p.dither.pp, 9, 0)                  # no state counted early: it runs to the end
    loop = modulate(x, p.loop, Dither(p.dither.pp, 9), native=True)
    assert np.array_equal(whole["bits"], loop.bits) and whole["clips"] == loop.clips and sum(loop.clips) > 0
    for early in (0, p.early):
        a = probe.run(x, p.loop, p.dither.pp, 9, early, clip=[v * 0.2 for v in p.loop.clip])
        for piece in (1, 777, TRACE_BLOCK, 10 ** 6) if early else (777, TRACE_BLOCK):
            b = probe.run_source(lambda s, e: x[s:e], x.size, p.loop, p.dither.pp, 9, early,
                                 clip=[v * 0.2 for v in p.loop.clip], keep_bits=True, piece=piece)
            assert np.array_equal(a["bits"], b["bits"]) and np.array_equal(a["smax"], b["smax"])
            assert {k: a[k] for k in a if k not in ("bits", "smax")} == {k: b[k] for k in b if k not in ("bits", "smax")}
        assert (a["void_i"] >= 0) == bool(early)


def test_the_profile_runs_keep_no_bits(native, probe):
    ml_prior = sys.modules.get("measure_levels")
    try:
        ml = importlib.import_module("measure_levels")
        prof = P.profile("high-level", 2822400)
        (r,) = ml.runs(prof, 0.0, [1], 0.1)
        assert "bits" not in r and r["done"] > 0.1 * prof.rate
    finally:
        if ml_prior is None:
            sys.modules.pop("measure_levels", None)
