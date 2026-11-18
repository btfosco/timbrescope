"""A feedback loop's stability from its loop gain: margins on both sides of the band, against a known loop."""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app.readings import readings_rows, write_csv
from qa403 import QA403
from qa403.dut import FeedbackLoop
from qa403.fake import FakeAnalyzer


def loop_gain(f, t0=10.0, **kw):
    """A valve amplifier's loop gain, roughly: two high-pass corners below the band (40, 100 Hz), three poles above."""
    return FeedbackLoop(t0, **kw).t(f)


def exact(t0=10.0, lead_s=0.0, **kw):
    f = np.geomspace(1.0, 200000.0, 20000)
    t = loop_gain(f, t0, **kw) * np.exp(2j * np.pi * f * lead_s)
    return E.loop_margins(f, 20 * np.log10(np.abs(t)), np.degrees(np.angle(t)))


def test_margins_of_a_known_loop_either_way_up_and_on_a_coarse_grid():
    ref = exact()
    assert ref["ok"] and ref["above"] and ref["peak"]["db"] == pytest.approx(20 * math.log10(np.max(np.abs(loop_gain(np.geomspace(100, 1e4, 4000))))), abs=0.01)
    # below the band: |T| = 1 near 20 Hz, the phase there a lead of atan(40/f) + atan(100/f), less the poles' small lag
    assert 15 < ref["lf"]["crossHz"] < 30 and abs(loop_gain(np.array([ref["lf"]["crossHz"]]))[0]) == pytest.approx(1, abs=0.005)
    f = ref["lf"]["crossHz"]
    lead = math.degrees(math.atan(40 / f) + math.atan(100 / f))
    lag = sum(math.degrees(math.atan(f / p)) for p in (1000, 3000, 8000))
    assert ref["lf"]["pm"] == pytest.approx(180 - lead + lag, abs=0.1)
    assert ref["lf"]["gm"] is None                       # two corners never reach +180
    # above it, three poles: the phase passes -180 where atan sums to 180 (less the lead), the gain margin there
    t = loop_gain(np.array([ref["hf"]["gmHz"]]))[0]
    assert math.degrees(np.angle(t)) == pytest.approx(180, abs=0.2) or math.degrees(np.angle(t)) == pytest.approx(-180, abs=0.2)
    assert ref["hf"]["gm"] == pytest.approx(-20 * math.log10(abs(t)), abs=0.02)
    assert abs(loop_gain(np.array([ref["hf"]["crossHz"]]))[0]) == pytest.approx(1, abs=0.005)
    assert ref["closest"]["dist"] == pytest.approx(np.min(np.abs(1 + loop_gain(np.geomspace(1, 2e5, 200000)))), abs=0.002)
    # an injection reads -T: the inversion is found and taken out; a coarse grid with the phase wrapped gives the same
    f = np.geomspace(5, 50000, 120)
    t = -loop_gain(f)
    inj = E.loop_margins(f, 20 * np.log10(np.abs(t)), (np.degrees(np.angle(t)) + 180) % 360 - 180)
    assert inj["inverted"] and not ref["inverted"]
    for k in ("hf", "lf"):
        assert inj[k]["crossHz"] == pytest.approx(ref[k]["crossHz"], rel=0.02)
        assert inj[k]["pm"] == pytest.approx(ref[k]["pm"], abs=1.0)
    assert inj["hf"]["gm"] == pytest.approx(ref["hf"]["gm"], abs=0.3)
    # a loop that never reaches unity: no crossovers, nothing to fail
    weak = exact(t0=0.5)
    assert not weak["above"] and weak["hf"]["crossHz"] is None and weak["lf"]["crossHz"] is None
    # a sweep that stops short of the crossover says where it ended and how much loop gain was left
    f = np.geomspace(20, 2000, 60)
    short = E.loop_margins(f, 20 * np.log10(np.abs(loop_gain(f))), np.degrees(np.angle(loop_gain(f))))
    assert short["hf"]["crossHz"] is None and short["hf"]["endHz"] == pytest.approx(2000) and short["hf"]["endDb"] > 0


@pytest.mark.parametrize("hookup", ["broken loop", "injection"])
def test_a_measured_loop_reads_the_margins_it_was_given(hookup, tmp_path):
    inj = hookup == "injection"
    # Broken loop: IN R reads T against the generator. Injection: the generator's signal goes in series with the loop,
    # so the loop's input side (IN R) is x / (1 + T) and what comes back (IN L) -T x / (1 + T): L over R is -T.
    fake = FakeAnalyzer(jig=FeedbackLoop(mode="injection" if inj else "broken"))
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="unbalanced")
    s = ST.defaults()
    s["path"].update(mode="Unbalanced")
    s = ST.validate_patch(s, {"fr": {"len": 131072, "level": -20.0, "range": 6, "loop": "On",
                                     "ref": "Right input" if inj else "Generator", "start": 10.0, "stop": 23000.0}})
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    r = E.ANALYSE["fr"](raw, s)
    # Against the generator the app removes the real analyzer's calibrated delay (46.30 samples); the simulator delays
    # by the same (latency_frames), so nothing is left; were they to differ the phase would lead by the difference. L over
    # R has no such error: both inputs share the delay.
    lead = 0.0 if inj else (r["channels"]["R"]["delayFrames"] - fake.latency_frames(raw.fs)) / raw.fs
    ref = exact(lead_s=lead)
    lp = r["loop"]["L" if inj else "R"]
    assert lp["inverted"] == inj and lp["label"] == ("L over R" if inj else "R")
    for k in ("hf", "lf"):
        assert lp[k]["crossHz"] == pytest.approx(ref[k]["crossHz"], rel=0.02), k
        assert lp[k]["pm"] == pytest.approx(ref[k]["pm"], abs=1.5), k
    assert lp["hf"]["gm"] == pytest.approx(ref["hf"]["gm"], abs=0.5)
    assert lp["loop1k"] == pytest.approx(20 * math.log10(abs(loop_gain(np.array([1000.0]))[0])), abs=0.1)
    if not inj:
        assert r["loop"]["L"]["peak"]["db"] == pytest.approx(0, abs=0.05)   # IN L is the generator itself: T = 1
    g = r["graph"]["loop"]["L" if inj else "R"]
    assert len(g["f"]) == len(g["gain"]) == len(g["phase"])
    rows = readings_rows("fr", r)
    cross = [row for row in rows if row[0] == "Loop crossover above the band"][0]
    assert cross[1 if inj else 2] != "—"
    write_csv(tmp_path / "fr.csv", "fr", {"id": "r0001", "created": "2026-11-10T12:00:00", "results": r, "settings": s})
    assert "loop gain" in (tmp_path / "fr.csv").read_text()
    # every view of the report draws, the loop ones included
    pytest.importorskip("matplotlib")
    from app import plots
    for view in plots.VIEWS["fr"]:
        png = plots.render_png("fr", r, s, view=view, width=600, height=300)
        assert png[:4] == b"\x89PNG", view
    s2 = ST.validate_patch(s, {"fr": {"view": "Nichols"}})
    assert plots.default_view("fr", s2) == "nichols"
