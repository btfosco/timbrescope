"""A bound printed in a sentence is rounded outward as the reading's cell is (dac.text.bound) [design 11.2; design
errata E20], so the two never disagree: an upper bound up, a lower bound down. Each case takes a bound whose nearest
rounding would not hold it (-120.6 reads "-121" to the nearest, which is under the bound). Simulated DAC and analyzer
only."""
import math

import pytest

from conftest import need_native

from dac import text as W
from dac.meas import aes17 as A17

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)
from conftest import run_native_dir  # noqa: E402


def _sum(*dbs):
    return 20.0 * math.log10(sum(10.0 ** (d / 20.0) for d in dbs))


def _own_for_sum(floor_db, target):
    return 20.0 * math.log10(10.0 ** (target / 20.0) - 10.0 ** (floor_db / 20.0))


def test_noise_floor_bound_sentence_agrees_with_its_cell():
    floor_db, target = -126.0, -120.6
    own = _own_for_sum(floor_db, target)
    r = A17.under_noise_bound("h3", "Harmonic 3", "L", 10.0 ** (floor_db / 20.0), own, ())
    assert r.bound == "<" and r.value == pytest.approx(target, abs=1e-9)
    near, out = W.num(r.value, "dBc"), W.num(r.value, "dBc", toward=W.UP)
    assert near != out                                   # the case is one where nearest rounding would not hold
    assert r.words() == "< " + out
    assert f"below {out}" in r.standing.text, r.standing.text
    assert f"below {near}" not in r.standing.text


def test_unseen_stream_bound_in_the_noise_sentence_is_rounded_up():
    # the stream's own known only as under its floor: "under X" is an upper bound, rounded up as its cell is
    floor = 10.0 ** (-121.0 / 20.0)
    r = A17.under_noise_bound("h3", "Harmonic 3", "L", floor, -130.0, (), signal_dbc=-105.6, signal_seen=False)
    assert f"under {W.num(-105.6, 'dBc', toward=W.UP)}" in r.standing.text, r.standing.text


def test_sinad_lower_bound_sentence_agrees_with_its_cell():
    import importlib
    T = importlib.import_module("tests.test_fix_dac-meas-spectra_sinad_standing")
    from dac import meas
    from dac.sim.dac import SimulatedDac
    TB = T.TB
    part = T._t1(SimulatedDac(a3=3e-5), -150.0)
    raw = TB._get(meas.run("spectra.x2_figures", TB._inp({"t1": part})), "sinad").value
    # a floor 5 to 6 dB under the reading whose nearest rounding lies above it
    target = None
    for i in range(500, 600):
        f = raw - i / 100.0
        if W.num(f, "dB") != W.num(f, "dB", toward=W.DOWN):
            target = f
            break
    assert target is not None
    coh = 20.0 * math.log10(10.0 ** (-target / 20.0) - 10.0 ** (-raw / 20.0))
    from dac.capture import Characterisation
    rng = part.capture.input_range
    lv = {str(h): (coh if h == 3 else -170.0) for h in range(2, 41)}
    row = {"L": dict(lv), "R": dict(lv)}
    char = Characterisation(noise_dbv={f"{rng}|{T.FS}": {"L": -150.0, "R": -150.0}},
                            harmonics={f"{rng}|0": row, f"{rng}|200": row}).to_json()
    res = meas.run("spectra.x2_figures", TB._inp({"t1": part}, analyzer=char))
    r = TB._get(res, "sinad")
    assert r.bound == ">" and r.standing.word == "limited by the analyzer", (r.words(), r.standing)
    near, out = W.num(r.value, "dB"), W.num(r.value, "dB", toward=W.DOWN)
    assert near != out, (r.value, near, out)
    assert r.words() == "> " + out
    assert W.minus(f"above {out}") in r.standing.text, r.standing.text


@pytest.fixture(scope="module")
def dsd_t0(tmp_path_factory):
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
    part = TD.Player(TD._dac(), noise_dbv=-80.0).part("dsd:t0", TD._dsd("sine", 0.0, 1000.0))
    yield part, TD
    N.reset()
    mp.undo()


def test_dsd_unseen_stream_line_note_agrees_with_its_cell(dsd_t0, monkeypatch):
    from dac import meas
    from dac.meas import dsd as D
    part, TD = dsd_t0
    real = D._stream_line_dbc

    def planted(stream, ch, f, f0, hi):
        if abs(f - 3.0 * f0) < 1.0:
            return -105.6, False                       # the stream's third known only as under its floor
        return real(stream, ch, f, f0, hi)

    monkeypatch.setattr(D, "_stream_line_dbc", planted)
    res = meas.run("dsd.s3_thdn", TD._inp({"dsd:t0": part}))
    for c in "LR":
        sent = res.reading("h3Sent", c)
        out = W.num(-105.6, "dBc", toward=W.UP)
        assert sent.words() == "< " + out
        h3 = res.reading("h3", c)
        note = [n for n in h3.notes if "the stream's own as sent" in n]
        assert note and W.minus(f"under {out}") in note[0], h3.notes
