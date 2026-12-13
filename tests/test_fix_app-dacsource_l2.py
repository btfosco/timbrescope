"""A later run keeps each channel's L2 from the last device check [AES17 6.2.6, 6.4.1, 6.3.4; design 9.1].

The device check finds L2 per channel (aes17.max_levels' "l2VByChannel") and the controller hands it on in
ctx.dac_levels beside the lower channel's "l2V". A later run must carry the per-channel map in its meta, so that dynamic
range [AES17 6.4.1] and the 6.3.4 sweep's output coordinate (dB re L2) read each channel over its own L2. Planted
here: 2 V on the left, 1 V on the right (the scalar the lower, 1 V). Simulated analyzer and DAC only."""
import math

import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from dac.model import Result

from tests.test_dac_app_acquire import SHARP, _analyzer, _ctx, _settings, _silent_outputs

LEVELS = {"l1Dbfs": 0.0, "l2V": 1.0, "l2VByChannel": {"L": 2.0, "R": 1.0}}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _run(tmp_path, monkeypatch, meas, keep):
    plans = DS.plans

    def few(m, s, **kw):
        return [p for p in plans(m, s, **kw) if p.name in keep]
    monkeypatch.setattr(DS, "plans", few)
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3)
    ctx = _ctx(qa, s, tmp_path)
    ctx.dac_levels = dict(LEVELS)
    raw = DS.acquire(ctx, meas)
    _silent_outputs(fake)
    return raw, DA.analyse(raw, s)["dac"]


def _proc(res, name):
    return Result.from_json(next(x for x in res["results"] if x["procedure"] == name))


def test_a_later_run_carries_each_channels_l2(tmp_path, monkeypatch):
    raw, res = _run(tmp_path, monkeypatch, "thd", ("t60",))
    assert raw.meta.get("l2VByChannel") == {"L": 2.0, "R": 1.0}
    dr = _proc(res, "aes17.dynamic_range")
    left, right = dr.reading("dynamicRange", channel="L"), dr.reading("dynamicRange", channel="R")
    assert any("L2 of the L channel itself" in n for n in left.notes), left.notes
    assert any("(2 V)" in n for n in left.notes), left.notes
    assert any("L2 of the R channel itself" in n for n in right.notes), right.notes


def test_the_level_sweeps_output_coordinate_is_over_each_channels_l2(tmp_path, monkeypatch):
    raw, res = _run(tmp_path, monkeypatch, "tvl", ("lvl:0", "lvl:-10"))
    assert raw.meta.get("l2VByChannel") == {"L": 2.0, "R": 1.0}
    sweep = _proc(res, "aes17.thdn_vs_level")
    for ch, l2 in (("L", 2.0), ("R", 1.0)):
        r = sweep.reading("thdnOutput:0", channel=ch)
        assert not r.is_dash, r.reason
        assert any(f"L2 of the {ch} channel itself" in n for n in r.notes), r.notes
        lvl = sweep.reading("thdnLevelDbv:0", channel=ch)
        assert lvl is not None
    xl = next(s for s in sweep.series if s.key == "thdnVsOutput:L").x
    xr = next(s for s in sweep.series if s.key == "thdnVsOutput:R").x
    # the same DAC level on both channels: the left's coordinate sits 20 log10(2) lower, over its own 2 V
    assert xl[-1] - xr[-1] == pytest.approx(-20 * math.log10(2.0), abs=0.2)
