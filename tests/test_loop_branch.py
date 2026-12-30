"""Loop gain's margins on the right branch and at the worst crossover, against loops whose margins are worked out here
from their formula: whether the inversion is in the measurement is read from the phase the gain's own slope accounts
for, so a loop whose phase is far behind in the band is not taken for the other branch; each margin is the smallest over
every crossover in the sweep; and a margin that can't be known is a dash with its cause."""
import copy
import csv
import gzip
import json
import math
from pathlib import Path

import numpy as np
import pytest

import loop_truth as LT
from app import engine as E
from app import limits as LM
from app import present as PR
from app import settings as ST
from app import words as W
from app.readings import readings_rows, write_csv
from qa403 import QA403
from qa403.dut import FeedbackLoop
from qa403.fake import FakeAnalyzer


def pole(f, p):
    return 1 / (1 + 1j * f / p)


def lead(f, z):
    return 1 + 1j * f / z


def highpass(f, p):
    return (1j * f / p) * pole(f, p)


def resonance(f, f0, q, high=1.0):
    """A second-order low-pass resonance; with `high`, a peak that many times 1 on a flat response."""
    x = f / f0
    return (1 if high == 1.0 else 1 - x ** 2 + 1j * x * high / q) / (1 - x ** 2 + 1j * x / q)


# phase at 100 Hz: two poles under the band -157 degrees; conditionally stable -208 degrees
LOOPS = {
    "single pole": lambda f: 1000 * pole(f, 10),
    "integrator": lambda f: 10000 * pole(f, 1),
    "valve amplifier": lambda f: 10 * highpass(f, 40) * highpass(f, 100) * pole(f, 1000) * pole(f, 3000) * pole(f, 8000),
    "low-frequency lead": lambda f: 100 * highpass(f, 150) * highpass(f, 300) * pole(f, 2000) * pole(f, 40e3),
    "two poles under the band": lambda f: 3000 * pole(f, 5) * pole(f, 30) * lead(f, 1500) * pole(f, 60e3),
    "conditionally stable": lambda f: 60000 * pole(f, 20) ** 3 * lead(f, 400) ** 2 * pole(f, 15e3),
    "second pole at 100 Hz": lambda f: 3000 * pole(f, 5) * pole(f, 100),
    "second pole at 10 Hz": lambda f: 3000 * pole(f, 5) * pole(f, 10),
    "transport delay": lambda f: 1000 * pole(f, 10) * np.exp(-2j * np.pi * f * 20e-6),
    "resonance": lambda f: 30 * pole(f, 100) * pole(f, 12e3) * resonance(f, 9e3, 12, 5.0),
}


def margins(fn, sign=1, lo=10.0, hi=90000.0, n=2000):
    f = np.geomspace(lo, hi, n)
    t = sign * fn(f)
    return E.loop_margins(f, 20 * np.log10(np.abs(t)), np.degrees(np.angle(t)))


def truth(fn, lo=100.0, hi=90000.0):
    """[(Hz, phase margin)] at every 0 dB crossing from 100 Hz up, signed: 180 degrees less the phase's own size, followed
    from 1 mHz (where it is 0, or 90 degrees for each coupling capacitor); and the least |1 + T| from 10 Hz up with its
    frequency."""
    f = np.geomspace(1e-3, hi, 1000000)
    t = fn(f)
    a, ph = np.abs(t), np.degrees(np.unwrap(np.angle(t)))
    slope = round(float(np.log(a[1] / a[0]) / np.log(f[1] / f[0])))
    ph += 360 * round((90 * slope - ph[0]) / 360)
    at = np.flatnonzero(((a[:-1] >= 1) != (a[1:] >= 1)) & (f[1:] >= lo))
    near = np.where(f >= 10.0, np.abs(1 + t), np.inf)
    k = int(np.argmin(near))
    return [(float(f[i]), 180.0 - abs(float(ph[i]))) for i in at], (float(near[k]), float(f[k]))


@pytest.mark.parametrize("sign", [1, -1], ids=["broken loop, T", "injection, -T"])
@pytest.mark.parametrize("name", list(LOOPS))
def test_the_margins_are_the_loops_own_whichever_way_up_it_was_measured(name, sign):
    crossings, (dist, dist_hz) = truth(LOOPS[name])
    hz, pm = min(crossings, key=lambda x: x[1])
    lm = margins(LOOPS[name], sign)
    assert lm["hf"]["pm"] == pytest.approx(pm, abs=0.6), (lm["hf"], crossings)
    assert lm["hf"]["crossHz"] == pytest.approx(hz, rel=0.01)
    assert lm["closest"]["dist"] == pytest.approx(dist, rel=0.02) and lm["closest"]["hz"] == pytest.approx(dist_hz, rel=0.03)
    assert lm["inverted"] is (sign < 0) and not lm["inversionUnclear"]
    f0 = 1000.0
    assert lm["feedback1k"] == pytest.approx(20 * math.log10(abs(1 + LOOPS[name](f0))), abs=0.1)


@pytest.mark.parametrize("lo,hi,n", [(20.0, 20000.0, 31), (100.0, 20000.0, 200), (100.0, 5000.0, 40)])
@pytest.mark.parametrize("name", ["single pole", "two poles under the band", "conditionally stable", "low-frequency lead"])
def test_the_branch_holds_on_a_coarse_or_a_short_sweep(name, lo, hi, n):
    for sign in (1, -1):
        lm = margins(LOOPS[name], sign, lo, hi, n)
        assert lm["inverted"] is (sign < 0) and not lm["inversionUnclear"], (name, sign)


def test_a_loop_that_fits_neither_branch_gives_no_margins_and_says_why():
    # a pole at 10 Hz and an all-pass: up to half a turn of lag about 150 Hz that the gain does not show
    fn = lambda f: 1000 * pole(f, 10) * (1 - 1j * f / 150) / (1 + 1j * f / 150)      # noqa: E731
    lm = margins(fn)
    assert lm["inversionUnclear"] is True and lm["inverted"] is None
    assert lm["hf"]["pm"] is None and lm["hf"]["gm"] is None and lm["closest"]["dist"] is None and lm["feedback1k"] is None
    assert lm["loop1k"] == pytest.approx(20 * math.log10(abs(fn(1000.0))), abs=0.05)      # the gain needs no branch


# -- every crossover in the sweep -----------------------------------------------------------------------------------------
def test_the_phase_margin_is_the_smallest_of_every_crossover_and_names_where():
    lm = margins(LOOPS["resonance"], -1)
    assert lm["hf"]["pm"] == pytest.approx(22.9, abs=0.5) and lm["hf"]["crossHz"] == pytest.approx(9310, rel=0.005)
    assert lm["hf"]["crossings"] == 3
    one = margins(LOOPS["single pole"], -1)
    assert one["hf"]["crossings"] == 1


def test_a_resonance_past_minus_180_is_an_unstable_loop_and_the_gain_margin_is_the_worst():
    # three poles and a resonance: 450 degrees of lag in all, so -180 is the only odd half turn it passes, in the resonance
    # (whether it oscillates, and what stops it, from the roots of 1 + T at the gain as it is, just past the margin and short of it)
    fn = lambda f: 30 * pole(f, 100) * pole(f, 5e3) * pole(f, 8e3) * resonance(f, 20e3, 40)      # noqa: E731
    loop = LT.Loop(30.0, [100.0, 5e3, 8e3], pair=(20e3, 1 / 80))
    lm = margins(fn, n=4000)
    gm = lm["hf"]["gm"]
    assert loop.stable_by_roots() is (gm > 0)
    assert loop.stable_by_roots(10 ** ((gm - 0.1) / 20)) and not loop.stable_by_roots(10 ** ((gm + 0.1) / 20))
    # a resonance that takes the phase through -180 degrees over 0 dB: the first crossover alone reads 74 degrees
    loop = LT.Loop(30.0, [100.0, 12e3], pair=(9e3, 1 / 24))
    osc = margins(lambda f: 30 * pole(f, 100) * pole(f, 12e3) * resonance(f, 9e3, 12))
    gm = osc["hf"]["gm"]
    assert not loop.stable_by_roots() and osc["hf"]["crossings"] == 3 and osc["hf"]["pm"] < 0 and gm < 0
    assert loop.stable_by_roots(10 ** ((gm - 0.1) / 20)) and not loop.stable_by_roots(10 ** ((gm + 0.1) / 20))
    assert "conditional" not in osc["hf"]


def test_a_conditionally_stable_loop_is_not_read_as_an_unstable_one():
    # (the first round gave the fall as a negative gain margin: the two ways the gain may move are apart now)
    lm = margins(LOOPS["conditionally stable"], -1)
    assert lm["hf"]["pm"] == pytest.approx(64.6, abs=0.5)
    f = np.geomspace(100, 3000, 200000)
    t = LOOPS["conditionally stable"](f)
    k = int(np.argmax(np.degrees(np.unwrap(np.angle(t))) - 360 * (np.degrees(np.angle(t[0])) > 0) > -180))
    assert lm["hf"]["gmFall"] == pytest.approx(20 * math.log10(abs(t[k])), abs=0.2)
    assert lm["hf"]["gmFallHz"] == pytest.approx(f[k], rel=0.01)
    assert lm["hf"]["gm"] is None and lm["hf"]["gmHz"] is None and lm["hf"]["conditional"] is True
    # a loop that would oscillate is no conditional one: -180 degrees passed over 0 dB, and nothing brings it back
    bad = margins(lambda f: 100 * pole(f, 100) * pole(f, 300) * pole(f, 1000))
    assert bad["hf"]["pm"] < 0 and bad["hf"]["gm"] < 0 and not bad["hf"].get("conditional")


def test_a_sweep_that_ends_over_0_db_gives_no_phase_margin():
    # it ends on the resonance: the crossover after it was not swept
    f_end = 9000.0
    lm = margins(LOOPS["resonance"], -1, hi=f_end)
    s = lm["hf"]
    assert s["endDb"] > 0 and s["pm"] is None and s["crossHz"] is None
    assert s["pmAtMost"] == pytest.approx(85.1, abs=0.5)


# -- as it is shown --------------------------------------------------------------------------------------------------------
def _run(fn, **fr):
    """The loop measured by injection on the simulated analyzer, analysed: IN R x / (1 + T), IN L -T x / (1 + T)."""
    jig = FeedbackLoop()
    jig.t = lambda f: fn(np.asarray(f, dtype=float))
    qa = QA403(FakeAnalyzer(jig=jig), relock_s=0)
    qa.connect()
    qa.arm(0.0, output="unbalanced")
    s = ST.validate_patch(ST.defaults(), {"path": {"mode": "Unbalanced", "chan": "Left"},
                                          "fr": dict({"len": 131072, "level": -20.0, "range": 6, "loop": "On",
                                                      "ref": "Right input", "start": 10.0, "stop": 23000.0}, **fr)})
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    return json.loads(json.dumps(E.ANALYSE["fr"](raw, s))), s


def _figures(res, s):
    p = PR.present("fr", {"results": res, "verdict": None, "runId": "r0001", "created": "2026-12-29T12:00:00",
                          "settings": s}, "as measured", None)
    return {f["id"]: f for f in p["figures"]}


def _cell(figs, fid):
    return next(iter(figs[fid]["per"].values()))


@pytest.mark.parametrize("name,pm,hz,dist", [("two poles under the band", 27.3, 704.8, 0.472),
                                             ("conditionally stable", 64.6, 2994.0, 0.863),
                                             ("single pole", None, None, None), ("resonance", 22.9, 9310.0, None)])
def test_a_loop_measured_by_injection_reads_its_own_margins(name, pm, hz, dist):
    if pm is None:
        (hz, pm), = truth(LOOPS[name], hi=23000.0)[0]
    # (at the default 1/24 octave: the margins are read before the smoothing the graph is drawn with, which rounds the
    # resonance off to 27 degrees)
    res, s = _run(LOOPS[name])
    lp = res["loop"]["L"]
    assert lp["label"] == "L over R" and lp["inverted"] is True
    assert lp["hf"]["pm"] == pytest.approx(pm, abs=1.5) and lp["hf"]["crossHz"] == pytest.approx(hz, rel=0.02)
    if dist is not None:
        assert lp["closest"]["dist"] == pytest.approx(dist, abs=0.02)
    c = _cell(_figures(res, s), "pmHigh")
    assert float(c["value"]) == lp["hf"]["pm"]
    if name == "resonance":
        assert c["where"].endswith(" (smallest margin of 3 crossovers)"), c
        row = next(r for r in readings_rows("fr", res) if r[0] == "Loop crossover above the band")
        assert row[1].endswith(" (the smallest phase margin of 3 crossovers)"), row
    else:
        assert "crossovers" not in c["where"]


def test_what_is_shown_where_a_margin_is_not_known():
    res, s = _run(LOOPS["single pole"])
    lp = res["loop"]["L"]
    # over 0 dB again at the sweep's end
    lp["hf"] = margins(LOOPS["resonance"], -1, hi=9000.0)["hf"]
    lp["lf"] = {"endHz": 10.0, "endDb": -3.0}              # under 0 dB from the band down
    c = _cell(_figures(res, s), "pmHigh")
    assert c["value"] is None and c["why"] == "86° or less (sweep ends above 0 dB)"      # (85.1: a bound is rounded up)
    assert _cell(_figures(res, s), "pmLow")["why"] == "no crossover: loop gain stays under 0 dB"
    # neither branch
    fn = lambda f: 1000 * pole(f, 10) * (1 - 1j * f / 150) / (1 + 1j * f / 150)      # noqa: E731
    lm = margins(fn)
    lm.pop("_phase")
    res["loop"]["L"] = dict(lm, label="L over R")
    figs = _figures(res, s)
    for fid in ("pmHigh", "gmHigh", "pmLow", "gmLow", "closest", "peaking", "feedback1k"):
        c = _cell(figs, fid)
        assert c["value"] is None and c["why"] == "inversion unknown: set Loop inversion", (fid, c)
    assert _cell(figs, "loop1k")["value"] is not None
    # conditionally stable
    lm = margins(LOOPS["conditionally stable"], -1)
    lm.pop("_phase")
    res["loop"]["L"] = dict(lm, label="L over R")
    c = _cell(_figures(res, s), "gmHigh")
    assert c["value"] is None and c["why"] == "conditionally stable: oscillates if gain falls 26.2 dB"
    assert ["Maximum gain drop", "26.2 dB, at 343.5 Hz"] in _figures(res, s)["gmHigh"]["detail"]


def test_a_saved_loop_run_read_again_gives_the_simulated_loop_s_own_margins():
    """The loop run 0.14.0 saved, its L over R curve (-T) read again: the margins of the loop the simulated bench held
    then (qa403.dut.FeedbackLoop as it comes, LOOPS["valve amplifier"]), from its formula."""
    p = Path(__file__).resolve().parent / "fixtures" / "present" / "analog" / "fr_loop.json.gz"
    with gzip.open(p, "rt", encoding="utf-8") as fh:
        res = json.load(fh)["results"]
    f = np.geomspace(5, 20000, 50)
    fn = LOOPS["valve amplifier"]
    assert np.allclose(FeedbackLoop().t(f), fn(f))
    loop = LT.Loop(10.0 / 4000.0, [40.0, 100.0, 1000.0, 3000.0, 8000.0], dc=2)
    assert np.allclose(loop.db(f), 20 * np.log10(np.abs(fn(f)))) and loop.stable_by_roots()
    rel = res["graph"]["rel"]
    # (the graph's gain is against 1 kHz's: the loop gain there added back)
    lm = E.loop_margins(rel["f"], np.asarray(rel["gain"]) + 20 * math.log10(abs(fn(1000.0))), rel["phase"])
    tr = LT.truth(loop, np.asarray(rel["f"]))
    assert lm["inverted"] is True and lm["above"] is True and lm["inversionUnclear"] is False
    # (measured in bands with the graph's 1/24 octave smoothing: to a degree and 0.2 dB)
    for side in ("hf", "lf"):
        assert lm[side]["pm"] == pytest.approx(tr[side]["pm"], abs=1.0) and lm[side]["crossHz"] == pytest.approx(tr[side]["pmHz"], rel=0.01)
    assert lm["hf"]["gm"] == pytest.approx(tr["hf"]["gm"], abs=0.2) and lm["lf"]["gm"] is None
    _, (dist, hz) = truth(fn)
    assert lm["closest"]["dist"] == pytest.approx(dist, rel=0.03) and lm["closest"]["hz"] == pytest.approx(hz, rel=0.02)
    assert lm["feedback1k"] == pytest.approx(20 * math.log10(abs(1 + fn(1000.0))), abs=0.05)


# -- the readers' loops ----------------------------------------------------------------------------------------------------
def allpass(f, z):
    return (1 - 1j * f / z) / (1 + 1j * f / z)


def bandpass(f, f0, q=2.0):
    x = f / f0
    return (1j * x / q) / (1 - x ** 2 + 1j * x / q)


def delay(f, s):
    return np.exp(-2j * np.pi * f * s)


# (loop, sweep, the phase of T at 1 mHz: 0, or +90 degrees for a band-pass)
READERS = {
    "5 ms delay": (lambda f: 1.5 * pole(f, 100) * delay(f, 5e-3), (10, 2000), 0),
    "all-pass at 10 Hz": (lambda f: 1.5 * pole(f, 100) * allpass(f, 10), (10, 2000), 0),
    "zero in the right half plane": (lambda f: 100 * (1 - 1j * f / 30) * pole(f, 100) * pole(f, 5000), (10, 20000), 0),
    "the same swept from 100 Hz": (lambda f: 100 * (1 - 1j * f / 30) * pole(f, 100) * pole(f, 5000), (100, 20000), 0),
    "swept from a resonance's peak": (lambda f: 0.5 / (1 - (f / 1000) ** 2 + 1j * f / 1000 / 6), (1000, 16000), 0),
    "swept from a sharp peak at 100 Hz": (lambda f: 100 / (1 - (f / 100) ** 2 + 1j * f / 100 / 5), (100, 20000), 0),
    "band-pass and 150 us": (lambda f: 20 * bandpass(f, 1000) * delay(f, 150e-6), (20, 20000), 90),
    "band-pass and 500 us": (lambda f: 20 * bandpass(f, 1000) * delay(f, 500e-6), (20, 20000), 90),
    "band-pass at 5 kHz and 100 us": (lambda f: 20 * bandpass(f, 5000) * delay(f, 100e-6), (20, 40000), 90),
}


POSITIVE = ("zero in the right half plane", "the same swept from 100 Hz")


def test_the_readers_loops_with_a_right_half_plane_zero_do_oscillate():
    assert not LT.Loop(100.0, [100.0, 5000.0], rhp=30.0).stable_by_roots()


def signed(name):
    """The loop's own margin above the band from its formula: 180 degrees less its phase, followed from 1 mHz, where its
    gain falls through 0 dB in the sweep (Hz, degrees), or None where it doesn't; and the least |1 + T| in the sweep."""
    fn, (lo, hi), start = READERS[name]
    f = np.geomspace(1e-3, hi, 2000000)
    t = fn(f)
    ph = np.degrees(np.unwrap(np.angle(t)))
    ph -= 360 * round((ph[0] - start) / 360)
    down = np.flatnonzero((np.abs(t[:-1]) >= 1) & (np.abs(t[1:]) < 1) & (f[1:] >= lo))
    near = np.abs(1 + t[f >= lo])
    return (None if not len(down) else (float(f[down[-1]]), float(180 - abs(ph[down[-1]])))), float(near.min())


@pytest.mark.parametrize("sign", [1, -1], ids=["T", "-T"])
@pytest.mark.parametrize("name", list(READERS))
def test_automatic_reads_a_loop_rightly_or_not_at_all_and_the_setting_reads_it(name, sign):
    fn, (lo, hi), _ = READERS[name]
    f = np.geomspace(lo, hi, 1200)
    t = sign * fn(f)
    at, near = signed(name)

    def check(lm):
        assert lm["inverted"] is (sign < 0)
        if at is None:
            assert lm["hf"]["pm"] is None
        else:
            assert lm["hf"]["pm"] == pytest.approx(at[1], abs=0.7) and lm["hf"]["crossHz"] == pytest.approx(at[0], rel=0.01)
        if name in POSITIVE:
            # half a turn from its start at the largest gain, 50 dB over 0 dB: it oscillates, and nothing reads as distance
            assert lm["positiveFeedback"] is True and lm["closest"]["dist"] is None and lm["feedback1k"] is None
            return
        assert "positiveFeedback" not in lm and lm["closest"]["dist"] == pytest.approx(near, rel=0.02)
        assert lm["feedback1k"] == pytest.approx(20 * math.log10(abs(1 + fn(np.array([1000.0]))[0])), abs=0.1)
    lm = E.loop_margins(f, 20 * np.log10(np.abs(t)), np.degrees(np.angle(t)))
    assert lm["inversionFrom"] == "automatic"
    if lm["inverted"] is None:
        assert lm["inversionUnclear"] is True and lm["closest"]["dist"] is None and lm["feedback1k"] is None
        assert all(lm[k][x] is None for k in ("hf", "lf") for x in ("pm", "gm", "crossHz", "gmHz"))
    else:
        check(lm)
    lm = E.loop_margins(f, 20 * np.log10(np.abs(t)), np.degrees(np.angle(t)), "included" if sign < 0 else "excluded")
    assert lm["inversionFrom"] == "set" and lm["inversionUnclear"] is False
    check(lm)


def test_the_readers_two_worst_cases_in_figures():
    # 111 degrees and 142 before, on the wrong branch or not signed
    assert signed("5 ms delay")[0][1] == pytest.approx(-69.4, abs=0.2) and signed("all-pass at 10 Hz")[0][1] == pytest.approx(-38.0, abs=0.2)
    f = np.geomspace(10, 2000, 1200)
    t = READERS["5 ms delay"][0](f)
    assert E.loop_margins(f, 20 * np.log10(np.abs(t)), np.degrees(np.angle(t)))["hf"]["pm"] == pytest.approx(-69.4, abs=0.5)


def test_an_injection_s_inversion_is_known_from_the_hookup_unless_the_response_contradicts_it():
    fn = READERS["all-pass at 10 Hz"][0]                  # one Automatic can't tell from the response
    f = np.geomspace(10, 2000, 1200)
    t = -fn(f)
    lm = E.loop_margins(f, 20 * np.log10(np.abs(t)), np.degrees(np.angle(t)), injection=True)
    assert lm["inverted"] is True and lm["inversionFrom"] == "hookup" and lm["hf"]["pm"] == pytest.approx(-38.0, abs=0.5)
    # a curve that plainly reads T there: nothing is given on the wrong branch
    f = np.geomspace(10, 90000, 1200)
    t = LOOPS["single pole"](f)
    lm = E.loop_margins(f, 20 * np.log10(np.abs(t)), np.degrees(np.angle(t)), injection=True)
    assert lm["inverted"] is None and lm["inversionUnclear"] is True and lm["hf"]["pm"] is None
    lm = E.loop_margins(f, 20 * np.log10(np.abs(t)), np.degrees(np.angle(t)), "excluded", injection=True)
    assert lm["inverted"] is False and lm["inversionFrom"] == "set" and lm["hf"]["pm"] == pytest.approx(90.1, abs=0.5)


def test_the_probes_of_an_injection_swapped_read_one_over_the_loop():
    """IN R on the return and IN L where the signal goes in: L over R is then x / (-T x), -1/T, not T. With the inversion
    taken out that is 1/T, which a response can't tell from a loop's. What is read: the loop gain upside down, the crossover
    above the band and its phase margin, sign included, as the loop's own but under "below the band", and what the gain may
    rise as what it may fall."""
    f = np.geomspace(10, 90000, 1200)
    for loop in (LT.Loop(1000.0, [10.0]), LT.Loop(5.0, [100.0, 300.0, 1000.0]), LT.Loop(100.0, [100.0, 300.0, 1000.0])):
        own = LT.truth(loop, f)["hf"]                      # (from the loop's poles)
        assert (own["pm"] > 0) is loop.stable_by_roots()
        lm = E.loop_margins(f, -loop.db(f), (180.0 - loop.phase(f) + 180.0) % 360.0 - 180.0, injection=True)
        assert lm["inverted"] is True and lm["inversionFrom"] == "hookup"
        assert lm["loop1k"] == pytest.approx(-float(loop.db(np.array([1000.0]))[0]), abs=0.01)
        assert lm["lf"]["pm"] == pytest.approx(own["pm"], abs=0.5) and lm["lf"]["crossHz"] == pytest.approx(own["pmHz"], rel=0.01)
        assert lm["hf"]["pm"] is None and lm["hf"]["endDb"] > 0
        if loop.gain == 5.0:
            assert own["gm"] == pytest.approx(11.63, abs=0.05) and lm["lf"]["gm"] is None
            assert lm["lf"]["gmFall"] == pytest.approx(own["gm"], abs=0.05)


# -- one rule for signs, conditional and both ways the gain may move -------------------------------------------------------
def pts(*p, **kw):
    f = 100.0 * 1.3 ** np.arange(len(p))
    return E.loop_margins(f, [a for a, _ in p], [b for _, b in p], "excluded", **kw)


def test_every_pass_of_180_degrees_in_the_sweep_counts():
    # three poles at 15 Hz: -180 degrees is passed at 26 Hz with 62 dB in hand, below the band
    lm = margins(lambda f: 10000 * pole(f, 15) ** 3)
    assert lm["hf"]["pm"] == pytest.approx(-82.0, abs=0.3) and lm["hf"]["gm"] == pytest.approx(-61.9, abs=0.2)
    assert lm["hf"]["gmHz"] == pytest.approx(15 * math.sqrt(3), rel=0.01) and not lm["hf"].get("conditional")


def test_the_signs_and_conditional_come_from_one_count_over_the_whole_sweep():
    # -180 passed over 0 dB, 0 dB crossed, back over it, -180 passed back over 0 dB, then the last crossover at -157
    s = pts((10, -140), (6, -190), (-2, -200), (4, -200), (2, -170), (-1, -150))["hf"]
    assert s["pm"] == pytest.approx(17.5, abs=0.1) and s["conditional"] is True and s["crossings"] == 3
    assert s["gm"] is None and s["gmFall"] == pytest.approx(2.67, abs=0.02)
    # the same that never comes back: it would oscillate
    s = pts((10, -140), (6, -190), (-2, -200), (-4, -200))["hf"]
    assert s["pm"] < 0 and s["gm"] == pytest.approx(-6.8, abs=0.01) and "conditional" not in s
    # over 0 dB twice, the second pass the deeper: both ways the gain may move, each with its frequency
    s = pts((30, -120), (20, -200), (10, -160), (-4, -150), (-10, -200))["hf"]
    assert s["conditional"] is True and s["gmFall"] == pytest.approx(15.0, abs=0.01) and s["gm"] == pytest.approx(7.6, abs=0.01)
    assert s["gmFallHz"] < s["gmHz"]


def test_a_conditionally_stable_sweep_that_ends_over_0_db_still_says_so():
    s = margins(LOOPS["conditionally stable"], -1, hi=2000.0)["hf"]
    assert s["endDb"] > 0 and s["pm"] is None and s["conditional"] is True and s["gmFall"] == pytest.approx(26.2, abs=0.2)


def test_chatter_about_0_db_is_a_crossing_for_the_count_and_the_minimum_or_for_neither():
    f = np.geomspace(100, 10000, 400)
    g = -20 * np.log10(f / 1000)
    ph = -100 - 40 * np.log10(f / 1000)                   # -100 degrees at the crossover
    ripple = np.where(np.arange(400) % 2, 1.0, -1.0)
    small = E.loop_margins(f, g + 0.08 * ripple, ph, "excluded")["hf"]
    assert small["crossings"] == 1 and small["pm"] == pytest.approx(80.0, abs=0.4)
    x = np.log10(f / 1000)
    # a real second visit over 0 dB: 3 dB more about 1250 Hz, so that the gain falls through 0 dB for good where
    # 20 x = 3 exp(-((x - x0) / 0.03)^2), found here by halving
    x0 = math.log10(1.25)
    over = lambda v: -20 * v + 3 * math.exp(-((v - x0) / 0.03) ** 2)      # noqa: E731
    a, b = x0, x0 + 0.1
    for _ in range(50):
        a, b = ((a + b) / 2, b) if over((a + b) / 2) > 0 else (a, (a + b) / 2)
    s = E.loop_margins(f, g + 3 * np.exp(-((x - x0) / 0.03) ** 2), ph, "excluded")["hf"]
    assert s["crossings"] == 3 and s["crossHz"] == pytest.approx(1000 * 10 ** a, rel=0.002)
    assert s["pm"] == pytest.approx(80 - 40 * a, abs=0.1)


def test_a_crossing_further_past_180_degrees_never_reads_better():
    pm = {}
    for at in (-200, -350, -530, -710):
        f = np.geomspace(100, 10000, 400)
        x = np.log10(f / 100) / 2                          # 0 to 1 over the sweep, crossed at a half
        pm[at] = E.loop_margins(f, 20 - 40 * x, 2 * at * x, "excluded")["hf"]["pm"]
    assert pm[-200] == pytest.approx(-20, abs=1) and pm[-530] == pytest.approx(-350, abs=1)
    assert pm[-200] > pm[-350] > pm[-530] > pm[-710]


def test_the_closest_approach_is_read_along_the_curve_not_across_a_chord():
    lm = pts((12, -100), (6.0206, -150), (6.0206, -210), (6, -230), (5, -240))
    assert lm["closest"]["dist"] == pytest.approx(1.0, abs=0.001)             # |T| = 2 at -180 degrees; the chord reads 0.73
    assert lm["closest"]["peakingDb"] == pytest.approx(0.0, abs=0.01)


# -- phase that isn't known ------------------------------------------------------------------------------------------------
def test_a_margin_that_hangs_on_a_phase_not_known_is_withheld_with_the_cause():
    f = np.geomspace(100, 20000, 60)
    t = LOOPS["single pole"](f)
    g, ph = 20 * np.log10(np.abs(t)), np.degrees(np.angle(t))
    whole = E.loop_margins(f, g, ph, "excluded")
    assert whole["hf"]["pm"] == pytest.approx(90.1, abs=0.5)
    i = int(np.searchsorted(f, 5000.0))                    # over 0 dB, under the crossover at 10 kHz
    gone = np.delete(np.arange(60), i)
    for lm in (E.loop_margins(f[gone], g[gone], ph[gone], "excluded", missing=[f[i]]),
               E.loop_margins(f, g, ph, "excluded", trusted=np.arange(60) != i),
               E.loop_margins(f, g, ph + np.where(np.arange(60) >= i, 130.0, 0.0), "excluded")):
        assert lm["hf"]["pm"] is None and lm["hf"]["gm"] is None
        lo, hi = lm["hf"]["unresolved"]
        assert lo == pytest.approx(f[i - 1], rel=1e-5) and f[i] <= hi * 1.00001
    # under 0 dB, far below -1, a gap costs neither the phase margin nor the closest approach
    t = 1000 * pole(f, 10) * pole(f, 12000) ** 2
    j = 58
    lm = E.loop_margins(f, 20 * np.log10(np.abs(t)), np.degrees(np.angle(t)), "excluded", trusted=np.arange(60) != j)
    assert lm["hf"]["pm"] is not None


def test_a_delay_too_long_for_the_tones_spacing_is_not_followed_on_the_wrong_turn():
    # 1 ms and a tone an octave: over 1 kHz the phase turns more than half a turn from one tone to the next
    f = 31.25 * 2.0 ** np.arange(10)
    t = 30 * pole(f, 200) * delay(f, 1e-3)
    lm = E.loop_margins(f, 20 * np.log10(np.abs(t)), np.degrees(np.angle(t)), "excluded")
    assert lm["hf"]["pm"] is None and lm["hf"]["unresolved"][0] >= 250


def test_a_tone_that_clipped_leaves_a_gap_the_margins_know_of():
    steps = [{"f": x} for x in (100.0, 200.0, 400.0)]
    got = E._loop_curve({"f": [100.0, 400.0], "gain": [1, 2], "phase": [0, 0]}, [{"f": [100.0, 400.0], "trust": [True, False]}], steps, True)
    assert got["missing"] == [200.0] and got["trusted"] == [True, False]
    got = E._loop_curve({"f": [100.0, 400.0], "gain": [1, 2], "phase": [0, 0]},
                        [{"f": [100.0, 400.0], "coh": [0.99, 0.9]}, {"f": [100.0, 400.0], "coh": [0.3, 0.9]}], None, False)
    assert got["missing"] == [] and got["trusted"] == [False, True]


# -- whole measurements ----------------------------------------------------------------------------------------------------
def _broken(fn, **fr):
    """The loop measured broken on the simulated analyzer: the generator into the break, T times it back on IN R."""
    jig = FeedbackLoop(mode="broken")
    jig.t = lambda f: fn(np.asarray(f, dtype=float))
    qa = QA403(FakeAnalyzer(jig=jig), relock_s=0)
    qa.connect()
    qa.arm(0.0, output="unbalanced")
    s = ST.validate_patch(ST.defaults(), {"path": {"mode": "Unbalanced"},
                                          "fr": dict({"len": 131072, "level": -80.0, "range": 6, "loop": "On",
                                                      "ref": "Generator", "start": 10.0, "stop": 23000.0}, **fr)})
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    return json.loads(json.dumps(E.ANALYSE["fr"](raw, s))), s


def test_a_broken_loop_measured_end_to_end_reads_its_own_margins():
    fn = LOOPS["two poles under the band"]
    (hz, pm), = truth(fn, hi=23000.0)[0]
    res, s = _broken(fn)
    lp = res["loop"]["R"]
    assert lp["label"] == "R" and lp["inverted"] is False and lp["inversionFrom"] == "automatic"
    assert lp["hf"]["pm"] == pytest.approx(pm, abs=1.5) and lp["hf"]["crossHz"] == pytest.approx(hz, rel=0.02)
    assert ["The loop", "T, no inversion in the measurement (automatic)"] in _figures(res, s)["loop1k"]["detail"]
    # the setting: the same loop taken for -T, as told
    s2 = ST.validate_patch(s, {"fr": {"loopInversion": "included"}})
    assert s2["fr"]["loopInversion"] == "included"
    res, s = _broken(fn, loopInversion="included")
    assert res["loop"]["R"]["inverted"] is True and res["loop"]["R"]["inversionFrom"] == "set"
    # (what is drawn is then the loop's own phase less half a turn, whole turns apart; on automatic the loop's own)
    auto, _ = _broken(fn)
    for r, less in ((res, 180.0), (auto, 0.0)):
        d = r["graph"]["loop"]["R"]
        i = int(np.argmin(np.abs(np.asarray(d["f"]) - 1000.0)))
        want = float(np.degrees(np.angle(fn(d["f"][i])))) - less
        assert abs((d["phase"][i] - want + 180.0) % 360.0 - 180.0) < 1.5


def test_the_injection_run_says_how_its_inversion_was_known(tmp_path):
    res, s = _run(LOOPS["single pole"])
    for inverted, head in ((True, "(inversion taken out, unwrapped)"), (False, "(as measured, unwrapped)")):
        now = json.loads(json.dumps(res))
        now["loop"]["L"]["inverted"] = inverted
        write_csv(tmp_path / "fr.csv", "fr", {"id": "r0001", "created": "2026-12-29T12:00:00", "results": now, "settings": s})
        assert f"loop phase L over R deg {head}" in (tmp_path / "fr.csv").read_text(encoding="utf-8")
    assert res["loop"]["L"]["inversionFrom"] == "hookup"
    assert ["The loop", "−T, inversion taken out (from the hookup)"] in _figures(res, s)["loop1k"]["detail"]
    row = next(r for r in readings_rows("fr", res) if r[0] == "  loop measured as")
    assert row[1] == "−T, inversion taken out (from the hookup)"


def test_the_setting_is_a_setting_like_loop_gain():
    s = ST.defaults()
    assert s["fr"]["loopInversion"] == "auto"
    for v in ("auto", "included", "excluded"):
        assert ST.validate_patch(s, {"fr": {"loopInversion": v}})["fr"]["loopInversion"] == v
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(s, {"fr": {"loopInversion": "yes"}})


@pytest.mark.parametrize("gone", ["left out by the sweep", "clipped"])
def test_a_stepped_run_that_left_out_the_tone_at_the_crossover_gives_no_margin(gone):
    """A step whose tone wasn't held is kept apart (meta["missing"]) and is not among the steps read: at 12 an octave the
    two beside it are 1/6 octave apart, and were joined straight across."""
    loop = LT.Loop(300.0, [10.0, 6000.0])
    fn = lambda f: 300 * pole(f, 10) * pole(f, 6000)      # noqa: E731
    jig = FeedbackLoop(mode="broken")
    jig.t = lambda f: fn(np.asarray(f, dtype=float))
    qa = QA403(FakeAnalyzer(jig=jig), relock_s=0)
    qa.connect()
    qa.arm(0.0, output="unbalanced")
    s = ST.validate_patch(ST.defaults(), {"path": {"mode": "Unbalanced"}, "fr": {"method": "Stepped", "ppo": "12", "level": -60.0, "range": 6,
                                                                                 "loop": "On", "loopInversion": "excluded", "start": 500.0, "stop": 12000.0}})
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    want = LT.truth(loop, np.geomspace(500, 12000, 400))["hf"]
    whole = E.ANALYSE["fr"](raw, s)["loop"]["R"]["hf"]
    assert whole["pm"] == pytest.approx(want["pm"], abs=0.5)
    steps = raw.meta["steps"]
    i = min(range(len(steps)), key=lambda k: abs(math.log(steps[k]["f"] / want["pmHz"])))
    meta = copy.deepcopy(raw.meta)
    out = meta["steps"].pop(i)
    if gone == "clipped":
        meta["steps"].insert(i, dict(out, overloaded=True))
        cut = E.Raw(raw.meas, raw.fs, raw.arrays, meta)
    else:
        meta["missing"] = [{"f": out["f"], "dbv": out["dbv"], "why": "the tone wasn't held"}]
        cut = E.Raw(raw.meas, raw.fs, {c: np.delete(x, i, axis=0) if x.ndim == 2 else x for c, x in raw.arrays.items()}, meta)
    res = json.loads(json.dumps(E.ANALYSE["fr"](cut, s)))
    side = res["loop"]["R"]["hf"]
    assert side["pm"] is None and side["gm"] is None and side["crossHz"] is None
    lo, hi = side["unresolved"]
    assert lo < out["f"] < hi
    row = next(r for r in readings_rows("fr", res) if r[0] == "  phase margin")
    assert "the phase isn't resolved near" in row[2]
    # the one tone it has no figure for is named among what the margins assume, there and in the readings
    named = [t for t in res["loop"]["R"]["assumed"] if "no reading at" in t]
    assert len(named) == 1 and W.sig(out["f"] / 1000 if out["f"] >= 1000 else out["f"]) in named[0]
    assert named[0] in next(r for r in readings_rows("fr", res) if r[0] == "  assumptions and limits")[2]


def _stepped(fn, **fr):
    return _broken(fn, **dict({"method": "Stepped", "ppo": "12", "level": -60.0, "loopInversion": "excluded"}, **fr))


def test_a_stepped_sweep_says_that_a_resonance_between_its_tones_is_not_seen():
    """T = 1000 / (jf (1 + jx)) (1 - x^2 + 0.01 jx) / (1 - x^2 + 0.0001 jx), x = f / 10000, 10 kHz midway between two tones at
    12 an octave: true -33 degrees and -13.9 dB, where the tones show 84 degrees. No stepped sweep sees it: it is said."""
    x = np.concatenate([np.geomspace(0.01, 0.98, 4000), 1 + np.linspace(-0.02, 0.02, 400001)])
    fn = lambda f: (1000 / (1j * f * (1 + 1j * f / 1e4)) * (1 - (f / 1e4) ** 2 + 0.01j * f / 1e4)      # noqa: E731
                    / (1 - (f / 1e4) ** 2 + 0.0001j * f / 1e4))
    t = fn(1e4 * x)
    ph = np.degrees(np.unwrap(np.angle(t)))
    at = np.flatnonzero((np.abs(t[1:]) >= 1) != (np.abs(t[:-1]) >= 1))
    assert min(180 + ph[at]) == pytest.approx(-32.9, abs=0.5) and 180 + ph[at[0]] == pytest.approx(84.3, abs=0.1)
    past = np.flatnonzero((ph[1:] < -180) != (ph[:-1] < -180))
    assert max(20 * np.log10(np.abs(t[past]))) == pytest.approx(13.9, abs=0.2)
    f = 1e4 * 2.0 ** ((np.arange(-72, 12) + 0.5) / 12)
    lm = E.loop_margins(f, 20 * np.log10(np.abs(fn(f))), np.degrees(np.angle(fn(f))), "excluded", stepped=True)
    assert lm["hf"]["pm"] == pytest.approx(84.3, abs=0.2) and W.LOOP_BETWEEN in lm["assumed"]
    assert W.LOOP_BETWEEN == ("The loop gain is assumed to be smooth between the tones. A resonance narrower than their spacing doesn't "
                              "show.")


def test_every_stepped_run_says_so_in_its_result_and_no_other_run_does(tmp_path):
    fn = LOOPS["single pole"]
    for inversion in ("excluded", "auto"):
        res, s = _stepped(fn, start=100.0, stop=20000.0, ppo="6", loopInversion=inversion)
        said = res["loop"]["R"]["assumed"]
        assert said.count(W.LOOP_BETWEEN) == 1
        assert any(W.LOOP_BETWEEN in v for k, v in _figures(res, s)["pmHigh"]["detail"] if k.startswith("Assumptions and limits"))
        assert W.LOOP_BETWEEN in next(r for r in readings_rows("fr", res) if r[0] == "  assumptions and limits")[2]
        write_csv(tmp_path / "fr.csv", "fr", {"id": "r0001", "created": "2026-12-29T12:00:00", "results": res, "settings": s})
        assert W.LOOP_BETWEEN in (tmp_path / "fr.csv").read_text(encoding="utf-8")
    for method in ("Chirp", "Noise"):
        assert W.LOOP_BETWEEN not in _broken(fn, method=method)[0]["loop"]["R"]["assumed"]


# -- as shown, graded, written and drawn -----------------------------------------------------------------------------------
def _planted(**loops):
    """A run's results with the loops given in place of its own."""
    res, s = _run(LOOPS["single pole"])
    res["loop"] = {}
    for c, lm in loops.items():
        lm.pop("_phase", None)
        res["loop"][c] = json.loads(json.dumps(dict(lm, label=c)))
    res["channelsRead"] = "LR"
    return res, s


def test_each_channel_of_a_stereo_loop_says_its_own():
    unclear = margins(READERS["all-pass at 10 Hz"][0], 1, 10, 2000)
    res, s = _planted(L=margins(LOOPS["single pole"], 1), R=margins(LOOPS["single pole"], -1))
    d = dict(map(tuple, _figures(res, s)["loop1k"]["detail"]))
    assert d["The loop, L"].startswith("T, no inversion") and d["The loop, R"].startswith("−T, inversion taken out")
    res, s = _planted(L=margins(LOOPS["single pole"], 1), R=unclear)
    figs = _figures(res, s)
    d = dict(map(tuple, figs["loop1k"]["detail"]))
    assert d["The loop, L"].startswith("T, no inversion") and d["The loop, R"] == "The app can't tell T from −T. The phase is shown as measured. Set Loop inversion."
    assert figs["pmHigh"]["per"]["L"]["value"] is not None and figs["pmHigh"]["per"]["R"]["value"] is None


def test_a_negative_gain_margin_says_which_way_the_gain_must_move():
    res, s = _planted(L=margins(lambda f: 10000 * pole(f, 15) ** 3))
    c = _figures(res, s)["gmHigh"]["per"]["L"]
    assert c["text"] == "−61.9" and c["why"] == "would oscillate: gain must fall by 61.9 dB"
    assert _figures(res, s)["pmHigh"]["per"]["L"]["why"] == "the loop would oscillate"
    row = [r for r in readings_rows("fr", res) if r[0] == "  gain margin"][0]
    assert row[1] == "-61.9 dB (would oscillate: the gain must fall by this much)"


def test_the_words_of_a_loop_s_cards_are_short_enough_for_a_card():
    f = LT.sweep(10, 20000, 24)
    back = 180 - np.degrees(np.arctan(f / 100))            # (positive feedback at its largest gain)
    turned, at = LT.Loop(2.225 / 1000.0, [1000.0, 1000.0], dc=1, delay=780e-6), 1000 * 1.7 ** (np.arange(-50, 51) / 50)
    hidden = E.loop_margins(at, turned.db(at), turned.phase(at), "excluded")
    assert W.loop_withheld(hidden, hidden["hf"]).startswith("360° turns unknown with a 0.")
    for lm in (E.loop_margins(f, 20 * np.log10(8 * np.abs(pole(f, 100))), back, "excluded"),
               E.loop_margins(f[f < 400], 20 * np.log10(8 * np.abs(pole(f, 100)))[f < 400], back[f < 400], "excluded"),
               margins(READERS["all-pass at 10 Hz"][0], 1, 10, 2000), margins(LOOPS["conditionally stable"], -1),
               margins(lambda f: 10000 * pole(f, 15) ** 3), margins(LOOPS["resonance"], -1, hi=9000.0), hidden):
        res, s = _planted(L=lm)
        for fid in ("pmHigh", "gmHigh"):
            f = _figures(res, s)[fid]
            w = f["per"]["L"]["why"]
            # (a card leaves a reason of more words out beside a figure; a dash's cause stands whole under it, whatever its length)
            dash = f["per"]["L"]["value"] is None
            assert "; " not in w and (dash or len(w.split()) <= PR.CARD_WORDS), w
            assert not dash or w and (len(w.split()) <= PR.CARD_WORDS or not PR.card_said(f, None, {})["reason"]), w
            assert "stable now" not in w


def test_a_limit_on_n_degrees_or_less_fails_where_that_already_fails_and_is_else_not_judged():
    # the bound is the margin at the first crossover of the resonance's loop, from its formula
    most = min(truth(LOOPS["resonance"], hi=9000.0)[0], key=lambda x: x[1])[1]
    res, s = _planted(L=margins(LOOPS["resonance"], -1, hi=9000.0, n=8000))
    assert res["loop"]["L"]["hf"]["pmAtMost"] == pytest.approx(most, abs=0.01) and 85.0 < most < 85.2
    row = [r for r in readings_rows("fr", res) if r[0] == "  phase margin"][0]
    assert row[1] == f"{math.ceil(most * 10) / 10:.1f} ° or less (the sweep ends above 0 dB)"
    for least, state in ((90.0, "fail"), (most + 0.02, "fail"), (most - 0.02, "not read"), (45.0, "not read")):
        assert _graded(res, least)["state"] == state, least


def _graded(res, least):
    rule = {"meas": "fr", "reading": "phase margin", "under": ["Loop crossover above the band"], "min": least}
    return LM.grade_rules("fr", res, LM.check_rules([rule]))[0]


def test_a_bound_is_graded_as_it_is_and_only_shown_rounded_up(tmp_path):
    # -94.996 degrees at a crossover, the sweep ending over 0 dB: 85.004 or less
    f = 100.0 * 2.0 ** (np.arange(41) / 10)
    g = np.interp(np.arange(41), [0, 10, 20, 40], [10.0, -10.0, 10.0, 10.0])
    res, s = _planted(L=E.loop_margins(f, g, np.full(41, -94.996), "excluded"))
    assert res["loop"]["L"]["hf"]["pmAtMost"] == pytest.approx(85.004, abs=1e-6)
    assert _graded(res, 85.002)["state"] == "not read" and _graded(res, 85.006)["state"] == "fail"
    assert _cell(_figures(res, s), "pmHigh")["why"] == "86° or less (sweep ends above 0 dB)"
    write_csv(tmp_path / "fr.csv", "fr", {"id": "r0001", "created": "2026-12-29T12:00:00", "results": res, "settings": s})
    full = [r for r in csv.reader(open(tmp_path / "fr.csv", encoding="utf-8")) if r[:3] == ["reading", "phase margin", "L"]]
    assert float(full[0][4]) == pytest.approx(85.004, abs=1e-6) and full[0][5:7] == ["°", "<"], full
    assert any("or less" in x for x in full[0]), full


def test_a_bound_that_says_nothing_is_no_figure_on_the_card_or_in_the_readings():
    for deg, why, row in ((179.5, "beyond the sweep (it ends above 0 dB): sweep wider", "— (beyond the sweep (it ends above 0 dB): sweep wider)"),
                          (179.4, "179.4° or less (sweep ends above 0 dB)", "179.4 ° or less (the sweep ends above 0 dB)")):
        lm = margins(LOOPS["resonance"], -1, hi=9000.0)
        lm["hf"]["pmAtMost"] = deg
        res, s = _planted(L=lm)
        assert _figures(res, s)["pmHigh"]["per"]["L"]["why"] == why
        assert [r for r in readings_rows("fr", res) if r[0] == "  phase margin"][0][1] == row
        assert res["loop"]["L"]["hf"]["pmAtMost"] == deg and _graded(res, 179.6)["state"] == "fail"      # (the figure stays, and is graded)


def test_a_distance_is_called_comfortable_only_where_the_margins_show_that_the_loop_is_stable():
    detail = lambda lm: dict(map(tuple, _figures(*_planted(L=lm))["closest"]["detail"]))      # noqa: E731
    fine = margins(LOOPS["valve amplifier"], 1, 1.0)
    assert detail(fine) == {"Comfortable": "over 0.7; under 0.4 rings"}
    turned, at = LT.Loop(2.225 / 1000.0, [1000.0, 1000.0], dc=1, delay=780e-6), 1000 * 1.7 ** (np.arange(-50, 51) / 50)
    hidden = E.loop_margins(at, turned.db(at), turned.phase(at), "excluded")
    assert hidden["closest"]["dist"] is not None
    d = detail(hidden)
    assert "Comfortable" not in d and d["This distance alone"].startswith("doesn't show that the loop is stable (360° turns unknown with a 0.")
    d = detail(margins(LOOPS["conditionally stable"], -1))
    assert d == {"This distance alone": "doesn't show that the loop is stable (it oscillates if its gain falls by 26.2 dB)"}
    assert detail(margins(lambda f: 10000 * pole(f, 15) ** 3)) == {"This distance alone": "doesn't show that the loop is stable (the loop would oscillate)"}


def test_a_fall_that_is_not_resolved_is_said_beside_the_gain_margin():
    lm = margins(LOOPS["conditionally stable"], -1)
    lm["hf"].update(gm=11.6, gmHz=20000.0, gmUnresolved=[9000.0, 9528.0])
    lm["hf"].pop("gmFall")
    res, s = _planted(L=lm)
    f = _figures(res, s)["gmHigh"]
    assert f["per"]["L"]["why"] == "may oscillate if gain falls: how far unresolved" and PR.card_said(f, None, {})["reason"]
    assert ["Maximum gain drop", "how far isn't resolved near 9.26 kHz"] in f["detail"]
    assert [r for r in readings_rows("fr", res) if r[0] == "  gain margin"][0][1] == "11.6 dB (may oscillate if the gain falls: how far isn't resolved near 9.26 kHz)"


def test_a_card_never_rounds_a_sign_or_a_fall_away():
    lm = margins(LOOPS["conditionally stable"], -1)
    lm["hf"].update(pm=-0.5, gm=-0.04, gmHz=2990.0, gmFall=0.04)
    figs = _figures(*_planted(L=lm))
    pm, gm = figs["pmHigh"]["per"]["L"], figs["gmHigh"]["per"]["L"]
    assert pm["text"] == "−0.5°" and gm["text"] == "−0.04" and gm["why"] == "would oscillate: gain must fall by 0.04 dB"
    assert ["Maximum gain drop", "0.04 dB, at 343.5 Hz"] in figs["gmHigh"]["detail"]


def test_what_the_margins_assume_is_left_out_where_there_are_none():
    turned, at = LT.Loop(2.225 / 1000.0, [1000.0, 1000.0], dc=1, delay=780e-6), 1000 * 1.7 ** (np.arange(-50, 51) / 50)
    lm = E.loop_margins(at, turned.db(at), turned.phase(at), "excluded")
    assert lm["assumed"][0] == W.LOOP_TURNS and len(lm["assumed"]) == 2
    res, s = _planted(L=lm)
    assert ["Assumptions and limits", lm["assumed"][1]] in _figures(res, s)["pmHigh"]["detail"]
    assert next(r for r in readings_rows("fr", res) if r[0] == "  assumptions and limits")[1] == lm["assumed"][1]


def test_what_the_margins_assume_stands_in_the_card_and_the_readings():
    lm = margins(LOOPS["single pole"], 1)
    res, s = _planted(L=lm)
    assert lm["assumed"] == [W.LOOP_TURNS, W.LOOP_AUTOMATIC]
    said = " ".join(lm["assumed"])
    assert ["Assumptions and limits", said] in _figures(res, s)["pmHigh"]["detail"]
    assert next(r for r in readings_rows("fr", res) if r[0] == "  assumptions and limits")[1] == said


def test_the_readings_give_the_cause_and_the_fall_as_the_card_does():
    res, s = _planted(L=margins(READERS["all-pass at 10 Hz"][0], 1, 10, 2000), R=margins(LOOPS["conditionally stable"], -1))
    rows = readings_rows("fr", res)
    get = lambda n: next(r for r in rows if r[0] == n)      # noqa: E731
    assert get("  phase margin")[1] == "— (inversion unknown: set Loop inversion)" == get("Modulus margin")[1]
    assert get("  maximum gain drop")[2] == "26.2 dB"


def test_the_caption_and_the_axis_say_what_was_done():
    plots = pytest.importorskip("app.plots")
    import matplotlib.pyplot as plt

    def drawn(**loops):
        res, _ = _planted(**loops)
        res["graph"]["loop"] = {c: {"f": [10.0, 100.0], "gain": [1.0, 0.0], "phase": [0.0, -90.0]} for c in loops}
        fig, ax = plt.subplots()
        said = plots._draw_fr_more(ax, plots.THEMES["light"], res, res["graph"], "phase")
        label = ax.get_ylabel()
        trace.append(ax.get_lines()[0].get_label())
        plt.close(fig)
        return said, label
    trace = []
    said, label = drawn(L=margins(LOOPS["single pole"], -1))
    assert label == "degrees, the inversion taken out" and trace[-1] == "L, inversion taken out (automatic)"
    assert "PM 90° above, beyond the sweep below" in said
    said, label = drawn(L=margins(LOOPS["single pole"], 1))
    assert label == "degrees" and trace[-1] == "L, no inversion (automatic)"
    said, label = drawn(L=margins(READERS["all-pass at 10 Hz"][0], 1, 10, 2000))
    assert label == "degrees" and "L: inversion unknown: set Loop inversion" in said and "PM" not in said
    said, _ = drawn(L=margins(LOOPS["resonance"], -1, hi=9000.0))
    assert "PM 86° or less above" in said
    said, _ = drawn(L=margins(lambda f: 0.1 * pole(f, 1000), 1))
    assert "never above 0 dB" in said
    said, label = drawn(L=margins(LOOPS["valve amplifier"], 1, 100.0), R=margins(LOOPS["single pole"], -1))
    assert label == "degrees, the inversion taken out of R"


def test_a_saved_loop_run_opened_again_keeps_its_figures_and_says_nothing_new():
    p = Path(__file__).resolve().parent / "fixtures" / "present" / "analog" / "fr_loop.json.gz"
    with gzip.open(p, "rt", encoding="utf-8") as fh:
        rec = json.load(fh)
    res, was = rec["results"], rec["results"]["loop"]["L"]
    figs = {f["id"]: f for f in PR.present("fr", rec, "as measured", None)["figures"]}
    assert _cell(figs, "pmHigh")["value"] == was["hf"]["pm"] and _cell(figs, "gmHigh")["value"] == was["hf"]["gm"]
    assert _cell(figs, "closest")["value"] == was["closest"]["dist"]
    assert _cell(figs, "gmLow")["why"] == "the phase never reaches +180°"
    assert ["The loop", "−T, inversion taken out"] in figs["loop1k"]["detail"]
    rows = readings_rows("fr", res)
    assert not any(r[0] in ("  loop measured as", "  maximum gain drop") for r in rows)
    assert [r[1] for r in rows if r[0] == "  phase margin"] == ["17.1 °", "42.3 °"]
    assert [r[1] for r in rows if r[0] == "  gain margin"] == ["4.8 dB", "—"]
