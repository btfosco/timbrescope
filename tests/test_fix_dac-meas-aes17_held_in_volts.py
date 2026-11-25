"""THD+N at -70 and -80 dB re L1 [AES17 6.3.3, 6.3.4] on the lowest range, further under than the furthest distance
the analyzer's loopback harmonics were read at.

[design 2.2]: on the 0 dBV range the input's low-level term is fixed at about 140 to 150 dB under the range's full
scale, whatever the tone's level, far under the band's noise. A harmonic read at the furthest distance holds that term
and whatever still falls with level, so held at the same level in volts further under (its dBc rising dB for dB as the
tone falls) it errs on the large side: the reading is judged against it, and a note says so. Nearer the range, a missing
order still leaves the analyzer's own not known; and only the lowest range is held so. Simulated DAC and analyzer only.
"""
import pytest

import tests.test_dac_aes17 as TA
from dac import meas
from dac.capture import Characterisation, _num_key
from dac.meas import aes17 as A
from dac.sim.dac import SimulatedDac
from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)

UNDERS = (0.5, 2.0, 8.0, 14.0, 20.0, 26.0, 32.0, 38.0, 44.0, 50.0, 56.0)   # app.characterise's grid on the lowest range
FIXED_DBV = -141.0      # each order's level in volts, the same at every distance [design 2.2]


def _char(rng, fs, skip=(), unders=UNDERS):
    harm = {}
    for u in unders:
        row = {str(h): FIXED_DBV + u for h in range(2, A.CHAR_HARMONICS_MAX + 1) if h not in skip}
        harm[f"{rng}|{_num_key(u)}"] = {"L": dict(row), "R": dict(row)}
    return Characterisation(noise_dbv={f"{rng}|{fs}": {"L": -116.0, "R": -116.0}}, harmonics=harm).to_json()


def _part(rng, level=-80.0):
    # a 2 V DAC with a dynamic range of 105 dB: its noise about -99 dBV in 20 Hz to 20 kHz
    dac = SimulatedDac(filter="sharp", noise_v=11.2e-6)
    return TA._part(f"lvl:{int(level)}", TA._sine(48000, level=level), dac, fs=192000, rng=rng, noise_dbv=-116.0)


@pytest.fixture(scope="module")
def low80():
    return _part(0, -80.0)


def _run(part, char):
    return meas.run("aes17.thdn_vs_level", TA._inp({part.name: part}, l2=2.0, analyzer=char))


def test_the_minus_80_step_on_the_lowest_range_is_judged_on_its_noise(low80):
    res = _run(low80, _char(0, low80.capture.fs))
    for ch in "LR":
        for key in ("thdnLevel:-80", "thdnOutput:-80", "thdnLevelDbv:-80"):
            r = res.reading(key, ch)
            assert not r.is_dash, (key, ch, r.reason)
            assert r.standing.word == "verified", (key, ch, r.standing)
            assert r.bound is None, (key, ch, r.bound)
            assert any("in volts" in n and "56 dB" in n and "2.2" in n for n in r.notes), (key, r.notes)
        # no 5.2.11 departure where the analyzer is shown three times better
        r = res.reading("thdnLevel:-80", ch)
        assert not any(d.startswith("AES17 5.2.11") for d in r.departures), r.departures


def test_the_held_figure_rises_dB_for_dB_as_the_tone_falls(low80):
    ctx = A._Ctx(TA._inp({low80.name: low80}, analyzer=_char(0, low80.capture.fs)))
    t = A._thdn(ctx, low80, "L")
    u = float(low80.capture.input_range) - t["toneDbv"]
    assert u > 70.0
    d = ctx.own_harm_dbc(low80, "L", 3, t["toneDbv"], t["f0"])
    assert d == pytest.approx(FIXED_DBV + u, abs=1e-6)
    assert ctx.loopback_dbc(low80, "L", 3, t["toneDbv"], t["f0"]) is None     # the harmonic readings' rule unchanged


def test_a_missing_order_still_leaves_the_analyzer_not_known(low80):
    """The earlier rule stands: an order of 2 to 20 with no figure at any distance may cancel the DAC's."""
    res = _run(low80, _char(0, low80.capture.fs, skip=(13,)))
    for ch in "LR":
        r = res.reading("thdnLevel:-80", ch)
        assert r.standing.word != "verified", r.standing
        assert r.named.startswith("by the method of"), r.named


def test_only_the_lowest_range_is_held_so():
    part = _part(6, -80.0)
    res = _run(part, _char(6, part.capture.fs))
    for ch in "LR":
        r = res.reading("thdnLevel:-80", ch)
        assert r.standing.word != "verified", r.standing
        assert not any("in volts" in n for n in r.notes), r.notes


def test_nearer_the_range_nothing_is_held_in_volts(low80):
    """A tone inside the distances read is interpolated as before; no note of a held figure."""
    part = _part(0, -40.0)
    res = _run(part, _char(0, part.capture.fs))
    for ch in "LR":
        r = res.reading("thdnLevel:-40", ch)
        assert r.standing.word == "verified", r.standing
        assert not any("in volts" in n for n in r.notes), r.notes
