"""A DSD record's own block report counts its smallest slip against one DoP carrier frame, the sixteen DSD samples a
channel each DoP word holds [DoP 1.1 §2; design 7.3, 4.4], as path.continuity does (dac.pathcheck._frame_of), so the
part's report and the continuity check say the same thing of the same record. PCM parts are counted in their own frame.

The run is the one of tests/test_fix_dac-pathcheck_dopframe.py: a DSD128 device check in demo on the simulated
DSD-capable DAC with its noise raised to 5 µV, where dsd:t60's smallest slip lies between one DSD sample (177 ns) and
one carrier frame (2.83 µs). Held to the DSD sample, its own block report read "cannot tell"; held to the carrier
frame it confirms and names that frame. The noise is the test's own choice."""
from __future__ import annotations

import pytest

from app import dacanalyse as DA
from dac import run as RUN
from dac.sim import presets as P
from dac.sim.dac import SimulatedDac
from test_dac_dsd_app import _demo, _settings, native  # noqa: F401

DSD128 = 5644800
CARRIER = DSD128 // 16


def _dsd():
    return SimulatedDac(name="DSD-capable DAC", full_scale_v=3.0, ppm=3.8, drift_ppm_per_s=0.001, wander_ppm=0.001,
                        wander_hz=0.05, seed=13, filter="minimum", noise_v=5.0e-6,
                        dsd={"accepts": True, "level_db": -6.0})


@pytest.fixture(scope="module")
def clean(native, tmp_path_factory):  # noqa: F811
    mp = pytest.MonkeyPatch()
    mp.setattr(RUN, "DSD_WAIT_S", 1.0)
    mp.setattr(P, "DEMO_DACS", tuple((d, (_dsd if d.id == "sim-dsd" else m)) for d, m in P.DEMO_DACS))
    try:
        _, res = _demo(tmp_path_factory.mktemp("clean"), "dac", _settings(dsdRate=DSD128))
    finally:
        mp.undo()
    pc = next(r for r in res["dac"]["results"] if r["procedure"] == "path.continuity")["checks"][0]
    with DA._CACHE_LOCK:
        parts = {p.name: p for p, _, _ in DA._CACHE.values()}
    return pc, parts


def test_a_dsd_records_own_block_report_is_held_to_the_carrier_frame(clean):
    pc, parts = clean
    b = parts["dsd:t60"].blocks
    assert 1.0 / DSD128 < b["smallestSlipS"] <= 16.0 / DSD128, b
    assert b["frameS"] == pytest.approx(16.0 / DSD128), b
    assert b["rate"] == CARRIER, b
    assert b["word"] == "confirmed", b["text"]
    assert "Cannot tell" not in b["text"], b["text"]
    # continuity reads the same record the same way, from the part's own word
    t60 = pc["figures"]["parts"]["dsd:t60"]
    assert t60["blocks"] == "confirmed" and not t60.get("blocksOverOwnFrame"), t60
    assert pc["word"] == "confirmed", pc["detail"]


def test_a_pcm_part_keeps_its_own_frame(clean):
    _, parts = clean
    b = parts["pcm:t0"].blocks
    assert b["rate"] == CARRIER and b["frameS"] == pytest.approx(1.0 / CARRIER), b
