"""Impedance through a series resistor, against simulated parts, and the jig's rules in the controller."""
import numpy as np
import pytest

from app import engine as E
from app import imp as Z
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import QA403
from qa403.dut import Jig
from qa403.fake import FakeAnalyzer


def measure(jig, part="part"):
    fake = FakeAnalyzer(jig=jig)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="unbalanced")
    s = ST.defaults()
    s["session"].update(dut="jig", device=part, rs=jig.rs)
    s["path"].update(mode="Unbalanced")
    return Z.analyse(Z.acquire(E.Ctx(qa, s)), s)


@pytest.mark.parametrize("jig", [Jig(1000.0, r=6.0, l_h=0.5e-3), Jig(1000.0, c_f=1e-6), Jig(10000.0, r=200.0, l_h=5.0)])
def test_parts_read_back(jig):
    r = measure(jig)
    f = np.array(r["graph"]["f"])
    mag = np.array(r["graph"]["mag"])
    keep = (np.abs(np.log10(np.abs(jig.z(f)) / jig.rs)) < 2)          # where the resistor suits the part
    assert np.max(np.abs(mag[keep] - np.abs(jig.z(f[keep]))) / np.abs(jig.z(f[keep]))) < 0.01


def test_series_equivalents_at_1k():
    a = measure(Jig(1000.0, c_f=1e-6))["channels"]["Z"]["at1k"]
    assert a["cF"] == pytest.approx(1e-6, rel=0.01) and a["lH"] is None
    a = measure(Jig(1000.0, r=6.0, l_h=0.5e-3))["channels"]["Z"]["at1k"]
    assert a["lH"] == pytest.approx(0.5e-3, rel=0.01) and a["r"] == pytest.approx(6.0, abs=0.1)


def test_the_jig_rules(tmp_path):
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False, fake_factory=lambda: FakeAnalyzer(jig=Jig(1000.0, r=8.0), realtime=False))
    ctl.new_project("Jig")
    try:
        ctl.connect()
        ctl.patch_settings({"session": {"dut": "jig", "device": "8 ohm resistor", "rs": 1000}, "imp": {"len": 65536}})
        info = ctl.hookup_info()
        assert "1000 ohm series resistor" in info["checks"][1]
        ctl.confirm_hookup([True] * len(info["checks"]), by="test")
        with pytest.raises(ApiError) as e:
            ctl.run("imp")
        assert e.value.code == "imp_setup"                                   # balanced wiring: refused
        ctl.patch_settings({"path": {"mode": "Unbalanced"}})
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
        with pytest.raises(ApiError) as e:
            ctl.run("thd")
        assert e.value.code == "jig_connected"
        job = ctl.wait_job(ctl.run("imp")["id"], 60)
        assert job["state"] == "done", job
        assert ctl.results("imp")["results"]["channels"]["Z"]["z1k"] == pytest.approx(8.0, rel=0.01)
    finally:
        ctl.shutdown()


def sweep(jig, part="part", seed=1, **imp):
    """measure(), with the run's own seed and the Impedance page's settings (start, stop, smooth ...)."""
    fake = FakeAnalyzer(jig=jig, seed=seed)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="unbalanced")
    s = ST.defaults()
    s["session"].update(dut="jig", device=part, rs=jig.rs)
    s["path"].update(mode="Unbalanced")
    if imp:
        s = ST.validate_patch(s, {"imp": imp})
    return Z.analyse(Z.acquire(E.Ctx(qa, s)), s)


@pytest.mark.parametrize("jig, start, stop", [(Jig(100.0, r=6.0, l_h=1e-3), 10.0, 500.0), (Jig(100.0, r=6.0, l_h=1e-3), 2000.0, 20000.0),
                                              (Jig(1000.0, c_f=1e-6), 10.0, 300.0)])
def test_a_sweep_that_never_reaches_1k_reads_nothing_there(jig, start, stop):
    # the curve's end value was read as the one at 1 kHz, and its reactance turned into L or C at 1 kHz: a 1 mH coil swept
    # to 482 Hz read "6.721 Ω at 1 kHz, 482 µH"
    r = sweep(jig, start=start, stop=stop)
    Zc = r["channels"]["Z"]
    assert Zc["z1k"] is None and Zc["phase1k"] is None and Zc["at1k"] is None
    head = r["summary"].split(" · ")[0]
    assert "at 1 kHz" not in head and "1 kHz not in it" in head and "H" not in head.replace("Hz", "") and "F" not in head


def test_a_sweep_through_1k_still_reads_there():
    Zc = sweep(Jig(100.0, r=6.0, l_h=1e-3), start=10.0, stop=20000.0)["channels"]["Z"]
    assert Zc["z1k"] == pytest.approx(abs(6 + 2j * np.pi * 1000 * 1e-3), rel=0.01)
    assert Zc["at1k"]["lH"] == pytest.approx(1e-3, rel=0.01) and Zc["at1k"]["cF"] is None


@pytest.mark.parametrize("rs, part", [(100.0, 8.0), (1000.0, 8.0), (1000.0, 47000.0), (10000.0, 47000.0)])
def test_a_resistor_s_reactance_noise_is_named_neither_l_nor_c(rs, part):
    # a plain resistor's reactance is its noise, and was named an L or a C by its sign in 11 runs of 12 ("8 Ω at 1 kHz,
    # 18.1 F"); under the gate (0.1 % two-sided, with margin) no seed names one, and the bound is given instead
    from app.readings import readings_rows
    for seed in range(1, 13):
        r = sweep(Jig(rs, r=part), "resistor", seed=seed)
        a = r["channels"]["Z"]["at1k"]
        assert a["lH"] is None and a["cF"] is None, (seed, a)
        assert a["xBoundOhm"] and a["xBoundOhm"] < part * 1e-4
        assert "no reactance measurable (|X| < " in r["summary"].split(" · ")[0]
        assert ["  and L or C", f"none measurable (|X| < {Z.W.ohms(a['xBoundOhm'])})", ""] in readings_rows("imp", r)


@pytest.mark.parametrize("stop", [1000.0, 1030.0])
def test_a_sweep_stopping_at_1k_still_names_the_coil(stop):
    """loads-f06-b10-1: a sweep stopping at or just past 1 kHz reads 1 kHz at the curve's end, so the fit's points lay on
    one side only, fewer than 8 within a twelfth of an octave: no L, no C, no bound and no reason, where a sweep to 1010 Hz
    named 1 mH. The fit reaches further in on that side, to the same width in all."""
    r = sweep(Jig(100.0, r=6.0, l_h=1e-3), start=10.0, stop=stop)
    a = r["channels"]["Z"]["at1k"]
    assert a["lH"] == pytest.approx(1e-3, rel=0.02) and a["cF"] is None and a.get("xWhy") is None, a
    assert r["summary"].split(" · ")[0].endswith(", 1 mH"), r["summary"]


def test_a_sweep_too_short_near_1k_to_fit_the_reactance_says_so():
    """A sweep from 960 Hz to 1.1 kHz reads 1 kHz with too few points to fit its reactance: no L, no C and no bound, and
    it said nothing of why (a bare dash in the row and the tile)."""
    from app.readings import readings_rows
    r = sweep(Jig(100.0, r=6.0, l_h=1e-3), start=960.0, stop=1100.0)
    a = r["channels"]["Z"]["at1k"]
    assert a["lH"] is None and a["cF"] is None and a["xBoundOhm"] is None and a["xWhy"] == "too few points near 1 kHz", a
    assert "no reactance read (too few points near 1 kHz: a wider sweep reads it)" in r["summary"].split(" · ")[0]
    assert ["  and L or C", "not read (too few points near 1 kHz)", ""] in readings_rows("imp", r)


def test_a_coil_and_a_capacitor_are_still_named():
    a = sweep(Jig(100.0, r=6.0, l_h=1e-3))["channels"]["Z"]["at1k"]
    assert a["lH"] == pytest.approx(1e-3, rel=0.01) and a["cF"] is None and a["xBoundOhm"] is None
    a = sweep(Jig(1000.0, c_f=1e-6))["channels"]["Z"]["at1k"]
    assert a["cF"] == pytest.approx(1e-6, rel=0.01) and a["lH"] is None


class TankJig(Jig):
    """A resistance in series with a parallel resonance (rp, L, C), as a tweeter's or a crossover's: a reactance that is
    not a series L and C."""

    def __init__(self, rs, re, rp, f0, q):
        super().__init__(rs)
        self.re, self.rp = re, rp
        self.lp = rp / (2 * np.pi * f0 * q)
        self.cp = 1 / ((2 * np.pi * f0) ** 2 * self.lp)

    def z(self, f):
        w = 2j * np.pi * np.where(np.asarray(f, dtype=float) > 0, np.asarray(f, dtype=float), 1e-3)
        return self.re + 1 / (1 / self.rp + 1 / (w * self.lp) + w * self.cp)


@pytest.mark.parametrize("re, rp, f0, q", [(4.0, 20.0, 1100.0, 0.5), (4.0, 20.0, 1200.0, 2.0), (4.0, 20.0, 800.0, 2.0), (5.0, 30.0, 1300.0, 4.0)])
def test_a_resonance_near_1k_reads_its_own_l_or_c(re, rp, f0, q):
    # X = a w + b / w over a third of an octave was biased for a resonance near 1 kHz, and the bias didn't show in its
    # error: 1.52 mH read "1.1 mH", 1.84 mH "1.74 mH", 16 µF "20 µF"; the figures kept must hold the true value
    jig = TankJig(10.0, re, rp, f0, q)
    x = float(jig.z(np.array([1000.0]))[0].imag)
    a = sweep(jig)["channels"]["Z"]["at1k"]
    assert a["x"] == pytest.approx(x, rel=0.005)
    named, true = (a["lH"], x / (2 * np.pi * 1000)) if x > 0 else (a["cF"], -1 / (2 * np.pi * 1000 * x))
    assert named is not None
    figs = len(f"{named:.3e}".split("e")[0].replace(".", "").rstrip("0")) or 1
    assert named == pytest.approx(float(f"{true:.{figs}g}"), rel=1e-9), (named, true)


@pytest.mark.parametrize("f0, q, stop", [(950.0, 10, 1000.0), (950.0, 10, 1030.0), (1050.0, 15, 1000.0), (1050.0, 15, 1030.0)])
def test_a_resonance_near_a_sweep_s_end_at_1k_reads_its_own_l_or_c(f0, q, stop):
    """loads-f10-b11-1: a sweep stopping at 1000-1030 Hz reads 1 kHz at the graph curve's end, which lay 1/64 octave past
    the finest curve's last point; the quadratic, fitted to one side and carried past its points, named a Q 10 tank's
    10.8 µF "6.4 µF" (6.5 standard errors off) and a Q 15 tank's 2.11 mH "2.08 mH". The fit is read among its points,
    a cubic at a span's end, and what it names holds the true value to the figures it keeps."""
    jig = TankJig(10.0, 5.0, 30.0, f0, q)
    r = sweep(jig, start=10.0, stop=stop)
    f1k = E._read_hz(np.array(r["graph"]["f"], dtype=float), 1000.0)
    assert f1k is not None and f1k < 1000.0                                  # read at the curve's end
    x = float(jig.z(np.array([f1k]))[0].imag)
    a = r["channels"]["Z"]["at1k"]
    named, true = (a["lH"], x / (2 * np.pi * f1k)) if x > 0 else (a["cF"], -1 / (2 * np.pi * f1k * x))
    if named is not None:
        figs = len(f"{named:.3e}".split("e")[0].replace(".", "").rstrip("0")) or 1
        assert named == pytest.approx(float(f"{true:.{figs}g}"), rel=1e-9), (named, true)
    else:
        assert a["xBoundOhm"] is not None or a.get("xWhy"), a
    # never read past the points: a fit asked for beyond them gives nothing
    ff = np.geomspace(800.0, 990.0, 40)
    assert Z._local_fit(ff, 1e-3 * ff, 1000.0) is None and Z._local_fit(ff, 1e-3 * ff, 990.0) is not None


@pytest.mark.parametrize("f0, q, start", [(1050.0, 15, 980.0), (1050.0, 15, 970.0), (1030.0, 30, 980.0), (1060.0, 20, 980.0),
                                         (1080.0, 15, 980.0)])
def test_a_resonance_near_a_sweep_s_start_at_1k_names_nothing_it_cant_hold(f0, q, start):
    """loads-f12-b12-1: a sweep starting at 970-980 Hz reads 1 kHz at the graph curve's first band, 1/64 octave over the
    finest curve's first point, and the span is cut at its low end. Through a resonance just above, the cubic and the
    quadratic were both 2.2 ohm off, a tenth of an ohm apart, and the error, the cubic's and that distance, let '400 µH'
    be named for 756 µH (4.1 standard errors off). The error takes in how far the cubic misses the points nearest 1 kHz:
    what is named holds the truth, and where nothing is, the bound does."""
    jig = TankJig(10.0, 5.0, 30.0, f0, q)
    r = sweep(jig, start=start, stop=20000.0)
    f1k = E._read_hz(np.array(r["graph"]["f"], dtype=float), 1000.0)
    assert f1k is not None and f1k > 1000.0                                  # read at the curve's start
    x = float(jig.z(np.array([f1k]))[0].imag)
    a = r["channels"]["Z"]["at1k"]
    named, true = (a["lH"], x / (2 * np.pi * f1k)) if x > 0 else (a["cF"], -1 / (2 * np.pi * f1k * x))
    if named is not None:
        assert abs(named / true - 1) < 0.15, (named, true, a)
    else:
        assert a["lH"] is None and a["cF"] is None and a["xBoundOhm"] is not None and a["xBoundOhm"] >= abs(x), (a, x)


def test_l_or_c_keeps_only_the_figures_the_reading_holds():
    # three at most, fewer where the last one's step would be finer than a tenth of the 95 % half-width
    assert Z._figures(1.234e-3, 1e-4) == 3
    assert Z._figures(1.234e-3, 0.02) == 3                     # a step of 0.8 % against a tenth of 2 %
    assert Z._figures(1.234e-3, 0.2) == 2                      # 0.8 % is finer than a tenth of 20 %
    assert Z._figures(1.234e-3, 0.9) == 1
    a = Z.equivalent(complex(8, 0.0063), 1000.0, (0.0063, 0.0005))  # 1.0 µH within 16 %: two figures
    assert a["lH"] == 1e-6 and a["cF"] is None
    a = Z.equivalent(complex(8, 0.0063), 1000.0, (0.0063, 0.002))   # within 4 sigma: none, and the bound is |x| + 4 sigma
    assert a["lH"] is None and a["xBoundOhm"] == 0.0143


def test_the_bound_on_an_unnamed_reactance_holds_the_true_one():
    # the bound was the gate, 4 sigma, which a reactance a few sigma out lies above whenever its run falls under the gate:
    # 8 ohm with 3.2 nH (0.0201 mohm at 1 kHz) read "no reactance measurable (|X| < 0.0156 mohm)", and with 9 nH (0.0565
    # mohm) 4 runs in 24 gave a bound below it; |x| + 4 sigma holds it
    jig = Jig(100.0, r=8.0, l_h=9e-9)
    x = float(jig.z(np.array([1000.0]))[0].imag)
    gated = 0
    for seed in range(1, 25):
        a = sweep(jig, "resistor", seed=seed)["channels"]["Z"]["at1k"]
        if a["lH"] is None:
            gated += 1
            assert a["xBoundOhm"] >= x, (seed, a)
    assert gated


def test_r_at_1k_prints_only_the_figures_it_holds():
    # a capacitor's series R is its noise (about 1e-4 ohm), and the row padded it to four figures, "-0.0007500 Ω": a
    # step a hundred times finer than a tenth of its 95 % half-width; a resistor's R keeps its four
    from app.readings import readings_rows
    for seed in range(1, 5):
        r = sweep(Jig(1000.0, c_f=1e-6), "capacitor", seed=seed)
        row = next(x for x in readings_rows("imp", r) if x[0] == "  as R")[1]
        digits = row.split()[0].lstrip("-").replace(".", "").lstrip("0")
        assert r["channels"]["Z"]["at1k"]["rFigures"] <= 2 and len(digits) <= 2, (seed, row)
    r = sweep(Jig(100.0, r=6.0, l_h=1e-3), "coil")
    assert r["channels"]["Z"]["at1k"]["rFigures"] == 4
    assert next(x for x in readings_rows("imp", r) if x[0] == "  as R")[1].startswith(("5.99", "6.00"))


def test_l_and_c_print_with_the_prefix_settled_after_rounding():
    # imp.si rounded 0.9998 µF to "1e+03 nF"; the rows printed "2e+04 mH" for a 20 H choke and "4.7e-05 µF" for 47 pF
    from app import words as W
    assert W.si(9.998e-07, "F") == "1 µF" and W.si(0.9996, "H") == "1 H" and W.si(9.996e-10, "F") == "1 nF"
    assert Z.si(0.00099951, "H") == "1 mH" and W.si(47e-12, "F") == "47 pF" and W.si(20.0, "H") == "20 H"


@pytest.mark.parametrize("jig, row, want", [(Jig(10000.0, r=200.0, l_h=20.0), "  and L", "20 H"), (Jig(10000.0, c_f=47e-12), "  and C", "47 pF")])
def test_impedance_rows_and_checks_hold_no_exponent(jig, row, want):
    import re
    from app.readings import readings_rows
    r = sweep(jig)
    rows = readings_rows("imp", r)
    assert [row, want, ""] in rows
    text = " ".join(" ".join(map(str, x)) for x in rows) + " " + " ".join(c["text"] for c in r["checks"]) + " " + r["summary"]
    assert not re.search(r"\de[+-]\d", text), text
    assert any("far from the 10 kΩ resistor" in c["text"] for c in r["checks"])
