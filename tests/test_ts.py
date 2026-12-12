"""A loudspeaker driver's Thiele–Small parameters from the Impedance run (app/ts.py): the maths against synthetic
curves of known parameters, the simulated jig, the pairing of an added-mass run with its free-air run in the demo
controller, and the readings, report and CSV. Demo only."""
import csv
import math

import numpy as np
import pytest

from app import engine as E
from app import imp as Z
from app import settings as ST
from app import ts as TS
from app.controller import Controller
from app.readings import readings_rows
from app.store import Store
from qa403 import QA403
from qa403.dut import Jig
from qa403.fake import FakeAnalyzer, LoudspeakerDriver

RHO_C2 = 1.204 * 343.0 ** 2


def driver_z(f, re=6.0, le_h=0.5e-3, fs=40.0, qms=5.0, qes=0.4, mms_g=20.0, added_g=0.0):
    """A driver's impedance, written out here apart from the fixture: Re and Le in series with a lossy parallel RLC (the
    motional impedance: Res = Bl²/Rms, Lces = Cms Bl², Cmes = (Mms + the mass added)/Bl²), from its free-air parameters."""
    w = 2 * np.pi * np.asarray(f, dtype=float)
    ws, mms = 2 * np.pi * fs, mms_g / 1000.0
    bl2 = ws * mms * re / qes
    cms = 1 / (ws ** 2 * mms)
    res, lces, cmes = bl2 / (ws * mms / qms), cms * bl2, (mms + added_g / 1000.0) / bl2
    return re + 1j * w * le_h + 1 / (1 / res + 1 / (1j * w * lces) + 1j * w * cmes)


def curve(z, f):
    return f, np.abs(z), np.degrees(np.angle(z))


F = np.geomspace(10.0, 20000.0, 96 * 11)          # 1/96 octave, as the readout's own curve


def test_the_readout_recovers_a_driver_s_parameters_from_its_curve():
    """fs, Qms, Qes and Qts within 2 % from one free-air curve; Mms, Cms and Vas within 5 % with an added-mass curve of
    the same driver."""
    fs, qms, qes, mms_g, sd = 40.0, 5.0, 0.4, 20.0, 220.0
    t = TS.readout(*curve(driver_z(F), F))
    assert t["found"] and not t["reTyped"] and "massG" not in t
    assert t["fs"] == pytest.approx(fs, rel=0.02) and t["qms"] == pytest.approx(qms, rel=0.02)
    assert t["qes"] == pytest.approx(qes, rel=0.02) and t["qts"] == pytest.approx(qms * qes / (qms + qes), rel=0.02)
    assert t["re"] == pytest.approx(6.0, rel=0.01) and t["re"] >= 6.0          # the lowest |Z|: never below Re
    assert t["r0"] == pytest.approx(t["zmax"] / t["re"], rel=1e-3) and t["f1"] < t["fs"] < t["f2"]
    assert t["qms"] == pytest.approx(t["fs"] * math.sqrt(t["r0"]) / (t["f2"] - t["f1"]), rel=1e-3)
    assert "lowest |Z|" in t["how"]["re"] and "phase crosses zero" in t["how"]["fs"]
    # Re typed: taken as it is, and closer still
    typed = TS.readout(*curve(driver_z(F), F), re=6.0)
    assert typed["reTyped"] and typed["re"] == 6.0 and typed["qes"] == pytest.approx(qes, rel=0.01) and "as typed" in typed["how"]["re"]
    # the same driver with 10 g on its cone, paired with the free-air run
    m = TS.readout(*curve(driver_z(F, added_g=10.0), F), sd_cm2=sd, mass_g=10.0, free={"id": "r0007", "fs": t["fs"]})
    assert m["fs"] == pytest.approx(fs * math.sqrt(mms_g / (mms_g + 10.0)), rel=0.02)
    cms = 1 / ((2 * np.pi * fs) ** 2 * mms_g / 1000.0)
    assert m["pairedWith"] == "r0007" and m["freeFs"] == t["fs"] and m["massG"] == 10.0
    assert m["mms"] == pytest.approx(mms_g, rel=0.05) and m["cms"] == pytest.approx(cms * 1000, rel=0.05)
    assert m["vas"] == pytest.approx(RHO_C2 * (sd / 1e4) ** 2 * cms * 1000, rel=0.05) and m["sdCm2"] == sd
    assert "r0007" in m["how"]["mms"] and "20 °C" in m["how"]["vas"] and "with the 10 g mass" in m["how"]["fs"]
    # its summary says the Qts is with the mass on too, not the driver's own
    assert TS.summary(m) == f"fs {TS.W.hz(m['fs'])} and Qts {TS.W.sig(m['qts'])} with 10 g, Vas {TS.W.sig(m['vas'])} litres"
    # no Sd: Mms and Cms, but no Vas, and the reason
    m = TS.readout(*curve(driver_z(F, added_g=10.0), F), mass_g=10.0, free={"id": "r0007", "fs": t["fs"]})
    assert m["vas"] is None and m["mms"] == pytest.approx(mms_g, rel=0.05) and "Sd" in m["how"]["vas"]
    assert TS.summary(t) == f"fs {TS.W.hz(t['fs'])}, Qts {TS.W.sig(t['qts'])} as a driver in free air"


def test_a_part_with_no_resonance_says_nothing_unless_a_driver_is_typed():
    for z in (np.full(len(F), 8.0) + 1e-4j * np.sin(F),                  # a resistor, its phase wandering about zero
              1 / (2j * np.pi * F * 1e-6),                               # a capacitor
              6.0 + 2j * np.pi * F * 0.5e-3,                             # a resistance and an inductance
              5.0 + 1 / (2j * np.pi * F * 1e-4) + 2j * np.pi * F * 1e-3):   # a series resonance: a dip, not a peak
        assert TS.readout(*curve(z, F)) is None
        out = TS.readout(*curve(z, F), sd_cm2=132.0)
        assert out["found"] is False and out["why"]
    # a resonance below the sweep: its peak runs off the bottom, and the reason says so, typed or not (the peak is a
    # driver's; sweeping from lower reads it)
    f = np.geomspace(36.0, 20000.0, 900)                                 # fs 40 Hz in it, f1 (28 Hz) not
    for kw in ({"mass_g": 5.0}, {}):
        out = TS.readout(*curve(driver_z(f), f), **kw)
        assert out["found"] is False and "bottom of the sweep" in out["why"] and "Sweep from lower" in out["why"]
    f = np.geomspace(20.0, 20000.0, 960)                                 # a subwoofer at 22 Hz swept from 20 Hz (f1 about 15 Hz)
    out = TS.readout(*curve(driver_z(f, re=3.4, le_h=1.8e-3, fs=22.0, qms=4.0, qes=0.45, mms_g=160.0), f))
    assert out["found"] is False and "Sweep from lower" in out["why"]
    f = np.geomspace(60.0, 20000.0, 800)                                 # the resonance below the sweep altogether
    assert "No |Z| peak with the phase crossing zero" in TS.readout(*curve(driver_z(f), f), mass_g=5.0)["why"]
    assert TS.readout(*curve(driver_z(f), f)) is None
    # a peak too small to be a resonance
    small = driver_z(F, le_h=0.0, qms=0.6, qes=4.0)                       # r0 about 1.15
    out = TS.readout(*curve(small, F), re=6.0)
    assert out["found"] is False and "less than 1.5 times Re" in out["why"]


def test_a_tweeter_whose_peak_sits_away_from_the_phase_crossing_is_found():
    """A low-Q driver with a voice-coil inductance: its |Z| peak sits a few points below where the phase crosses zero
    (here 4 of the 1/96-octave points, about 3 %), well inside the resonance's own width. Climbed to, it is read."""
    z = driver_z(F, re=4.0, le_h=0.05e-3, fs=1000.0, qms=1.5, qes=1.5, mms_g=0.3)
    f, mag, ph = curve(z, F)
    k = int(np.nonzero((ph[:-1] > 0) & (ph[1:] <= 0))[0][0])
    assert abs(int(np.argmax(mag)) - k) > TS.NEAR                         # the peak is further off than the old window looked
    t = TS.readout(f, mag, ph)
    assert t is not None and t["found"] and t["fs"] == pytest.approx(1000.0, rel=0.02)
    # within 5 %: the coil's inductance tilts the curve, a limit of the method the help names
    assert t["qms"] == pytest.approx(1.5, rel=0.05) and t["qes"] == pytest.approx(1.5, rel=0.05)
    assert t["qts"] == pytest.approx(0.75, rel=0.05) and t["re"] == pytest.approx(4.0, rel=0.01)


def _tank(f, r, l_h, c_f, r_core=None):
    """A winding (r + jwL) with its own capacitance across it, and the core's loss: a transformer's primary with the
    secondary open, or a choke."""
    w = 2 * np.pi * np.asarray(f, dtype=float)
    y = 1 / (r + 1j * w * l_h) + 1j * w * c_f + (1 / r_core if r_core else 0.0)
    return 1 / y


class Tank(Jig):
    def __init__(self, rs, r, l_h, c_f, r_core=None):
        super().__init__(rs, r=r, l_h=l_h)
        self.c_par, self.r_core = c_f, r_core

    def z(self, f):
        return _tank(np.where(np.asarray(f, dtype=float) > 0, f, 1e-3), self.r, self.l_h, self.c_par, self.r_core)


def test_a_transformer_s_winding_or_a_choke_is_not_a_driver():
    """A parallel resonance no driver could have (a winding with its own capacitance) gives no Driver figures: with
    nothing typed, nothing at all; typed, the reason. Its Qes would be far under any driver's, and its lowest |Z| is no
    resistance (the phase near +90 degrees there, where a driver's comes back to 0 at Re)."""
    parts = {"an output transformer's primary, 20 H, 250 ohm, 500 pF, 200 kohm core": (250.0, 20.0, 500e-12, 200e3),
             "a filter choke, 10 H, 150 ohm, 300 pF": (150.0, 10.0, 300e-12, None),
             "an MC step-up's primary, 0.1 H, 3 ohm, 10 nF": (3.0, 0.1, 10e-9, None)}
    for name, (r, l_h, c_f, r_core) in parts.items():
        for lo in (10.0, 100.0):                                          # from 100 Hz the lowest |Z| is ever further from Re
            f = np.geomspace(lo, 20000.0, 900)
            c = curve(_tank(f, r, l_h, c_f, r_core), f)
            assert TS.readout(*c) is None, (name, lo)
            out = TS.readout(*c, sd_cm2=132.0)
            assert out["found"] is False and "isn't a driver's resonance" in out["why"] and "never comes down to a resistance" in out["why"], (name, lo)
            out = TS.readout(*c, re=r)                                    # its DC resistance typed: the Qes gives it away
            assert out["found"] is False and "Qes" in out["why"] and "no driver's is under 0.05" in out["why"], (name, lo)
    # through the simulated jig and analyzer, with nothing typed: no ts, nothing on the summary, no Driver rows
    for part, rs in ((Tank(10e3, 250.0, 20.0, 500e-12, 200e3), 10e3), (Tank(10e3, 150.0, 10.0, 300e-12, 1e6), 10e3)):
        raw, s = jig_run(part, rs=rs)
        r = Z.analyse(raw, s)
        assert r["ts"] is None and "Qts" not in r["summary"]
        assert not any(row[0].startswith("Driver") for row in readings_rows("imp", r))


def test_an_added_mass_run_that_can_t_be_paired_says_why():
    with_mass = curve(driver_z(F, added_g=10.0), F)
    out = TS.readout(*with_mass, sd_cm2=220.0, mass_g=10.0, free=None)
    assert out["found"] and out["pairedWith"] is None and "No Impedance run before this one" in out["unpaired"] and "vas" not in out
    out = TS.readout(*with_mass, sd_cm2=220.0, mass_g=10.0, free={"id": "r0003", "fs": None})
    assert out["pairedWith"] is None and "r0003" in out["unpaired"] and "no resonance" in out["unpaired"]
    light = TS.readout(*curve(driver_z(F, added_g=0.1), F), sd_cm2=220.0, mass_g=0.1, free={"id": "r0003", "fs": 40.0})
    assert light["pairedWith"] is None and "too little" in light["unpaired"]


def jig_run(part, imp=None, rs=100.0):
    fake = FakeAnalyzer(jig=part)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="unbalanced")
    s = ST.defaults()
    s["session"].update(dut="jig", device="part", rs=rs)
    s["path"].update(mode="Unbalanced")
    s["imp"].update(imp or {})
    return Z.acquire(E.Ctx(qa, s)), s


def test_the_simulated_driver_on_the_jig_reads_back_and_a_resistor_reads_as_before():
    d = LoudspeakerDriver()
    raw, s = jig_run(d)
    r = Z.analyse(raw, s)
    t = r["ts"]
    assert t["fs"] == pytest.approx(d.fs, rel=0.02) and t["qms"] == pytest.approx(d.qms, rel=0.02)
    assert t["qes"] == pytest.approx(d.qes, rel=0.02) and t["qts"] == pytest.approx(d.qms * d.qes / (d.qms + d.qes), rel=0.02)
    assert "fs 42" in r["summary"] and "Qts 0.38" in r["summary"]
    s["imp"]["smooth"] = "3"                                    # the graph's smoothing: the readout reads its own fine curve
    assert Z.analyse(raw, s)["ts"]["qms"] == pytest.approx(t["qms"], rel=1e-3)
    rows = {row[0]: row[1] for row in readings_rows("imp", r)}
    assert rows["Driver: fs"].startswith("42 Hz, the |Z| peak") and rows["Driver: Qts"].startswith("0.38")
    assert "Driver: Vas" not in rows
    # with 10 g on the cone and Sd typed, paired by hand: Vas within 5 %
    raw2, s2 = jig_run(LoudspeakerDriver(added_g=10.0), {"mass": 10.0, "sd": d.sd_cm2})
    s2["_tsFree"] = {"id": "r0001", "fs": t["fs"]}
    t2 = Z.analyse(raw2, s2)["ts"]
    assert t2["vas"] == pytest.approx(d.vas_l(), rel=0.05) and t2["mms"] == pytest.approx(d.mms_g, rel=0.05)
    # the same run with no free-air run before it: the row says why, its reason in lower case after the colon
    s2["_tsFree"] = None
    rows = {row[0]: row[1] for row in readings_rows("imp", Z.analyse(raw2, s2))}
    assert rows["Driver: Mms, Cms and Vas"].startswith("not paired: no Impedance run before this one")
    # a resistor: nothing about a driver anywhere
    raw, s = jig_run(Jig(1000.0, r=8.0), rs=1000.0)
    r = Z.analyse(raw, s)
    assert r["ts"] is None and "fs" not in r["summary"] and not any(row[0].startswith("Driver") for row in readings_rows("imp", r))


def confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the driver tests")


def run_imp(c):
    j = c.wait_job(c.run("imp")["id"], 120)
    assert j["state"] == "done", j
    return j["runIds"][-1]


@pytest.fixture
def woofer(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Woofer")
    c.connect()
    c.patch_settings({"analyzer": {"demoDevice": "Loudspeaker driver", "settle": 0.1}})
    yield c
    c.shutdown()


def test_an_added_mass_run_after_a_refused_free_air_run_gives_that_run_s_reason(woofer):
    """loads-f08-b10-2: a free-air run refused for a typed Re (the nominal 8 Ω, above its lowest |Z|) has a resonance,
    plain at 42 Hz; an added-mass run after it said that run 'shows no resonance to pair with'. It gives that run's reason."""
    c = woofer
    d = LoudspeakerDriver()
    confirm(c)
    c.patch_settings({"imp": {"mass": 0.0, "re": 8.0}})
    free = run_imp(c)
    t = c.results("imp")["results"]["ts"]
    assert t["found"] is False and t["why"].startswith("DC resistance typed as 8 Ω is above"), t
    c.patch_settings({"imp": {"mass": 10.0, "re": 0.0, "sd": d.sd_cm2}})
    run_imp(c)
    res = c.results("imp")["results"]
    t = res["ts"]
    assert t["pairedWith"] is None and "no resonance" not in t["unpaired"], t["unpaired"]
    assert t["unpaired"].startswith(f"Run {free}, the free-air run before this one, gave no fs to pair with: "
                                    "DC resistance typed as 8 Ω is above") and t["unpaired"].endswith("never falls below its Re."), t["unpaired"]
    rows = {row[0]: row[1] for row in readings_rows("imp", res)}
    assert rows["Driver: Mms, Cms and Vas"].startswith(f"not paired: run {free}, the free-air run before this one, gave no fs"), rows
    # a free-air run whose readout found no resonance, nothing typed to refuse it by, still says so
    out = TS.readout(*curve(driver_z(F, added_g=10.0), F), mass_g=10.0, free={"id": "r0003", "fs": None, "why": None})
    assert "r0003" in out["unpaired"] and "shows no resonance to pair with" in out["unpaired"]


def test_the_demo_driver_pairs_an_added_mass_run_with_the_free_air_run_before_it(woofer):
    c = woofer
    s = c.get_settings()
    assert (s["session"]["dut"], s["session"]["rs"], s["path"]["mode"]) == ("jig", 100.0, "Unbalanced")
    d = LoudspeakerDriver()
    confirm(c)
    c.patch_settings({"imp": {"mass": 10.0, "sd": d.sd_cm2}})
    early = run_imp(c)                                           # a mass, and no free-air run before it
    t = c.results("imp")["results"]["ts"]
    assert t["pairedWith"] is None and "No Impedance run before this one" in t["unpaired"]
    assert t["fs"] == pytest.approx(LoudspeakerDriver(added_g=10.0).fs_with_mass(), rel=0.02)     # the simulation put the mass on
    c.patch_settings({"imp": {"mass": 0.0}})
    free = run_imp(c)
    t = c.results("imp")["results"]["ts"]
    assert t["fs"] == pytest.approx(d.fs, rel=0.02) and "massG" not in t and " with " not in TS.summary(t)
    c.patch_settings({"imp": {"mass": 10.0}})
    loaded = run_imp(c)
    res = c.results("imp")["results"]
    t = res["ts"]
    assert t["pairedWith"] == free and t["freeFs"] == pytest.approx(d.fs, rel=0.02)
    assert t["vas"] == pytest.approx(d.vas_l(), rel=0.05) and t["mms"] == pytest.approx(d.mms_g, rel=0.05)
    assert t["cms"] == pytest.approx(d.cms() * 1000, rel=0.05) and f"Vas {TS.W.sig(t['vas'])} litres" in res["summary"]
    rows = {row[0]: row[1] for row in readings_rows("imp", res)}
    assert rows["Driver: Vas"].startswith(TS.W.sig(t["vas"]) + " litres, ρc² × Sd² × Cms, with Sd 132 cm²")
    assert f"run {free}, free air" in rows["Driver: Mms"]
    # the pairing is worked out again with the run: the early one still has no free-air run before it; the kept mass
    # stays with its run whatever the page says now
    c.patch_settings({"imp": {"mass": 0.0}})
    assert c.run_results(early)["results"]["ts"]["pairedWith"] is None
    again = c.run_results(loaded)["results"]["ts"]
    assert again["pairedWith"] == free and again["massG"] == 10.0
    # the simulated jig has the resistor the Project page names
    c.patch_settings({"session": {"rs": 47.0}, "imp": {"mass": 0.0}})
    confirm(c)
    run_imp(c)
    assert c.results("imp")["results"]["ts"]["fs"] == pytest.approx(d.fs, rel=0.02)
    assert c.results("imp")["results"]["ts"]["qts"] == pytest.approx(d.qms * d.qes / (d.qms + d.qes), rel=0.02)


def test_changes_say_when_an_added_mass_run_s_free_air_pairing_moved_since_it_was_kept(woofer):
    """gate-b8-n7: the page pairs an added-mass run with the free-air run before it as the project stands now; when that
    is no longer the one its kept figures were worked out with, changes.imp.extras says so, as for the other inputs
    from outside the page's settings."""
    c = woofer
    d = LoudspeakerDriver()
    confirm(c)
    c.patch_settings({"imp": {"mass": 0.0, "sd": d.sd_cm2}})
    free = run_imp(c)
    c.patch_settings({"imp": {"mass": 10.0}})
    loaded = run_imp(c)
    assert c.all_changes()["imp"]["extras"] is False
    c.patch_settings({"imp": {"mass": 0.0}})
    run_imp(c)                                                   # a free-air run after it: not the one it pairs with
    c.open_run(loaded)
    assert c.all_changes()["imp"]["extras"] is False
    c.delete_run(free)                                           # the one it was paired with is gone
    c.open_run(loaded)
    assert c.all_changes()["imp"]["extras"] is True
    # (since 0.15.0 a run opens as measured, its kept pairing shown: analysed again it pairs as the project stands now)
    assert c.results("imp")["results"]["ts"]["pairedWith"] == free and c.results("imp")["analysis"] == "as measured"
    assert c.set_analysis("imp", "analysed again")["results"]["ts"]["pairedWith"] is None
    c.set_analysis("imp", "as measured")
    c.restore_run(free)
    c.open_run(loaded)
    assert c.all_changes()["imp"]["extras"] is (c.results("imp")["results"]["ts"]["pairedWith"] != free)


def test_the_driver_is_on_the_report_s_impedance_page_and_in_its_csv(woofer, monkeypatch):
    pytest.importorskip("matplotlib")
    from test_report import pages
    c = woofer
    confirm(c)
    c.patch_settings({"imp": {"sd": 132.0}})
    free = run_imp(c)
    c.patch_settings({"imp": {"mass": 10.0}})
    loaded = run_imp(c)
    res, got = pages(monkeypatch, c, "both", [free, loaded])
    words = " ".join(t[2] for texts, _ in got for t in texts)
    # (the driver's figures by the names its page gives them, since 0.20.0 the report's and the CSV's too)
    assert "Resonance, fs" in words and "Total Q, Qts" in words and "Equivalent volume, Vas" in words
    rows = list(csv.reader(open([f for f in res["files"] if f.endswith(f"{loaded}_imp.csv")][0], encoding="utf-8")))
    vas = next(r for r in rows if r and r[0] == "Equivalent volume, Vas")
    assert vas[1].split(" litres")[0].replace(".", "").isdigit()


def test_an_added_mass_run_s_q_rows_say_they_are_with_the_mass():
    from app.readings import _driver_rows
    free = TS.readout(*curve(driver_z(F), F))
    t = TS.readout(*curve(driver_z(F, added_g=10.0), F), sd_cm2=220.0, mass_g=10.0, free={"id": "r1", "fs": free["fs"]})
    rows = []
    _driver_rows(rows, t)
    q = {r[0]: r[1] for r in rows if r[0] in ("Driver: Qms", "Driver: Qes", "Driver: Qts")}
    assert len(q) == 3 and all("with the 10 g mass on the cone" in v and "the free-air run's" in v for v in q.values()), q
    assert t["qts"] > free["qts"] * 1.1                                  # the mass raises Qts: not the driver's own
    rows = []
    _driver_rows(rows, free)                                            # a free-air run's are the driver's own: no words added
    assert not any("mass" in r[1] for r in rows)


FA = np.geomspace(10.0 * 1.05, 23000.0 / 1.05, int(96 * math.log2(23000 / 10)))      # the app's own: 1/96 octave, 10 Hz - 23 kHz


def _res(f, r, f0, q):
    return r / (1 + 1j * q * (f / f0 - f0 / f))


def test_a_curve_with_several_resonances_is_a_system_not_a_driver():
    """A loudspeaker in a box or a two-way shows two resonances: no Driver figures from it (the highest peak was given as
    fs, a crossover's at 2.49 kHz among them); a driver in free air still reads."""
    from app import speaker as SPK
    systems = {"two-way": (SPK.simulated(FA, 8.0), "49.8 Hz", "1.78 kHz"),
               "vented": (5.6 + 2j * np.pi * FA * 0.5e-3 + _res(FA, 30.0, 24.0, 3.0) + _res(FA, 22.0, 68.0, 2.2), "23.7 Hz", "69.4 Hz"),
               "closed two-way": (6.0 + 2j * np.pi * FA * 0.05e-3 + _res(FA, 14.0, 70.0, 1.0) + _res(FA, 24.0, 2500.0, 1.2), "Hz", "2.49 kHz")}
    for name, (z, lo, hi) in systems.items():
        r = TS.find(*curve(z, FA))
        assert not r["found"] and not r["driver"], name
        assert lo in r["why"] and hi in r["why"] and "not a driver in free air" in r["why"], (name, r["why"])
        assert TS.readout(*curve(z, FA)) is None, name
        t = TS.readout(*curve(z, FA), re=5.0)
        assert t == {"found": False, "why": r["why"]}, name
    t = TS.readout(*curve(5.6 + 2j * np.pi * FA * 0.45e-3 + _res(FA, 56.0, 42.0, 4.2), FA))
    assert t["found"] and t["fs"] == pytest.approx(42.0, rel=0.01)


def test_a_typed_dc_resistance_the_curve_contradicts_is_refused():
    """A driver's |Z| never falls below its Re: a typed Re above the curve's lowest |Z| (the nominal 8 typed for a 5.6 Ω
    coil) is refused with the lowest |Z| named, not applied (Qts 49 % high); one at or just under it is used."""
    z = LoudspeakerDriver().z(FA)
    assert np.abs(z).min() == pytest.approx(5.627, abs=0.005)
    for re in (8.0, 7.0):
        t = TS.readout(*curve(z, FA), re=re)
        assert not t["found"] and "5.63 Ω at 468 Hz" in t["why"] and "never falls below its Re" in t["why"], t
    t = TS.readout(*curve(z, FA), re=5.6)
    assert t["found"] and t["reTyped"] and t["qts"] == pytest.approx(0.382, rel=0.02) and not t["checks"]
    # far under it: used, with a check that the reading looks low
    t = TS.readout(*curve(z, FA), re=4.0)
    assert t["found"] and any("well under the curve's lowest |Z|" in c["text"] for c in t["checks"])


def test_a_refused_run_s_driver_row_says_not_read_not_no_resonance():
    """A run refused for a typed Re the curve contradicts, or for a system's several resonances, has a resonance: its
    Driver row says the parameters weren't read, with the reason, never "no resonance in this range"; the reason's
    abbreviation keeps its capitals ("DC", not "dC"), and an ordinary first word is lowered after the colon."""
    from app.readings import _driver_rows
    z = LoudspeakerDriver().z(FA)
    sysz = 6.0 + 2j * np.pi * FA * 0.05e-3 + _res(FA, 14.0, 70.0, 1.0) + _res(FA, 24.0, 2500.0, 1.2)
    for zz, re, word in ((z, 8.0, "not read: DC resistance typed as 8 Ω"), (sysz, 6.0, "not read: the curve has resonances at")):
        rows = []
        _driver_rows(rows, TS.readout(*curve(zz, FA), re=re))
        assert len(rows) == 1 and rows[0][0] == "Driver", rows
        assert rows[0][1].startswith(word) and "no resonance in this range" not in rows[0][1], rows[0][1]


def test_a_large_voice_coil_inductance_is_said_to_move_the_qs_up():
    """The √r0 method departs as Le grows (f1 x f2 / fs² falls under 1, Qes and Qts read 5 to 10 % high): a check says
    so; with no inductance, none."""
    def le_check(**kw):
        t = TS.readout(*curve(driver_z(FA, **kw), FA))
        return t, [c for c in t["checks"] if "inductance" in c["text"]]
    for kw in (dict(re=5.6, le_h=5e-3, fs=28.0, qms=6.0, qes=0.40, mms_g=60.0),
               dict(re=3.4, le_h=4e-3, fs=35.0, qms=8.0, qes=0.9, mms_g=45.0)):
        t, c = le_check(**kw)
        assert len(c) == 1 and c[0]["level"] == "warn" and t["departure"] < 0.98, kw
        assert "Qes and Qts read high" in c[0]["text"]
        t, c = le_check(**dict(kw, le_h=0.0))
        assert not c and t["departure"] == pytest.approx(1.0, abs=0.002) and not t["checks"]


def _rate_run(rate, length, drv):
    fake = FakeAnalyzer(jig=drv, seed=1)
    qa = QA403(fake, relock_s=0, sample_rate=rate)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="unbalanced")
    s = ST.defaults()
    s["analyzer"]["rate"] = rate
    s["session"].update(dut="jig", device="part", rs=drv.rs)
    s["path"].update(mode="Unbalanced")
    s["imp"].update(len=length)
    return Z.analyse(Z.acquire(E.Ctx(qa, s)), s)


def test_a_sweep_too_coarse_for_a_narrow_resonance_says_so_or_withholds_the_qs():
    """A subwoofer (fs 20 Hz, Qms 12) read at 192 kHz: its peak spans too few of the sweep's frequency steps, so Qms and
    Zmax would read 15 to 25 % low. At length 131072 and 65536 they are not given and a check names a Length that reads
    them; at 48 kHz with 65536 they read, a little low, with a check; the default (48 kHz, 131072) reads them with none."""
    sub = lambda: LoudspeakerDriver(rs=100.0, re=3.4, le_h=1e-3, fs=20.0, qms=12.0, qes=0.5, mms_g=150.0)
    for length in (131072, 65536):
        r = _rate_run(192000, length, sub())
        t = r["ts"]
        assert t["found"] and t["fs"] == pytest.approx(20.0, rel=0.03)
        assert t["qms"] is None and t["qts"] is None and t["zmax"] is None and "not given" in t["how"]["qms"]
        c = [x["text"] for x in r["checks"] if "frequency steps" in x["text"]]
        assert len(c) == 1 and "not given" in c[0] and "at 48 kHz" in c[0], c
        assert "Qts" not in r["summary"] and "fs 19." in r["summary"]
        rows = {row[0]: row[1] for row in readings_rows("imp", r)}
        assert rows["Driver: Qms"].startswith("—, not given")
    r = _rate_run(48000, 65536, sub())
    c = [x["text"] for x in r["checks"] if "frequency steps" in x["text"]]
    assert len(c) == 1 and "Qms and Zmax read low" in c[0] and "Length of 131072 or more" in c[0], c
    assert r["ts"]["qms"] == pytest.approx(12.0, rel=0.05)
    r = _rate_run(48000, 131072, sub())
    assert not [x for x in r["checks"] if "frequency steps" in x["text"]] and r["ts"]["qms"] == pytest.approx(12.0, rel=0.01)
