"""Stereo path checks judge every driven channel, and the level check holds like against like [design 6.2, 9.1].

A fault confined to the right channel (muted, shortened to 16 bits, de-emphasis applied) shows in that check's verdict
on a stereo part; a channel not seen at full scale is never left out of the level check. An earlier run's L2 (the RMS
output at L1, aes17.max_levels [AES17 6.2.6; design 9.1]) is held against this run's L2 on that same basis, never
against the output at full scale: identical ladders on a DAC whose L1 lies under full scale read no change.

Parts come from the simulated DAC (dac.sim.capture), built as in tests/test_dac_pathcheck.py; a right channel with a
fault is the right channel of the same signal played through it. The tolerances are this file's own judgement."""
from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest

from dac import filters as FL
from dac import native as N
from dac import pathcheck as PC
from dac import signals
from dac.clock import coherent as C
from dac.clock import fit as CF
from dac.clock import resample as R
from dac.errors import Refused
from dac.meas import aes17 as A17
from dac.meas import run as meas_run
from dac.model import Capture, MeasInput, Part, spec
from dac.sim.dac import SimulatedDac, capture, lines_of
from dac.sim.faults import FaultyFeed, fault
from conftest import run_native_dir  # noqa: E402

RATE = 48000
FS = 48000
FULL_V = 2.0
T0 = 0.5
TONE = 1000.0


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def _make(kind, rate=RATE, **kw):
    return signals.make(spec(kind, rate, **kw))


def _part(name, sig, *, faults=(), dac_kw=None, seconds=0.9, fit="auto", stream_bits=24):
    rate = sig.spec.rate
    shift = stream_bits - sig.spec.bits
    feed = FaultyFeed(lambda s, n: sig.frames(s, n).astype(np.int64) << shift, list(faults), bits=stream_bits,
                      rate=rate)
    d = SimulatedDac(full_scale_v=FULL_V, **(dac_kw or {}))
    d.play(rate=feed.rate, bits=stream_bits, frames=feed.frames, lines=feed.lines(lines_of(sig)), start_s=0.0)
    left, right = capture(d, FS, T0, int(seconds * FS), analyzer_noise_dbv=-116.0)
    cap = Capture(FS, left, right, 0, False, sig.spec, sig.digest)
    cf = CF.unity(FS, rate)
    if fit == "auto":
        try:
            cf = CF.fit(left, right, FS, rate, sig.lines)
        except Refused:
            pass
    try:
        grid = R.to_grid(cap, cf, sig.period, rate, kind="pcm")
    except ValueError:
        grid = R.to_grid(cap, cf, 0, rate, kind="pcm")
    try:
        sp = C.split(grid, sig)
    except ValueError:
        sp = None
    return Part(name, sig.spec, sig, cap, grid, sp)


def _right_from(clean: Part, faulty: Part) -> Part:
    """clean's left channel beside faulty's right: a fault on the right channel alone."""
    cap = dataclasses.replace(clean.capture, right=faulty.capture.right)
    grid = dataclasses.replace(clean.grid, right=faulty.grid.right) if clean.grid is not None else None
    return Part(clean.name, clean.spec, clean.sent, cap, grid, None)


def _both(name, sig, right_faults, **kw):
    return _right_from(_part(name, sig, **kw), _part(name, sig, faults=right_faults, **kw))


def test_a_muted_right_channel_fails_the_level_check():
    sig = _make("sine", freq=TONE, level=0.0)
    p = _both("ladder:0", sig, [fault("balance", left_db=0.0, right_db=-200.0)], seconds=0.5)
    res = meas_run("path.level", MeasInput(parts={"ladder:0": p}, settings={"dac": {"fullScaleV": FULL_V}}, record={}))
    pc = res.checks[0]
    assert pc.word == "failed", pc.detail
    assert pc.figures["channels"]["R"]["gone"] and "R not seen" in pc.detail
    assert {r.channel for r in res.readings} == {"L", "R"} and res.reading("fullScaleV", "R").is_dash


def test_a_right_channel_kept_to_16_bits_fails_the_sub_lsb_tone():
    sig = _make("sublsb", freq=TONE)
    p = _both("sublsb", sig, [fault("keep-bits", keep=16, rule="floor")], fit="unity")
    clean = PC.sublsb(_part("sublsb", sig, fit="unity"), FULL_V)
    assert clean.word == "cannot tell" and clean.figures["way"] == "clean", clean.detail
    pc = PC.sublsb(p, FULL_V)
    assert pc.word == "failed", pc.detail
    assert pc.figures["channels"]["L"]["word"] == "cannot tell" and pc.figures["channels"]["R"]["word"] == "failed"


def test_a_right_channel_rounded_to_16_bits_fails_the_dither_check():
    n = 16
    sigs = {
        "n1": _make("lowlevel-dithered", bits=n + 1, freq=TONE, params={"n_bits": n}),
        "n": _make("lowlevel-dithered", bits=n, freq=TONE),
        "lowbits:offset": _make("lowbits", bits=n + 4, freq=TONE, params={"offset": True}),
        "lowbits:plain": _make("lowbits", bits=n + 4, freq=TONE, params={"offset": False}),
        "sublsb": _make("sublsb", freq=TONE),
    }
    flt = [fault("keep-bits", keep=n, rule="floor")]
    parts = {nm: _both(nm, s, flt, fit="unity") for nm, s in sigs.items()}
    pc = PC.dither_way(parts["n1"], parts["n"], parts["lowbits:offset"], parts["lowbits:plain"], parts["sublsb"])
    assert pc.word == "failed" and pc.figures["rule"] == "floor", pc.detail
    assert pc.figures["channels"]["L"]["word"] == "confirmed", pc.detail


def test_de_emphasis_on_the_right_channel_alone_fails():
    freqs = (250.0, 1000.0, 5000.0, 10000.0, 20000.0)
    parts = {}
    for f in freqs:
        sig = _make("sine", freq=f, level=-20.0)
        nm = f"f:{f:g}:-20"
        parts[nm] = _both(nm, sig, [fault("volume", db=float(FL.deemphasis_db(f)))], seconds=0.5, fit="unity")
    res = meas_run("path.deemphasis", MeasInput(parts=parts, settings={}, record={}))
    pc = res.checks[0]
    assert pc.word == "failed", pc.detail
    assert pc.figures["channels"]["L"]["word"] == "confirmed" and pc.figures["channels"]["R"]["word"] == "failed"


def test_identical_ladders_with_l1_under_full_scale_read_no_change_against_the_earlier_run():
    # a DAC that compresses towards full scale (0.6 dB short at 0 dBFS): L1 lies under full scale, so its L2 (the
    # output at L1) is lower than its output at 0 dBFS. The same ladder read twice is the same DAC.
    def squash(dbfs):
        return -0.6 * min(max((dbfs + 3.0) / 3.0, 0.0), 1.0)

    levels = (-12.0, -6.0, -3.0, -2.0, -1.0, -0.5, 0.0)
    parts = {f"ladder:{lv:g}": _part(f"ladder:{lv:g}", _make("sine", freq=997.0, level=lv), seconds=0.5,
                                     dac_kw={"gain_error_db": squash})
             for lv in levels}
    parts["t20"] = _part("t20", _make("sine", freq=997.0, level=-20.0), seconds=0.5, dac_kw={"gain_error_db": squash})
    earlier = A17.max_levels(MeasInput(parts=parts, settings={"dac": {}}, record={}))
    assert earlier.record["l1Dbfs"] < -0.1, earlier.record       # L1 under full scale
    l2 = earlier.record["l2VByChannel"]
    full = PC.full_scale_per_channel(parts["ladder:0"])
    assert all(abs(20 * math.log10(full[c] / l2[c])) > 0.2 for c in "LR")   # the two outputs do differ
    res = meas_run("path.level", MeasInput(parts=parts, settings={"dac": {}}, record={
        "earlierL2V": dict(l2), "dacLevels": {"l2BasisRange": earlier.record["l2BasisRange"]}}))
    pc = res.checks[0]
    assert pc.word == "confirmed", pc.detail
    for c in "LR":
        assert abs(pc.figures["channels"][c]["earlierDb"]) < 1e-9, pc.figures


def _third_way(left_only=()):
    """The five signals of the third way through a clean path, those named in left_only played on the left alone."""
    n = 16
    kinds = {
        "n1": ("lowlevel-dithered", dict(bits=n + 1, params={"n_bits": n})),
        "n": ("lowlevel-dithered", dict(bits=n)),
        "lowbits:offset": ("lowbits", dict(bits=n + 4, params={"offset": True})),
        "lowbits:plain": ("lowbits", dict(bits=n + 4, params={"offset": False})),
        "sublsb": ("sublsb", {}),
    }
    out = {}
    for nm, (kind, kw) in kinds.items():
        sig = _make(kind, freq=TONE, channels="L" if nm in left_only else "LR", **kw)
        out[nm] = _part(nm, sig, fit="unity")
    return out


@pytest.mark.parametrize("left_only", ("n1", "sublsb"))
def test_the_dither_check_never_credits_the_right_channel_with_the_lefts_evidence(left_only):
    # a signal played on the left alone says nothing of the right: whether it is the first signal given (the channels
    # were once taken from it alone) or a later one (whose left channel was once read for the right)
    parts = _third_way(left_only=(left_only,))
    both = _third_way()
    clean = PC.dither_way(both["n1"], both["n"], both["lowbits:offset"], both["lowbits:plain"], both["sublsb"])
    assert clean.word == "confirmed", clean.detail
    pc = PC.dither_way(parts["n1"], parts["n"], parts["lowbits:offset"], parts["lowbits:plain"], parts["sublsb"])
    assert pc.word != "confirmed", (left_only, pc.detail)
    chans = pc.figures.get("channels") or {}
    assert chans.get("L", {}).get("word") == "confirmed", (left_only, pc.figures)
    assert chans.get("R", {}).get("word") not in (None, "confirmed"), (left_only, pc.figures)


def test_the_level_check_does_not_confirm_a_channel_it_held_against_nothing():
    # both channels seen, an earlier run's L2 for the left alone, no maker's figure: the right was compared with
    # nothing, so the check can't confirm both outputs on the left's comparison
    pc = PC.level({"L": 2.0, "R": 2.0}, None, {"L": 2.0})
    assert pc.word != "confirmed", pc.detail
    assert pc.figures["channels"]["L"]["earlierOk"], pc.figures
