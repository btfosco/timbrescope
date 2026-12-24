"""The analyzer's own harmonics are characterised at orders 2 to 20 of a 997 Hz tone, every one in the characterisation's
20 Hz to 20 kHz band [design 7.6]. A THD+N, SINAD or DSD THD+N whose band holds orders above 20 (a band-edge over
20.94 kHz, a tone under about 952 Hz, a SINAD band to half the rate) cannot have figures for them by design; they are
taken as [design 2.2] has the analyzer's harmonics beyond those read (far under the band's noise, not moving a THD+N
figure), and a note on the reading says so. An order inside 2 to 20 with no figure still leaves the analyzer's own not
known: the reading is never verified then. Simulated DAC and analyzer only."""
import math

import pytest

from dac import meas
from dac.capture import Characterisation
from dac.meas import aes17 as A
from dac.sim.dac import SimulatedDac

import tests.test_dac_aes17 as TA
from conftest import need_native
from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)
from conftest import run_native_dir  # noqa: E402


def _rows(top, skip=()):
    lv = {str(h): -160.0 for h in range(2, top + 1) if h not in skip}
    return {"L": dict(lv), "R": dict(lv)}


def _char(part, top, skip=()):
    rng, fs = part.capture.input_range, part.capture.fs
    rows = _rows(top, skip)
    return Characterisation(noise_dbv={f"{rng}|{fs}": {"L": -150.0, "R": -150.0}},
                            harmonics={f"{rng}|0": rows, f"{rng}|200": rows}).to_json()


@pytest.fixture(scope="module")
def t1_96k():
    """997 Hz at -1 dBFS from a 96 kHz DAC, captured at 192 kHz: a 24 kHz band-edge is the maker's to state at this
    rate [AES17 4.3], so the band holds orders 2 to 24 of the tone."""
    return TA._part("t1", TA._sine(96000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000)


def test_the_characterisation_defines_orders_2_to_20():
    assert A.CHAR_HARMONICS_MAX == 20


def test_thdn_with_a_24_khz_band_edge_is_verified_on_orders_2_to_20(t1_96k):
    res = meas.run("aes17.thdn", TA._inp({"t1": t1_96k}, analyzer=_char(t1_96k, 20), dac={"bandEdge": 24000.0}))
    for ch in "LR":
        r = res.reading("thdn", ch)
        assert r.standing.word == "verified", (ch, r.standing)
        assert r.named == "AES17 6.3.1" and r.departures == (), (r.named, r.departures)
        assert any("21 to 24" in n and "not characterised" in n and "2.2" in n for n in r.notes), r.notes
        rb = res.reading("thdnRemovedBins", ch)
        assert rb.standing.word == "verified", rb.standing
        assert any("21 to 24" in n for n in rb.notes), rb.notes


def test_an_order_inside_2_to_20_with_no_figure_still_leaves_thdn_not_judged(t1_96k):
    """The earlier rule stands: an analyzer harmonic the characterisation defines, missing, may cancel the DAC's."""
    res = meas.run("aes17.thdn", TA._inp({"t1": t1_96k}, analyzer=_char(t1_96k, 20, skip=(13,)),
                                         dac={"bandEdge": 24000.0}))
    for ch in "LR":
        r = res.reading("thdn", ch)
        assert r.standing.word == "not judged", r.standing
        assert r.named.startswith("by the method of"), r.named


def test_a_20_hz_tone_needs_figures_only_for_orders_2_to_20():
    """The 6.3.2 sweep's 20 Hz point: orders to 1000 lie in a 20 kHz band; 21 and above are taken as negligible."""
    part = TA._part("f:20:-1", TA._sine(48000, level=-1.0, freq=20.0), SimulatedDac(filter="sharp", noise_v=2e-6),
                    fs=192000)
    ctx = A._Ctx(TA._inp({"f:20:-1": part}, analyzer=_char(part, 20)))
    t = A._thdn(ctx, part, "L")
    assert max(t["ownHarmonics"]) > 900
    assert A._own_harm_known(ctx, part, "L", t)
    ctx_gap = A._Ctx(TA._inp({"f:20:-1": part}, analyzer=_char(part, 20, skip=(7,))))
    assert not A._own_harm_known(ctx_gap, part, "L", A._thdn(ctx_gap, part, "L"))


# ---------------------------------------------------------------------------------------------------------------------
# SINAD and ENOB [design 10.2 X2]: the band runs to half the DAC's rate, so orders above 20 always lie in it
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def x2_part():
    import tests.test_dac_beyond_spectra as TB
    return TB, TB._part("t1", TB._sig("sine", bits=24, freq=997.0, level=-1.0), SimulatedDac(noise_v=2e-5),
                        noise_dbv=-150.0)


def _x2_char(part, noise_dbv, top, skip=()):
    rng, fs = part.capture.input_range, part.capture.fs
    rows = _rows(top, skip)
    return Characterisation(noise_dbv={f"{rng}|{fs}": {"L": noise_dbv, "R": noise_dbv}},
                            harmonics={f"{rng}|0": rows, f"{rng}|200": rows}).to_json()


def test_sinad_is_verified_with_orders_2_to_20_known(x2_part):
    TB, part = x2_part
    assert part.spec.rate / 2.0 > 21 * 997.0
    res = meas.run("spectra.x2_figures", TB._inp({"t1": part}, analyzer=_x2_char(part, -150.0, 20)))
    for ch in "LR":
        r = TB._get(res, "sinad", ch)
        assert r.standing.word == "verified", (ch, r.standing)
        assert any("not characterised" in n and "21 to" in n for n in r.notes), r.notes
        assert TB._get(res, "enob", ch).standing.word == "verified"


def test_sinad_with_an_order_inside_2_to_20_missing_is_still_not_judged(x2_part):
    TB, part = x2_part
    res = meas.run("spectra.x2_figures", TB._inp({"t1": part}, analyzer=_x2_char(part, -150.0, 20, skip=(5,))))
    for ch in "LR":
        r = TB._get(res, "sinad", ch)
        assert r.standing.word == "not judged" and r.bound is None, r.standing
        assert "5" in r.standing.text


# ---------------------------------------------------------------------------------------------------------------------
# DSD THD+N [design 10.3 S3]
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def dsd_t1(tmp_path_factory):
    import dac.native as N
    import tests.test_dac_dsd_meas as TD
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
    except BaseException:
        mp.undo()
        raise
    part = TD.Player(TD._dac(), noise_dbv=-140.0).part("dsd:t0", TD._dsd("sine", 0.0, 1000.0))
    yield part, TD
    N.reset()
    mp.undo()


def test_dsd_thdn_with_a_24_khz_band_edge_needs_orders_2_to_20_only(dsd_t1):
    from dac.meas import dsd as D
    from dac.model import MeasInput
    part, TD = dsd_t1
    rng = part.capture.input_range

    def inp(rows):
        char = Characterisation(noise_dbv={f"{rng}|{part.capture.fs}": {"L": -150.0, "R": -150.0}},
                                harmonics={f"{rng}|0": rows, f"{rng}|200": rows}).to_json()
        return MeasInput(parts={"dsd:t0": part}, analyzer=char,
                         settings={"dac": {"bandEdge": 24000.0, "notchQ": 3.0}, "mainsHz": 50.0,
                                             "path": {"extL": 0.0, "extR": 0.0}})

    full = inp(_rows(20))
    t = D._thdn(full, part, "L")
    assert t["edge"] >= 21 * float(t["f0"])
    assert t["analyzerHarmKnown"] is True
    r = D._thdn_reading(full, part, "L", "thdn", "THD+N")[0]
    assert any("not characterised" in n and "21" in n for n in r.notes), r.notes
    assert D._thdn(inp(_rows(20, skip=(9,))), part, "L")["analyzerHarmKnown"] is False
