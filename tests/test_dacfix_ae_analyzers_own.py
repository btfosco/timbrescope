"""The analyzer's own figures between and beyond the distances they were characterised at [design 2.2, 7.6].

- An order with no figure at a distance inside the distances characterised is not known there: only a tone further under
  the lowest range than any distance characterised takes the furthest figure, held at its level in volts.
- Between two distances the larger of the two figures is taken, never a figure read off a line between them: how the
  analyzer's harmonics go in between was not measured."""
import pytest

from dac import meas
from dac.capture import Characterisation
from tests.test_dac_aes17 import _inp, _native_dir, _part, _sine  # noqa: F401
from tests.test_dac_aes17 import SimulatedDac

H = range(2, 21)


def _char(rows, noise=-116.0):
    """rows: {distance under the 0 dBV range: {order: dBc}}."""
    return Characterisation(noise_dbv={"0|192000": {"L": noise, "R": noise}},
                            harmonics={f"0|{u}": {c: {str(h): v for h, v in row.items()} for c in "LR"}
                                       for u, row in rows.items()})


@pytest.fixture(scope="module")
def low50():
    """50 dB under full scale of a 2 V DAC: 44 dB under the 0 dBV range."""
    return _part("lvl:-50", _sine(level=-50.0), SimulatedDac(filter="sharp", noise_v=11.2e-6), fs=192000, rng=0)


def _standing(part, char):
    res = meas.run("aes17.thdn_vs_level", _inp({part.name: part}, l2=2.0, analyzer=char.to_json()))
    return res.reading("thdnLevel:-50", "L")


def test_an_order_missing_inside_the_distances_characterised_is_not_known(low50):
    whole = {u: {h: -110.0 for h in H} for u in (20, 38, 50, 56)}
    r = _standing(low50, _char(whole))
    assert r.standing.word == "verified", r.standing
    part = {u: {h: v for h, v in row.items() if u <= 38 or h != 13} for u, row in whole.items()}
    r = _standing(low50, _char(part))
    assert r.standing.word == "not judged", r.standing
    assert not any("in volts" in n for n in r.notes), r.notes


def test_between_two_distances_the_larger_figure_is_taken_and_said():
    ch = _char({2: {2: -125.0, 3: -118.0}, 8: {2: -119.0, 3: -122.0}})
    for u in (2.5, 5.0, 7.5):
        assert ch.loopback_harmonic(0, u, 3, "L") == -118.0, u
        assert ch.loopback_harmonic(0, u, 2, "L") == -119.0, u
    lb = ch.loopback(0, 5.0, 3, "L")
    assert "larger" in lb["words"] and "2 dB" in lb["words"] and "8 dB" in lb["words"], lb["words"]
    assert lb["heldFromDb"] is None and not lb["heldNearerTop"]
    at = ch.loopback(0, 2.0, 3, "L")
    assert at["dbc"] == -118.0 and at["words"] == ""


def test_the_other_figures_by_distance_are_taken_alike():
    ch = Characterisation(low_freq={"0|2|50": {"L": -114.0}, "0|12|50": {"L": -123.0}},
                          imd_baseline={"0|2": {"L": {"82": -115.0}}, "0|12": {"L": {"82": -130.0}}})
    assert ch.low_freq_h2(0, 7.0, 50.0, "L")["dbc"] == -114.0
    assert ch.imd_baseline_dbc(0, 7.0, 82, "L")["dbc"] == -115.0


def test_a_harmonic_between_two_distances_says_which_figure_it_is_judged_against():
    part = _part("t1", _sine(level=-10.0), SimulatedDac(filter="sharp", noise_v=1e-6, a3=1e-3), fs=192000, rng=0)
    char = _char({2: {h: -120.0 for h in H}, 8: {h: -126.0 for h in H}})           # the tone is 4 dB under
    r = meas.run("aes17.thdn", _inp({"t1": part}, l2=2.0, analyzer=char.to_json())).reading("h3", "L")
    assert r.standing.own_db == pytest.approx(-120.0), r.standing
    assert any("larger" in n and "8 dB" in n for n in r.notes), r.notes
