"""Loop gain's margins on the right branch and at the worst crossover, against loops whose margins are worked out here
from their formula: whether the inversion is in the measurement is read from the phase the gain's own slope accounts
for, so a loop whose phase is far behind in the band is not taken for the other branch; each margin is the smallest over
every crossover in the sweep; and a margin that can't be known is a dash with its cause."""
import json
import math

import numpy as np
import pytest

from app import engine as E
from app import present as PR
from app import settings as ST
from app.readings import readings_rows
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
    """[(Hz, phase margin)] at every 0 dB crossing from 100 Hz up, and the least |1 + T| from 10 Hz up with its
    frequency."""
    f = np.geomspace(10.0, hi, 400000)
    t = fn(f)
    a = np.abs(t)
    at = np.flatnonzero(((a[:-1] >= 1) != (a[1:] >= 1)) & (f[1:] >= lo))
    near = np.abs(1 + t)
    k = int(np.argmin(near))
    return [(float(f[i]), abs(float(np.degrees(np.angle(-t[i]))))) for i in at], (float(near[k]), float(f[k]))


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
    # -180 degrees is passed under 0 dB at first, then the resonance takes the gain over 0 dB with the phase through -540
    fn = lambda f: 30 * pole(f, 100) * pole(f, 5e3) * pole(f, 8e3) * resonance(f, 20e3, 40)      # noqa: E731
    f = np.geomspace(100, 90000, 400000)
    t = fn(f)
    ph = np.unwrap(np.angle(t))
    at = np.flatnonzero(np.floor((ph[:-1] + np.pi) / (2 * np.pi)) != np.floor((ph[1:] + np.pi) / (2 * np.pi)))
    worst = min(-20 * math.log10(abs(t[i])) for i in at)
    lm = margins(fn, n=2000)
    assert lm["hf"]["gm"] == pytest.approx(worst, abs=0.3)
    # a resonance that takes the phase through -180 degrees over 0 dB: the first crossover alone reads 74 degrees
    osc = margins(lambda f: 30 * pole(f, 100) * pole(f, 12e3) * resonance(f, 9e3, 12))
    assert osc["hf"]["crossings"] == 3 and osc["hf"]["pm"] < 0 and osc["hf"]["gm"] < -8
    assert "conditional" not in osc["hf"]


def test_a_conditionally_stable_loop_is_not_read_as_an_unstable_one():
    lm = margins(LOOPS["conditionally stable"], -1)
    assert lm["hf"]["pm"] == pytest.approx(64.6, abs=0.5)
    f = np.geomspace(100, 3000, 200000)
    t = LOOPS["conditionally stable"](f)
    k = int(np.argmax(np.degrees(np.unwrap(np.angle(t))) - 360 * (np.degrees(np.angle(t[0])) > 0) > -180))
    assert lm["hf"]["gm"] == pytest.approx(-20 * math.log10(abs(t[k])), abs=0.2) and lm["hf"]["gm"] < 0
    assert lm["hf"]["conditional"] is True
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
    # (the graph's points at their closest and no smoothing for the resonance: 1/24 octave rounds its peak off)
    res, s = _run(LOOPS[name], **({"smooth": "None"} if name == "resonance" else {}))
    lp = res["loop"]["L"]
    assert lp["label"] == "L over R" and lp["inverted"] is True
    assert lp["hf"]["pm"] == pytest.approx(pm, abs=1.5) and lp["hf"]["crossHz"] == pytest.approx(hz, rel=0.02)
    if dist is not None:
        assert lp["closest"]["dist"] == pytest.approx(dist, abs=0.02)
    c = _cell(_figures(res, s), "pmHigh")
    assert float(c["value"]) == lp["hf"]["pm"]
    if name == "resonance":
        assert c["where"].endswith(", the smallest of 3 crossovers"), c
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
    assert c["value"] is None and c["why"].startswith("the loop gain is over 0 dB again at the sweep's end (+")
    assert c["why"].endswith("so the margin is 85° or less")
    assert _cell(_figures(res, s), "pmLow")["why"] == "the loop gain stays under 0 dB there"
    # neither branch
    fn = lambda f: 1000 * pole(f, 10) * (1 - 1j * f / 150) / (1 + 1j * f / 150)      # noqa: E731
    lm = margins(fn)
    lm.pop("_phase")
    res["loop"]["L"] = dict(lm, label="L over R")
    figs = _figures(res, s)
    for fid in ("pmHigh", "gmHigh", "pmLow", "gmLow", "closest", "peaking", "feedback1k"):
        c = _cell(figs, fid)
        assert c["value"] is None and c["why"] == "can't tell whether the measurement holds the loop's inversion", (fid, c)
    assert _cell(figs, "loop1k")["value"] is not None
    # conditionally stable
    lm = margins(LOOPS["conditionally stable"], -1)
    lm.pop("_phase")
    res["loop"]["L"] = dict(lm, label="L over R")
    c = _cell(_figures(res, s), "gmHigh")
    assert c["value"] < 0 and c["why"] == "stable now; oscillates if the loop gain falls this much"


def test_a_saved_loop_run_reads_the_figures_it_was_saved_with():
    """The loop run 0.14.0 saved, its L over R curve (-T) read again: every figure as it stands in the run."""
    import gzip
    from pathlib import Path
    p = Path(__file__).resolve().parent / "fixtures" / "present" / "analog" / "fr_loop.json.gz"
    with gzip.open(p, "rt", encoding="utf-8") as fh:
        res = json.load(fh)["results"]
    was, rel = res["loop"]["L"], res["graph"]["rel"]
    # (the graph's gain is against 1 kHz's: the loop gain there added back)
    lm = E.loop_margins(rel["f"], np.asarray(rel["gain"]) + was["loop1k"], rel["phase"])
    assert lm["inverted"] is was["inverted"] and lm["above"] is was["above"] and lm["inversionUnclear"] is False
    for side in ("hf", "lf"):
        for k, v in was[side].items():
            assert lm[side][k] == (None if v is None else pytest.approx(v, abs=0.02, rel=2e-5)), (side, k)
    for k in ("dist", "hz", "peakingDb"):
        assert lm["closest"][k] == pytest.approx(was["closest"][k], abs=0.02, rel=2e-5)
    assert lm["loop1k"] == pytest.approx(was["loop1k"], abs=0.01) and lm["feedback1k"] == pytest.approx(was["feedback1k"], abs=0.01)
