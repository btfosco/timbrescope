"""A characterisation kept with the analyzer's harmonics 2 to 10 only leaves its own THD+N at 997 Hz partly known (11
to 20 lie in the 20 kHz band) [AES17 5.2.11, Table 2; design 7.6, 2.2]: a 997 Hz THD+N judged against it is never
verified and never given a bound, at any margin. Three or more times clear of what is known it is not judged; nearer,
the known part alone already shows the analyzer is not three times better, so it is limited by the analyzer, with no
bound, the reading left as read [design 11.2; dac.standing, harmonics_known]. Simulated analyzer and simulated DAC
only."""
import math

import pytest

from app import characterise as CH
from dac import meas
from dac.sim.dac import SimulatedDac
from qa403.fake import FakeAnalyzer

from tests.test_dac_aes17 import _char, _inp, _native_dir, _part, _sine  # noqa: F401  (temp build folder)
from tests.test_dac_characterise import Ctx, _analyzer

KEYS = ("thdn", "thdnRemovedBins")


@pytest.fixture(scope="module")
def harmonics():
    fake, qa = _analyzer(fake=FakeAnalyzer(realtime=False, seed=3))
    try:
        out = CH.run(Ctx(qa, fake), ["loopback"])
    finally:
        qa.close()
    return out["harmonics"]


def _old(harm):
    return {k: {c: {h: v for h, v in r.items() if int(h) <= 10} for c, r in row.items()} for k, row in harm.items()}


def _readings(harm, under_db):
    """The THD+N readings of one DAC tone judged against a characterisation whose noise sits under_db under the
    reading (the plain reading's own residual, re the tone)."""
    part = _part("t1", _sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000, rng=12)
    plain = meas.run("aes17.thdn", _inp({"t1": part})).reading("thdn", "L")
    tone_dbv = 20 * math.log10(part.split.lines["L"][0].amp_v / math.sqrt(2))
    noise = tone_dbv + plain.value - under_db
    char = _char(noise_dbv={f"{part.capture.input_range}|{part.capture.fs}": {"L": noise, "R": noise}},
                 harmonics=harm)
    res = meas.run("aes17.thdn", _inp({"t1": part}, analyzer=char))
    return plain, {k: res.reading(k, "L") for k in KEYS}


@pytest.mark.parametrize("under_db", [20.0, 12.0, 6.0, 2.0, 0.0, -6.0])
def test_an_old_characterisation_never_verifies_or_bounds_a_997_hz_thdn(harmonics, under_db):
    plain, got = _readings(_old(harmonics), under_db)
    for k, r in got.items():
        assert r.standing is not None, (k, r)
        assert r.standing.word in ("not judged", "limited by the analyzer"), (k, under_db, r.standing)
        assert r.bound is None and r.interval is None, (k, under_db, r)
        assert ("Not all of its harmonics in the band are characterised" if r.standing.word == "not judged" else
                "not every harmonic") in r.standing.text, (k, r.standing.text)
    assert got["thdn"].value == pytest.approx(plain.value)


def test_within_the_margin_of_what_is_known_it_is_limited_with_no_bound(harmonics):
    _, got = _readings(_old(harmonics), 3.0)
    r = got["thdn"]
    assert r.standing.word == "limited by the analyzer" and r.bound is None
    assert "no bound on the DAC's is given" in r.standing.text
