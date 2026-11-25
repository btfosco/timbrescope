"""Removed bins beside the standard's notch [design Decision 8] say the width they were applied at. On the remainder's
spectrum a removed band is never narrower than the window's main lobe (dac.spectra.notch_as_applied): at a 20 Hz tone
the 6.67 Hz asked at Q 3 is widened to the lobe, five Hann bins of the remainder's blocks (29.3 Hz for a half-second
record at 192 kHz, the blocks being fine enough for the low-pass sum's 20 Hz end), an effective Q of 0.68, outside
AES17's 1.2 to 3 [AES17 5.2.8]. The words give the width applied, the width asked (which the fitted lines are taken out
over) and that the effective Q is out of range."""
import pytest

import tests.test_dac_aes17 as TA
from dac import filters as F
from dac import meas
from dac import spectra as SP
from dac.clock import coherent as C
from dac.sim.dac import SimulatedDac


def _least(part, ch="L"):
    n = C.remainder_block(len(part.split.remainder[ch]), part.grid.fs, lo=F.LOWPASS_LO_HZ)
    return (2 * SP.LOBE_BINS["hann"] + 1) * part.grid.fs / n


def test_a_widened_removed_bins_notch_says_its_applied_width_and_q():
    for name, proc, key, kw in (("t1", "aes17.thdn", "thdnRemovedBins", {"level": -1.0}),
                                ("t60", "aes17.dynamic_range", "dynamicRangeRemovedBins", {"level": -60.0})):
        part = TA._part(name, TA._sine(48000, freq=20.0, **kw), SimulatedDac(filter="sharp", noise_v=2e-6),
                        fs=192000)
        least = _least(part)
        assert least > 20.0 / 3.0
        res = meas.run(proc, TA._inp({name: part}, l2=2.0))
        words = [n for n in res.reading(key, "L").notes if "removed bins" in n]
        assert len(words) == 1, res.reading(key, "L").notes
        w = words[0]
        assert f"removed bins {F._W.num(least, 'Hz')} wide" in w, w
        assert "widened from 6.67 Hz" in w, w
        assert F._W.sig(20.0 / least) in w and "outside" in w and "1.2 to 3" in w, w


def test_the_range_check_of_removed_bins_is_on_their_width():
    asked = F.Notch(20.0, 3.0, "removed-bins")
    assert asked.in_aes17_range
    wide = F.Notch(20.0, 3.0, "removed-bins", width_hz=58.6, widened_from_hz=asked.width)
    assert not wide.in_aes17_range
    assert pytest.approx(20.0 / 58.6) == 20.0 / wide.width
