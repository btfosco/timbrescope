"""The analysis of a run (app.dacanalyse): the gate on a tone that sits on an offset, the level check on the compression
sweep, a withdrawn figure's departures, a moved graph series' one name, and a maximum output level whose input range was
never recorded. Raws come from tests/test_dac_app_analyse.py's bench (a simulated DAC behind the
fake analyzer); the planted figures are this file's own."""
import sys
import types

import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import meas as MEAS
from dac import model as M
from dac import run as RUN
from dac.meas import aes17 as A17
from dac.model import spec

FULL_V = 2.0
HALF_SCALE = 1 << 22                 # half of full scale in 24-bit LSB, which read as hertz is 4.19 MHz


def _result(res, proc):
    return next((M.Result.from_json(r) for r in res["dac"]["results"] if r["procedure"] == proc), None)


def _raw(folder, meas, plans, *, bench=None, gain_db=0.0, **kw):
    b = TA.Bench(folder, **{"fs": 96000, **(bench or {})})
    b.dac.channel_gain_db = (gain_db, gain_db)
    try:
        return TA.make_raw(b, meas, plans, **kw)
    finally:
        b.close()


# ---- the gate on a tone on an offset --------------------------------------------------------------------------------------

def test_the_gate_holds_a_tone_on_an_offset_against_its_own_frequency(tmp_path):
    """A clock wandering by a nanosecond or two: its leakage, near -100 dBc at the tone, is far under the noise and
    distortion of the tone on the offset, which stand. The offset in LSB taken for hertz puts it at -25 dBc."""
    raw = _raw(tmp_path, "lowlevel", [
        RUN.Plan("trunc", TA._sine(-1.0), 1.0, "one"),
        RUN.Plan(f"offset:{HALF_SCALE}", spec("offset-tone", TA.RATE, bits=24, params={"offset_lsb": HALF_SCALE}), 1.0,
                 "one")], bench={"wander_ppm": 0.1, "wander_hz": 1.0})
    DA.clear_cache()
    res = DA.analyse(raw, TA.settings())
    gate = res["dac"]["clock"]["gate"]
    assert gate["ok"] and -115.0 < gate["excessLeakageDbc"] < -80.0, gate
    r = _result(res, "lowlevel.x8_offset")
    for ch in "LR":
        assert not r.reading(f"offsetNoise:{HALF_SCALE}", ch).is_dash, r.reading(f"offsetNoise:{HALF_SCALE}", ch).reason


def test_the_gate_still_dashes_a_tone_on_an_offset_the_leakage_does_reach():
    rep = types.SimpleNamespace(sigma_s=1e-6, predicted_s=4.6e-12, blocks=6)
    rs = [M.Reading("offsetThd:12", "Tone on an offset, THD", -45.0, "dBc", channel="L")]
    out, n, _ = DA._gate_result("lowlevel.x8_offset", rs, rep, 997.0, 1e-3, 10.0, {}, tones={"offset:12": 5000.0})
    assert n == 1 and out[0].is_dash and "5000 Hz" in out[0].reason.replace(" ", " "), out[0].reason


# ---- the level check on the compression sweep ---------------------------------------------------------------------------------

def _sweep(folder, gain_db, l1=0.0, up_to=(0, 20)):
    return _raw(folder, "oob", [RUN.Plan(f"sweep{d}:997", TA._sine(-float(d)), 0.5, "one") for d in up_to],
                gain_db=gain_db, l1=l1, l2=FULL_V)


def test_the_compression_sweep_holds_the_checks_level(tmp_path):
    DA.clear_cache()
    down = _result(DA.analyse(_sweep(tmp_path / "down", -6.0), TA.settings()), "path.level")
    assert down is not None and down.checks[0].word == "failed", down
    for ch in "LR":
        assert abs(down.checks[0].figures["channels"][ch]["earlierDb"] + 6.0) < 0.2
        # what it read is this run's own output, under its own part's name
        r = down.reading("fullScaleV", ch)
        assert r.value == pytest.approx(FULL_V / 2.0, rel=0.02)
    assert down.checks[0].evidence["part"] == "sweep0:997"
    DA.clear_cache()
    res = DA.analyse(_sweep(tmp_path / "same", 0.0), TA.settings())
    assert _result(res, "path.level").checks[0].word == "confirmed"
    assert res["dac"]["record"]["paths"]["level"] == "confirmed"


def test_no_level_check_where_the_sweep_has_no_step_at_l1(tmp_path):
    raw = _sweep(tmp_path / "l1", 0.0, l1=-3.0)
    DA.clear_cache()
    res = DA.analyse(raw, TA.settings())
    assert _result(res, "path.level") is None and "level" not in res["dac"]["record"]["paths"]
    # an L2 whose input range the check did not record is said, once, and only while it is not recorded
    assert res["dac"]["record"]["notes"].count(DA.L2_RANGE_NOT_RECORDED) == 1
    raw.meta["l2BasisRange"] = {"": -42, "L": -42, "R": -42}
    assert DA.L2_RANGE_NOT_RECORDED not in DA.analyse(raw, TA.settings())["dac"]["record"]["notes"]


# ---- what a withdrawn figure leaves behind --------------------------------------------------------------------------------

def _stand_in(inp):
    """20 kHz at two levels, each with a departure of its own; the gate dashes the second (its leakage is over it)."""
    rs = [M.Reading("thdn:20000:-1", "THD+N at 20 kHz, -1 dB", -20.0, "dB", channel="L",
                    departures=("AES17 6.3.2: stands",)),
          M.Reading("thdn:20000:-20", "THD+N at 20 kHz, -20 dB", -100.0, "dB", channel="L",
                    departures=("AES17 6.3.2: withdrawn",)),
          M.dash("thdn:20000:-40", "THD+N at 20 kHz, -40 dB", "dB", "not played", channel="L",
                 departures=("AES17 6.3.2: not played",))]
    series = [A17.linked(M.Series("a:L", "A ratio", "thdn-level", [-1.0], [-20.0], "dB re L1", "dB", "L"), [None]),
              A17.linked(M.Series("b:L", "A level", "thdn-level", [-1.0], [-20.0], "dB re L1", "dBV", "L"), [None])]
    return M.Result("sweep.stand_in", readings=rs, series=series, summary="THD+N at 20 kHz.")


@pytest.fixture(scope="module")
def stood_in(tmp_path_factory):
    raw = _raw(tmp_path_factory.mktemp("wander"), "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "one")],
               bench={"fs": 48000, "wander_ppm": 0.5, "wander_hz": 1.0})
    mp = pytest.MonkeyPatch()
    mod = types.ModuleType("dac.meas._dacfix_stand_in")
    mod.stand_in = _stand_in
    mp.setitem(sys.modules, "dac.meas._dacfix_stand_in", mod)
    mp.setitem(MEAS.MODULES, "sweep", "dac.meas._dacfix_stand_in")
    mp.setitem(DA.PROCEDURES, "thd", ["sweep.stand_in"])
    DA.clear_cache()
    try:
        return DA.analyse(raw, TA.settings())
    finally:
        mp.undo()


def test_a_dashed_figures_departures_are_not_gathered(stood_in):
    r = _result(stood_in, "sweep.stand_in")
    assert r.reading("thdn:20000:-20", "L").is_dash and not r.reading("thdn:20000:-1", "L").is_dash
    assert r.reading("thdn:20000:-20", "L").departures == ()
    # a figure that stands keeps its own; so does a dash a procedure itself gave a departure for
    assert stood_in["dac"]["record"]["departures"]["AES17 6.3.2"] == ["AES17 6.3.2: stands", "AES17 6.3.2: not played"]


def test_a_series_in_a_view_of_its_own_has_one_name(stood_in):
    lies = {s["key"]: v for v, meta in stood_in["graph"]["views"].items() for s in meta["series"]}
    said = {s["key"]: s["view"] for r in stood_in["dac"]["results"] for s in r["series"]}
    assert lies["a:L"] == "thdn-level" != lies["b:L"]
    assert said == {k: lies[k] for k in said}
