"""Auto input range by the peaks, not the RMS: the probe's largest peak as a sine's level, a block that clips after
all taken again a range up, and listening only finds its range from what arrives (Metzler, AMH p.13)."""
import numpy as np

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def ctx_for(fake, patch):
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="unbalanced")
    s = ST.validate_patch(ST.defaults(), dict({"path": {"mode": "Unbalanced"}}, **patch))
    return E.Ctx(qa, s), s


def test_the_probe_reads_the_peak_as_a_sines_level():
    class Rec:
        left = np.array([0.0, 1.0, -1.0, 0.0])
        right = np.zeros(4)
    assert abs(E._peak_as_sine_dbv(Rec) - (-3.01)) < 0.02          # a 1 V peak is a -3 dBV sine's


def test_a_peak_the_probe_missed_is_taken_again_a_range_up():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"})
    lead = 4096 * 2
    fake.pops = [(60000, 5.0)]                       # past the 8192-frame probe, inside the 65536-frame block
    ctx, s = ctx_for(fake, {"thd": {"level": -20.0, "fft": 65536, "avg": 1, "range": "Auto"}})
    raw = E.acquire_thd(ctx)
    r = E.analyse_thd(raw, s)
    assert raw.meta["input_range"] >= 12 and not raw.meta["overloaded"] and raw.meta.get("reranged", 0) >= 1
    assert any("taken again" in c["text"] for c in r["checks"])


def test_listening_only_finds_its_range_from_what_arrives():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, hum=[(60.0, 2.0)])     # nothing plays; 2 V of hum arrives
    ctx, s = ctx_for(fake, {"thd": {"wave": "Off: listen only", "fft": 16384, "avg": 1, "range": "Auto"}})
    raw = E.acquire_thd(ctx)
    assert raw.meta["input_range"] >= 12 and not raw.meta["overloaded"]           # it stayed on 0 dBV and clipped
    quiet = FakeAnalyzer(wiring={"IN L": None, "IN R": None})
    ctx, s = ctx_for(quiet, {"thd": {"wave": "Off: listen only", "fft": 16384, "avg": 1, "range": "Auto"}})
    assert E.acquire_thd(ctx).meta["input_range"] == 0                                  # nothing arriving: the most sensitive
