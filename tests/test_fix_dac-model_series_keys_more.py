"""Each graph point that is a reading names that reading where the series is built [design 8.4; design 11.2]: the
table by rate (X24) draws each rate's level and THD+N on the channel they were read on, each point linked to its own
reading, so a reading the clock's gate dashes leaves a gap there; the group-delay curve is no reading at all, so a
point that happens to equal the group delay variation is never taken for it. Simulated DAC only."""
import os

import pytest

import tests.test_dac_aes17_more as TM
import tests.test_dac_beyond_lowlevel as TL
from app import dacanalyse as DA
from dac import meas as MEAS
from dac import model as M
from dac import signals
from dac.meas import lowlevel as LL
from dac.model import spec
from dac.sim.dac import SimulatedDac
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _gate(res, key, ch):
    """The reading (key, ch) dashed by the gate, as the analysis does it; the series then finished."""
    before = list(res.readings)
    at = next(i for i, r in enumerate(before) if r.key == key and r.channel == ch)
    res.readings[at] = M.dash(key, before[at].label, before[at].unit, "gated", channel=ch)
    DA._finish_series(res, before, {})


def test_x24_points_from_parts_take_their_own_readings_gate():
    parts = {}
    for rate in (44100, 48000):
        sig = signals.make(spec("sine", rate, freq=1000.0, level=-1.0))
        parts[f"rate:{rate}"] = TL._part(f"rate:{rate}", sig, SimulatedDac())
    res = LL.x24_rates(TL._inp(parts))
    s = next(x for x in res.series if x.key == "rates:thdnL")
    assert s.y[1] == pytest.approx(res.reading("rateThdn:48000", "L").value)
    _gate(res, "rateThdn:48000", "L")
    assert s.y[1] is None and s.y[0] is not None, s.y
    assert s.channel == "L" and s.reading_keys == ["rateThdn:44100", "rateThdn:48000"], (s.channel, s.reading_keys)
    lv = next(x for x in res.series if x.key == "rates:levelR")
    _gate(res, "rateLevel:44100", "R")
    assert lv.y[0] is None and lv.y[1] is not None, lv.y


def test_x24_points_from_the_record_take_their_own_readings_gate():
    rec = {"byRate": {"96000": {"thdn": {"value": -110.0, "unit": "dB"}},
                      "192000": {"thdn": {"value": -108.0, "unit": "dB"}}}}
    res = LL.x24_rates(TL._inp({}, record=rec))
    s = next(x for x in res.series if x.key == "rates:thdn")
    _gate(res, "rate:192000:thdn", "")
    assert s.y == [-110.0, None], s.y
    assert s.reading_keys == ["rate:96000:thdn", "rate:192000:thdn"], s.reading_keys


def test_a_group_delay_point_equal_to_the_variation_is_no_reading():
    sig = TM._sig("multitone", params={"record_s": 0.5})
    p = TM._part("multitone", sig, SimulatedDac(filter="minimum"), fs=96000, periods=20)
    res = MEAS.run("aes17more.phase_delay", TM._inp({"multitone": p}))
    s = next(x for x in res.series if x.key == "groupDelay:L")
    head = res.reading("groupDelayVariation", "L")
    assert not head.is_dash
    s.y = list(s.y)
    s.y[1] = float(head.value)                     # one point drawn at the headline's very value
    drawn = list(s.y)
    _gate(res, "groupDelayVariation", "L")
    assert s.y == drawn, (s.y, drawn)
