"""[design 7.2 item 1, 7.2 item 8, 2.2, 11.2]: the low-frequency second harmonic is read as near a range's top as a
DAC's tone sits, as the 1 kHz grid is.

A DAC's -1 dB re L1 tone of [AES17 6.3.2] may sit under a decibel below the range it is read on (a 2 V DAC's at
5.02 dBV, 0.98 dB under +6 dBV). Below 200 Hz the loopback figure for its second harmonic is the larger of the grid's
and the low-frequency one, and a low-frequency figure held from a quieter tone judges nothing (dac.capture._by_under).
So the characterisation reads the low-frequency point half a decibel under each range, wherever the generator can play
it cleanly and the ceiling in force allows it, and nowhere else. Simulated analyzer only."""
import pytest

from app import characterise as CH
from dac import thresholds as T
from dac.capture import characterisation_from
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

TOP_UNDER = T.RANGE_SPARE_DB - T.RANGE_CLIP_ABOVE_NAME_DB      # 0.5 dB: the closest a DAC's tone sits under its range


class _Ctx:
    def __init__(self, qa):
        self.qa = qa
        self.should_stop = lambda: False
        self.progress = lambda k, n, msg: None


def _run(armed_dbv):
    fake = FakeAnalyzer(realtime=False, distortion=(1e-4, 1e-3), seed=3)
    fake.wiring = {"IN L": "OUT L", "IN R": "OUT R"}
    qa = QA403(fake, sample_rate=48000, settle_s=0.0, relock_s=0.0)
    qa.connect()
    qa.arm(armed_dbv, channels="LR")
    played = []
    record = qa.record

    def spy(*a, **k):
        if k.get("tone_dbv") is not None:
            played.append(float(k["tone_dbv"]))
        return record(*a, **k)
    qa.record = spy
    job = CH._Job(_Ctx(qa), ["loopback"])
    try:
        CH._harmonics(job)
        CH._low_freq(job)
    finally:
        qa.close()
    return job, played


def test_a_low_tone_under_a_decibel_under_its_range_is_judged_against_a_point_read_there():
    job, played = _run(16.5)                       # the characterisation's own loudest tone, as with a raised ceiling
    ch = characterisation_from({"harmonics": job.readings["harmonics"], "lowFreq": job.readings["lowFreq"]})
    for rng, under in ((6, 0.98), (0, 1.0)):       # a 2 V DAC's -1 dB tone on +6 dBV, a 1 V DAC's on 0 dBV
        for f in (20.0, 31.5, 63.0, 125.0):
            for c in "LR":
                lf = ch.low_freq_h2(rng, under, f, c)
                assert lf is not None and lf["heldNearerTop"] is False, (rng, f, c, lf)
                lb = ch.loopback(rng, under, 2, c, freq_hz=f)
                assert lb is not None and lb["heldNearerTop"] is False, (rng, f, c, lb)
    # read with the generator clean, as every point is: only on +0 and +6 dBV is a tone that near the top clean
    tops = {r["range"] for r in job.readings["lowFreq"] if r["underDb"] == TOP_UNDER}
    assert tops == {0, 6}
    assert max(played) <= 10.0 + 1e-9              # nothing louder than before: 2 dB under +12 dBV


def test_the_low_frequency_point_at_the_top_never_passes_the_ceiling_in_force():
    job, played = _run(0.0)                        # the project's default ceiling
    assert played and max(played) <= 0.0 + 1e-9
    keys = {(r["range"], r["underDb"]) for r in job.readings["lowFreq"]}
    assert (0, TOP_UNDER) in keys and (6, TOP_UNDER) not in keys
    above = {a["what"]: a["toneDbv"] for a in job.above if a["step"] == "lowFreq"}
    assert above["0.5 dB under +6 dBV"] == pytest.approx(5.5)
    # the 1 kHz grid's point at the top stays as it was
    gkeys = {(r["range"], r["underDb"]) for r in job.readings["harmonics"]}
    assert (0, TOP_UNDER) in gkeys and (6, TOP_UNDER) not in gkeys
