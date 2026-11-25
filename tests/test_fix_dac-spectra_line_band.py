"""dac.spectra.line_power: a line below 0 Hz or above half the rate is not in the one-sided spectrum, so it reads no
power, whatever lies in the end bins; a line at 0 Hz or at half the rate still reads its bins. The one-sided
spectrum spans 0 to half the rate (dac.spectra.Spec)."""
import numpy as np
import pytest

from dac import spectra as S


def _ends(fs=48000.0, n=64):
    """A spectrum with power only in its DC and last bins (an even length, so the last bin is half the rate)."""
    k = n // 2 + 1
    pwr = np.zeros(k)
    pwr[0] = 1.0
    pwr[-1] = 2.0
    return S.Spec(f=np.arange(k) * fs / n, pwr=pwr, amp=np.sqrt(pwr), fs=fs, n=n, window_name="hann", nbw_bins=1.5)


@pytest.mark.parametrize("lobe", [0, None, 3])
def test_out_of_band_line_reads_nothing(lobe):
    sp = _ends()
    for f in (-sp.bin_hz, -0.5 * sp.bin_hz, -1.0, sp.fs / 2.0 + 1.0, sp.fs / 2.0 + sp.bin_hz,
              sp.fs / 2.0 + 0.6 * sp.bin_hz):
        assert S.line_power(sp, f, lobe) == 0.0, f


@pytest.mark.parametrize("lobe", [0, None, 3])
def test_end_lines_still_read(lobe):
    sp = _ends()
    assert S.line_power(sp, 0.0, lobe) == pytest.approx(1.0)
    assert S.line_power(sp, sp.fs / 2.0, lobe) == pytest.approx(2.0)
