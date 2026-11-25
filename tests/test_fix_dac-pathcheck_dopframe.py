"""Continuity holds a DSD record carried over DoP to one carrier frame, 16 DSD samples, the least a transport can drop
or repeat, not to one DSD sample [DoP 1.1 §2; design 7.3, 4.4].

[design 7.3] answers "cannot tell" where the smallest slip a record could show is more than one frame. DoP carries
sixteen DSD bits a channel in each word of the carrier [DoP 1.1 §2], so the stream moves, drops and repeats whole
carrier frames: 2.83 µs at DSD128, where one DSD sample is 177 ns. A DSD128 device check on a clean path, the demo's
DSD-capable DAC (3 V, the -6 dB DSD level) with its noise raised to 5 µV: dsd:t60's block check (the -60 dB SA-CD tone)
could show a slip of about 180 ns, just over one DSD sample and far under one carrier frame. The record was held to the
DSD sample, "could not show a slip of one frame", and the run read "cannot tell". Held to the carrier frame it is
checked, and the words and figures say which frame was used (in time and in DSD samples).

The control: one carrier frame played twice in the stream (a silent repeat, which the stream's flags miss) is still
found. The runs go through app.dacsource.acquire and app.dacanalyse.analyse in demo, as tests/test_dac_dsd_app.py runs
them; the noise and the frame are the test's own choice."""
from __future__ import annotations

import pytest

from dac import run as RUN
from dac.sim import presets as P
from dac.sim.dac import SimulatedDac
from dac.sim.faults import fault
from test_dac_dsd_app import _demo, _settings, native  # noqa: F401

DSD128 = 5644800
CARRIER = DSD128 // 16


def _dsd():
    return SimulatedDac(name="DSD-capable DAC", full_scale_v=3.0, ppm=3.8, drift_ppm_per_s=0.001, wander_ppm=0.001,
                        wander_hz=0.05, seed=13, filter="minimum", noise_v=5.0e-6,
                        dsd={"accepts": True, "level_db": -6.0})


def _run(tmp, faults=()):
    mp = pytest.MonkeyPatch()
    mp.setattr(RUN, "DSD_WAIT_S", 1.0)
    mp.setattr(P, "DEMO_DACS", tuple((d, (_dsd if d.id == "sim-dsd" else m)) for d, m in P.DEMO_DACS))
    if faults:
        plain = P.demo_sink
        mp.setattr(P, "demo_sink", lambda *a, **kw: plain(*a, faults=list(faults), **kw))
    try:
        raw, res = _demo(tmp, "dac", _settings(dsdRate=DSD128))
    finally:
        mp.undo()
    return next(r for r in res["dac"]["results"] if r["procedure"] == "path.continuity")["checks"][0]


@pytest.fixture(scope="module")
def clean(native, tmp_path_factory):
    return _run(tmp_path_factory.mktemp("clean"))


def test_a_dsd_record_is_held_to_one_carrier_frame(clean):
    pc = clean
    f = pc["figures"]
    t60 = f["parts"]["dsd:t60"]
    assert t60["frameS"] == pytest.approx(16.0 / DSD128), t60
    assert t60["frameDsdSamples"] == 16, t60
    assert 1.0 / DSD128 < t60["smallestSlipS"] <= 16.0 / DSD128, t60
    assert "dsd:t60" in f["checked"] and "dsd:t60" not in f["notChecked"], f
    assert pc["word"] == "confirmed", pc["detail"]
    assert "carrier frame" in pc["detail"] and "16 DSD samples" in pc["detail"], pc["detail"]
    # a PCM record of the same run is still held to its own frame
    assert f["parts"]["pcm:t0"]["frameS"] == pytest.approx(1.0 / CARRIER), f["parts"]["pcm:t0"]


def test_a_repeated_carrier_frame_is_still_found(native, tmp_path):
    pc = _run(tmp_path, [(fault("repeat", at=int(1.6 * CARRIER), count=1), {"silent": True})])
    assert pc["word"] == "failed", pc["detail"]
    assert "dsd:t60: " in pc["detail"], pc["detail"]
