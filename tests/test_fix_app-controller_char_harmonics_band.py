"""The analyzer's characterisation reads its own harmonics of the 997 Hz tone to the band's edge, 2 to 20 for 20 kHz
[design 7.6, 2.2]: a THD+N holds every harmonic of the analyzer's own in the band, beyond the tenth too [AES17 5.2.11,
Table 2], so with 2 to 10 alone no 997 Hz THD+N was ever verified or bounded. A characterisation the simulated analyzer
makes now lets one be verified; one kept before, with 2 to 10 only, still reads as not judged, never as verified.
Simulated analyzer and simulated DAC only."""
import math

import pytest

from app import characterise as CH
from dac import meas
from dac.sim.dac import SimulatedDac
from qa403.fake import FakeAnalyzer

from tests.test_dac_aes17 import _char, _inp, _native_dir, _part, _sine  # noqa: F401  (temp build folder)
from tests.test_dac_characterise import Ctx, _analyzer


@pytest.fixture(scope="module")
def harmonics():
    fake, qa = _analyzer(fake=FakeAnalyzer(realtime=False, seed=3))
    try:
        out = CH.run(Ctx(qa, fake), ["loopback"])
    finally:
        qa.close()
    return out["harmonics"]


def _thdn(harm):
    part = _part("t1", _sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000, rng=12)
    plain = meas.run("aes17.thdn", _inp({"t1": part})).reading("thdn", "L")
    tone_dbv = 20 * math.log10(part.split.lines["L"][0].amp_v / math.sqrt(2))
    noise = tone_dbv + plain.value - 20.0              # the analyzer's own noise well under the reading
    char = _char(noise_dbv={f"{part.capture.input_range}|{part.capture.fs}": {"L": noise, "R": noise}},
                 harmonics=harm)
    return meas.run("aes17.thdn", _inp({"t1": part}, analyzer=char)).reading("thdn", "L")


def test_every_harmonic_of_997_hz_to_20_khz_is_characterised(harmonics):
    assert harmonics
    for key, row in harmonics.items():
        for c, dbc in row.items():
            assert set(dbc) == {str(h) for h in range(2, 21)}, (key, c, sorted(dbc, key=int))


def test_a_997_hz_thdn_is_verified_on_a_new_characterisation_and_not_judged_on_an_old_one(harmonics):
    new = _thdn(harmonics)
    assert new.standing.word == "verified", new.standing
    old = {k: {c: {h: v for h, v in r.items() if int(h) <= 10} for c, r in row.items()} for k, row in harmonics.items()}
    was = _thdn(old)
    assert was.standing.word == "not judged" and "Not all of its harmonics in the band are characterised" in was.standing.text, was.standing
