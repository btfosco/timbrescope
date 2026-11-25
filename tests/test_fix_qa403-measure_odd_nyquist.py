"""A window of odd length n: |W(x)| mirrors about n/2, a half bin past the last whole bin, so the highest side lobe is
searched up to n/2 itself [design F4/F5 2: the largest |W(x)| beyond the first minimum]. A symmetric 25-point Hann
times 1 + 0.8 (-1)^j has its highest side lobe at 12.5 bins, 20 log10 0.8 = -1.94 dB; a search stopped at bin 12 read
-2.94 dB at 12.06."""
import numpy as np
import pytest

from qa403 import measure as M


def _direct(w, lo, hi, points=200001):
    # independent: |W| by a plain sum at every point of a fine grid, both ends included
    x = np.linspace(lo, hi, points)
    j = np.arange(len(w))
    wz = np.abs(np.exp(-2j * np.pi * np.outer(x, j) / len(w)) @ w)
    i = int(np.argmax(wz))
    return 20 * np.log10(wz[i] / abs(np.sum(w))), x[i]


def test_the_odd_length_search_reaches_half_the_length():
    n = 25
    j = np.arange(n)
    w = np.hanning(n) * (1 + 0.8 * (-1.0) ** j)
    c = M.window_costs_of(w)
    want_db, want_at = _direct(w, c.first_minimum_bins + 1e-6, n / 2)
    assert want_at == pytest.approx(12.5) and want_db == pytest.approx(20 * np.log10(0.8), abs=1e-3)
    assert c.highest_side_lobe_db == pytest.approx(want_db, abs=1e-3)
    assert c.side_lobe_at_bins == pytest.approx(12.5, abs=1e-3)


@pytest.mark.parametrize("n", [25, 101])
def test_an_odd_window_with_no_lobe_there_is_unchanged(n):
    # the plain symmetric Hann: its highest side lobe is the first, well inside the old search
    w = np.hanning(n)
    c = M.window_costs_of(w)
    want_db, _ = _direct(w, c.first_minimum_bins + 1e-6, n / 2)
    assert c.highest_side_lobe_db == pytest.approx(want_db, abs=1e-3)
