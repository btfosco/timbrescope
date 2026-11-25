"""A line the coarse search can't tell from the one it looks for is never taken for it [design 8.1, 8.3].

The search looks OFFSET_SEARCH_PPM either side of each line. 8000 Hz, a USB frame rate on a clock of its own
[design 8.3], lies 876 ppm above 7993 Hz; and the image of the rate-check tone [design 6.2] lies 100 Hz above it,
1234 ppm at a DAC rate of 176.4 kHz. Taken for the line, either gives the DAC's clock that far off: a capture with
the USB line alone must be refused (the pilots then give the ratio [design 8.5]), and the rate-check tone must be
timed by itself, not by its image, whichever of the two is the larger in the spectrum."""
import math

import numpy as np
import pytest

from dac import model as M
from dac.clock import fit as F
from dac.errors import Refused
from dac.signals import make
from dac.sim.dac import SimulatedDac, capture, lines_of

T0 = 1.0


def _hum(x, fs, hz, dbv, phase):
    k = np.arange(len(x))
    return x + 10.0 ** (dbv / 20.0) * math.sqrt(2.0) * np.cos(2.0 * math.pi * hz * k / fs + phase)


def _played(sig, **kw):
    d = SimulatedDac(**kw)
    d.play(rate=sig.spec.rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    return d


@pytest.mark.parametrize("dbv", [-60.0, -80.0])
def test_a_usb_line_alone_is_not_taken_for_7993_hz(dbv):
    fs = 48000
    pair = make(M.spec("pair", 48000, params={"name": "mod"}))
    assert 7993.0 in {ln.freq for ln in pair.lines}
    left, right = capture(SimulatedDac(), fs, T0, 2 * fs)
    with pytest.raises(Refused) as e:
        F.fit_report(_hum(left, fs, 8000.0, dbv, 0.3), _hum(right, fs, 8000.0, dbv, 1.1), fs, 48000, pair.lines)
    assert e.value.code == "no_strong_line"


def test_the_pair_beside_a_usb_line_is_still_timed():
    fs = 48000
    pair = make(M.spec("pair", 48000, params={"name": "mod"}))
    left, right = capture(_played(pair, ppm=20.0), fs, T0, 2 * fs)
    rep = F.fit_report(_hum(left, fs, 8000.0, -60.0, 0.3), _hum(right, fs, 8000.0, -60.0, 1.1), fs, 48000,
                       pair.lines)
    assert rep.reference_hz == 7993.0
    assert abs(rep.clock.ppm - 20.0) < 1e-3, rep.clock.ppm


@pytest.mark.parametrize("filt", ["sharp", "none"])
@pytest.mark.parametrize("rate,ppm", [(176400, 20.0), (176400, -300.0), (176400, 300.0), (96000, 20.0),
                                      (96000, -1000.0)])
def test_the_rate_check_tone_is_timed_by_itself_not_its_image(filt, rate, ppm):
    """At 176.4 kHz the image lies inside the tone's search at -300 and +20 ppm; at 96 kHz it is 2184 ppm above the
    tone, and comes inside at -1000 ppm. The other cases are the same check with the image outside."""
    fs = 192000
    sig = make(M.spec("ratecheck", rate))
    left, right = capture(_played(sig, ppm=ppm, filter=filt), fs, T0, fs)
    rep = F.fit_report(left, right, fs, rate, sig.lines)
    # the image, 1234 ppm away when taken for the tone, is not fitted alongside: it leaks a little into the tone's
    # phase (some 0.1 ppm over a 1 s record)
    assert abs(rep.clock.ppm - ppm) < 0.5, (filt, ppm, rep.clock.ppm)



def test_an_image_alone_is_not_taken_for_the_rate_check_tone():
    """A peak where the image of the rate-check tone stands, and nothing where the tone would be: it could be the tone
    at +1254 ppm or its image at +20 ppm, and is not timed."""
    fs, rate, ppm = 192000, 176400, 20.0
    sig = make(M.spec("ratecheck", rate))
    f = sig.lines[0].freq
    k = np.arange(fs)
    x = 0.5 * np.cos(2 * np.pi * (rate - f) * (1 + ppm * 1e-6) * k / fs + 0.4)
    x = x + 1e-6 * np.random.default_rng(3).standard_normal(fs)
    with pytest.raises(Refused) as e:
        F.fit_report(x, x, fs, rate, sig.lines)
    assert e.value.code == "no_strong_line"
