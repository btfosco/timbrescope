"""[design 7.2 item 1, 2.2, 11.2]: the loopback harmonics are read as near a range's top as a DAC's tone sits.

A DAC's tone is read on the lowest range that holds its peak with RANGE_SPARE_DB to spare, against a clip point
RANGE_CLIP_ABOVE_NAME_DB over the range's name, so it may sit half a decibel under the range. A figure nearer the top
than any distance characterised is held from a quieter tone and judges nothing (dac.capture._by_under), so the
characterisation reads a point there wherever the generator can play it cleanly and the ceiling in force allows it,
and nowhere else. Simulated analyzer only."""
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


def _harmonics(armed_dbv):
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
    finally:
        qa.close()
    return job, played


def test_a_tone_half_a_decibel_under_a_range_is_judged_against_a_point_read_there():
    job, played = _harmonics(16.5)                 # the characterisation's own loudest tone, as with a raised ceiling
    ch = characterisation_from({"harmonics": job.readings["harmonics"]})
    for rng in (0, 6):                             # the ranges the generator reaches 8 dB under its full scale
        for c in "LR":
            lb = ch.loopback(rng, TOP_UNDER, 3, c)
            assert lb is not None and lb["heldFromDb"] is None and lb["heldNearerTop"] is False, (rng, c, lb)
    # read with the generator clean, never nearer its full scale than GEN_UNDER_MIN_DB
    tops = [r for r in job.readings["harmonics"] if r["underDb"] == TOP_UNDER]
    assert {r["range"] for r in tops} == {0, 6} and all(r["genUnderDb"] >= CH.GEN_UNDER_MIN_DB for r in tops)
    # +12 and +18 dBV: the generator can't play a tone that near their top cleanly, so it is not played, and said
    assert max(played) <= 10.0 + 1e-9             # 2 dB under +12 dBV and 8 dB under +18 dBV, as before
    assert any("0.5 dB under +12 dBV" in n and "0.5 dB under +18 dBV" in n for n in job.notes), job.notes


def test_the_point_at_the_top_never_passes_the_ceiling_in_force():
    job, played = _harmonics(0.0)                  # the project's default ceiling
    assert played and max(played) <= 0.0 + 1e-9
    keys = {(r["range"], r["underDb"]) for r in job.readings["harmonics"]}
    assert (0, TOP_UNDER) in keys and (6, TOP_UNDER) not in keys
    above = {a["what"]: a["toneDbv"] for a in job.above if a["step"] == "harmonics"}
    assert above["0.5 dB under +6 dBV"] == pytest.approx(5.5)
    # what the ceiling would need to be raised to is unchanged: the loudest point left out is still +10 dBV
    assert max(above.values()) == pytest.approx(10.0)
    # (fix round 2, C5, C8: the note names the sheet's level that reads them, and zero as "0 dBV")
    assert any("0 dBV at the device: 0.5 dB under +6 dBV, 2 dB under +6 dBV" in n
               and "The level +10.0 dBV, chosen on the sheet, reads them" in n for n in job.notes), job.notes
