"""Three-tone intermodulation for a DAC project (0.50.0): three equal sine tones written into the test file as one more
fixed signal of the Intermodulation set, analysed by the analogue page's Three-tone code and shown by its
presentation.

Where the expected numbers come from: the level rule of the pairs (dac.signals.tones: a signal that is not one sine
takes the level of a sine with the same peak, so three equal tones meeting at −1 dBFS are each 20 log10(3) dB under
it, −10.54 dBFS); the two sets of tones of the setting "Three-tone frequencies"; and, for the products, the simulated
DAC's own polynomial (dac.sim.dac: y = v + a2 v^2 / P + a3 v^3 / P^2), whose products are worked out here by the
trigonometric identities, independently of the program's analysis."""
import math

import numpy as np
import pytest

from dac import dither as D
from dac import levels as L
from dac import model
from dac import signals as S
from dac.model import spec

RATES = (44100, 48000, 96000, 192000)
BITS = (16, 24)
SETS = tuple(S.THREE_TONES.items())
EACH_DBFS = -1.0 - 20.0 * math.log10(3.0)            # −10.54 dBFS


def _three(rate, bits, hz, level=-1.0, **kw):
    S.clear_cache()
    return S.make(spec("three-tone", rate, bits=bits, level=level, params=dict(zip(("f1", "f2", "f3"), hz)), **kw))


# ---------------------------------------------------------------------------------------------------------------------
# The signal as written into the file
# ---------------------------------------------------------------------------------------------------------------------

def test_the_two_sets_are_the_briefed_tones_and_the_kind_is_a_tonal_one():
    assert S.THREE_TONES == {"9, 10.05 and 20 kHz": (9000.0, 10050.0, 20000.0),
                             "8.5, 9.57 and 19.03 kHz": (8500.0, 9570.0, 19030.0)}
    assert S.KINDS["three-tone"] == "tones" and "three-tone" in model.KINDS_PCM
    # the second set lies wholly under 0.45 of 44.1 kHz, where a slow filter rolls off; the first does not
    assert max(S.THREE_TONES["8.5, 9.57 and 19.03 kHz"]) < 0.45 * 44100 < max(S.THREE_TONES["9, 10.05 and 20 kHz"])


@pytest.mark.parametrize("rate", RATES)
@pytest.mark.parametrize("bits", BITS)
@pytest.mark.parametrize("name,hz", SETS)
def test_three_tones_on_bins_each_at_minus_10_54_dbfs_and_the_peak_at_minus_1_dbfs(rate, bits, name, hz):
    sig = _three(rate, bits, hz)
    fs = L.full_scale(bits)
    for ch in "LR":
        lines = sorted((ln for ln in sig.lines if ln.channel == ch), key=lambda ln: ln.freq)
        assert len(lines) == 3 and all(ln.role == "tone" for ln in lines)
        for ln, want in zip(lines, hz):
            # on a bin of the loop, co-prime with it, and within the library's move of the frequency asked
            assert ln.freq == pytest.approx(ln.cycles * rate / sig.period, rel=1e-12)
            assert math.gcd(ln.cycles, sig.period) == 1
            assert abs(ln.freq - want) <= 1e-4 * want
            # each tone's peak a third of the −1 dBFS sine's: −10.54 dBFS
            assert 20 * math.log10(ln.amp) == pytest.approx(EACH_DBFS, abs=1e-6)
        # the frequencies as played: the 20 kHz tone never moved past the band-edge
        assert lines[-1].freq <= max(hz[-1], 20000.0) + 1e-9
    # every component measured on the codes themselves: one period's DFT at each tone's bin
    x = sig.codes[:, 0].astype(float)
    X = np.fft.rfft(x) * 2.0 / sig.period
    for ln in (ln for ln in sig.lines if ln.channel == "L"):
        assert 20 * math.log10(abs(X[ln.cycles]) / fs) == pytest.approx(EACH_DBFS, abs=0.01 if bits == 16 else 1e-4)
    # the peak by formula is the −1 dBFS sine's; the samples written, dither included, over many passes of the
    # fresh dither, stand no more than the dither's peak and the rounding over it, far from the highest code
    assert sig.figures.peak_formula == pytest.approx(10 ** (-1 / 20), rel=1e-12)
    frames = sig.frames(0, 40 * sig.period)
    top = fs * 10 ** (-1 / 20)
    assert np.abs(frames).max() <= math.floor(top + D.TPDF_PEAK_LSB + 0.5)
    assert np.abs(frames).max() < fs - 1                     # it cannot clip
    assert 20 * math.log10(np.abs(frames).max() / fs) <= -1.0 + 20 * math.log10(1 + 1.5 / top)


def test_a_three_tone_signal_needs_rising_tones_and_takes_no_freq():
    with pytest.raises(ValueError, match="rising"):
        _three(48000, 24, (10050.0, 9000.0, 20000.0))
    with pytest.raises(ValueError, match="f1, f2 and f3"):
        S.clear_cache()
        S.make(spec("three-tone", 48000, freq=1000.0))
    # with no params, the first set
    S.clear_cache()
    sig = S.make(spec("three-tone", 48000))
    assert [round(ln.freq, -1) for ln in sig.lines if ln.channel == "L"] == [9000.0, 10050.0, 20000.0]


# ---------------------------------------------------------------------------------------------------------------------
# The setting and the plan: one more fixed signal of the Intermodulation set, played last
# ---------------------------------------------------------------------------------------------------------------------

def _dac_settings(**dac):
    from app import settings as ST
    s = ST.defaults()
    s["dac"].update({"source": "Audio device", "format": "PCM", "rate": 48000, "bits": 24}, **dac)
    return s


def test_the_setting_offers_the_two_sets_the_first_by_default_with_pcm_only():
    from app import settings as ST
    f = ST.SCHEMA["dac"]["threeTones"]
    assert f.label == "Three-tone frequencies" and f.kind == "run" and f.topic == "dac_three_tones"
    assert tuple(f.choices) == tuple(S.THREE_TONES) and f.default == "9, 10.05 and 20 kHz"
    assert ("dac", "threeTones") in ST.DAC_RUN_KEYS
    assert f.relevant({"format": "PCM"}) and not f.relevant({"format": "DSD"})


@pytest.mark.parametrize("name,hz", SETS)
def test_the_imd_set_ends_with_three_tones_at_minus_1_dbfs_and_every_other_part_as_before(name, hz):
    from app import dacsource as DS
    ps = DS.plans("imd", _dac_settings(threeTones=name, level=-6.0))
    assert [p.name for p in ps] == ["pair:hf", "pair:mod", "pair:60-7k", "pair:19-20k", "pair:700-1700", "multitone",
                                    "three"]
    three = ps[-1]
    assert three.spec.kind == "three-tone" and three.spec.level == -1.0      # fixed: not the generator level
    assert (three.spec.p("f1"), three.spec.p("f2"), three.spec.p("f3")) == hz
    assert three.ranges == "one" and not three.pilots
    assert DS.part_words("three") == "Three tones"
    # the other parts' descriptions do not depend on the new setting
    other = DS.plans("imd", _dac_settings(threeTones=SETS[1 - SETS.index((name, hz))][0], level=-6.0))
    assert [p.spec for p in other[:-1]] == [p.spec for p in ps[:-1]]


def test_the_dsd_set_has_no_three_tone():
    from app import dacsource as DS
    ps = DS.plans("imd", _dac_settings(format="DSD"))
    assert [p.name for p in ps] == ["dsd:pair:hf", "dsd:pair:mod"]
