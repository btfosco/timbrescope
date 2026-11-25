"""[design 11.2, 2.2, 7.2 item 1; AES17 5.2.11]: the headline tone at -1 dB re L1 against a complete characterisation.

The THD+N of [AES17 6.3.1] and its harmonics are read on a tone 1 dB under the DAC's full scale, on the lowest range
that holds its peak with RANGE_SPARE_DB to spare: for a 1, 2 or 4 V DAC that tone sits about 1 dB under its range. A
loopback figure held from a quieter tone is no limit on the analyzer's own there, and nothing is verified or bounded
against it (dac.capture._by_under, held_nearer_top). The characterisation reads a point half a decibel under each range
the generator reaches 8 dB under its full scale [design 7.6] (app/characterise.py), so on the 0 and +6 dBV ranges the
tone lies between two characterised distances and every harmonic in the band has a figure that limits it.

On the +12 and +18 dBV ranges the generator can't play a tone that near their top cleanly, so a 4 V DAC's tone (about
1 dB under +12 dBV) and a 5 V DAC's (about 5 dB under +18 dBV) have only figures held from quieter tones: their
headline is not judged. That gap is the characterisation's (what it can read), not the lookup's, and is marked as an
expected failure until the characterisation reads there. Simulated analyzer only."""
import math

import pytest

from app import characterise as CH
from dac import thresholds as T
from dac.capture import characterisation_from, lowest_range
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer


class _Ctx:
    def __init__(self, qa):
        self.qa = qa
        self.should_stop = lambda: False
        self.progress = lambda k, n, msg: None


@pytest.fixture(scope="module")
def char():
    """The harmonics of a complete characterisation: the ceiling raised to the characterisation's own loudest tone."""
    fake = FakeAnalyzer(realtime=False, distortion=(1e-4, 1e-3), seed=3)
    fake.wiring = {"IN L": "OUT L", "IN R": "OUT R"}
    qa = QA403(fake, sample_rate=48000, settle_s=0.0, relock_s=0.0)
    qa.connect()
    qa.arm(16.5, channels="LR")
    job = CH._Job(_Ctx(qa), ["loopback"])
    try:
        CH._harmonics(job)
    finally:
        qa.close()
    return characterisation_from({"harmonics": job.readings["harmonics"]})


def _t1(full_scale_v):
    """The headline tone of a DAC: -1 dB re its full scale (L1 = 0 dBFS), its range and distance under it."""
    tone = 20.0 * math.log10(full_scale_v) - 1.0
    rng = lowest_range(tone)
    return rng, rng - tone


def _judgeable(char, full_scale_v):
    rng, u = _t1(full_scale_v)
    assert 0.5 <= u <= T.RANGE_SPARE_DB + 5.0, (full_scale_v, rng, u)
    out = {}
    for c in "LR":
        for h in CH.HARMONICS:
            lb = char.loopback(rng, u, h, c, CH.HARMONIC_TONE_HZ)
            out[(c, h)] = lb is not None and not lb["heldNearerTop"]
    return rng, u, out


@pytest.mark.parametrize("volts,rng", [(1.0, 0), (2.0, 6)])
def test_a_1_or_2_v_dac_headline_tone_has_a_limiting_figure_for_every_harmonic(char, volts, rng):
    got_rng, u, ok = _judgeable(char, volts)
    assert got_rng == rng and u == pytest.approx(0.98, abs=0.03)
    assert all(ok.values()), [k for k, v in ok.items() if not v]


@pytest.mark.xfail(strict=True, reason="the characterisation reads no point under 2 dB below +12 dBV, nor under 8 dB "
                                       "below +18 dBV: the generator can't play there 8 dB under its full scale")
@pytest.mark.parametrize("volts", [4.0, 5.0])
def test_a_4_or_5_v_dac_headline_tone_has_a_limiting_figure_for_every_harmonic(char, volts):
    _, _, ok = _judgeable(char, volts)
    assert all(ok.values()), [k for k, v in ok.items() if not v]


def test_a_figure_held_from_a_quieter_tone_still_limits_nothing(char):
    """The earlier fault stays fixed: the 4 V DAC's tone, nearer the top of +12 dBV than any point read, is given the
    figure from 2 dB under with where it was held from, and it is no limit there."""
    rng, u = _t1(4.0)
    assert rng == 12 and u == pytest.approx(0.96, abs=0.03)
    lb = char.loopback(rng, u, 3, "L", CH.HARMONIC_TONE_HZ)
    assert lb is not None and lb["heldFromDb"] == 2.0 and lb["heldNearerTop"] is True
