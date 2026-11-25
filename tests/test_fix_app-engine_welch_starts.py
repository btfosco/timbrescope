"""The effective number of averages of live blocks whose starts are not evenly spaced (blocks dropped from the live
record): Welch's count from each pair's own separation within a record, not from one median hop laid over every
block [design F4/F5 5]. The pairwise form, (sum a)^2 / sum_i sum_j a_i a_j rho(|s_i - s_j|), is the program's own
extension of that section's formula to uneven spacing; for even spacing it is the same count."""
import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import measure as M

FS = 48000
N = 8192
H = N // 8


def _pairwise(win, starts, weights=None):
    # independent of the code under test: every pair, its own separation, the window's overlap correlation squared
    w = M.window(win, N)
    a = np.ones(len(starts)) if weights is None else np.asarray(weights, float)
    den = 0.0
    for i, si in enumerate(starts):
        for j, sj in enumerate(starts):
            d = abs(si - sj)
            rho = 0.0 if d >= N else float(np.dot(w[:N - d], w[d:]) / np.dot(w, w)) ** 2
            den += a[i] * a[j] * rho
    return float(a.sum() ** 2 / den)


def _live_noise(starts, avg_type="Power"):
    g = ST.validate_patch(ST.defaults(), {"noise": {"fft": N, "avg": len(starts), "avgType": avg_type, "win": "Hann"}})
    rng = np.random.default_rng(7)
    m = len(starts)
    x = {c: 1e-5 * rng.standard_normal(max(starts) + N) for c in "LR"}
    arrs = {c: np.stack([x[c][s:s + N] for s in starts]) for c in "LR"}
    meta = {"input_range": 0, "fft": N, "avg": m, "overloaded": False, "block_starts": list(starts),
            "block_segments": [0] * m, "in_wiring": "balanced", "load_ohms": 0.0, "live": True}
    return E.ANALYSE["noise"](E.Raw("noise", FS, arrs, meta), g), g


@pytest.mark.parametrize("win,want,median", [("rect", 2.2655, 1.3763), ("hann", 2.2053, 1.4662)])
def test_two_pairs_far_apart_count_as_two_pairs_by_themselves(win, want, median):
    # starts 0, h, 16h, 17h at h = N/8: two overlapping pairs a record apart. The median hop laid over all four gave
    # 1.38 (rectangular) and 1.47 (Hann), and the gates' count rounded it to one
    starts = [0, H, 16 * H, 17 * H]
    assert _pairwise(win, starts) == pytest.approx(want, abs=1e-4)
    assert M.effective_averages_of(M.window(win, N), H, 4) == pytest.approx(median, abs=1e-4)
    sp = M.average_spectra([np.random.default_rng(i).standard_normal(N) for i in range(4)], FS, win)
    E.effective_averages(sp, starts, [0] * 4)
    assert sp.effective == pytest.approx(_pairwise(win, starts), rel=1e-9)
    assert sp.averages == 2                                   # the gates' count


def test_two_pairs_far_apart_through_the_live_analysis():
    starts = [0, H, 16 * H, 17 * H]
    want = _pairwise("hann", starts)
    r, _ = _live_noise(starts)
    assert r["effectiveAverages"] == pytest.approx(want, abs=1e-3)
    st = r["channels"]["L"]["blocks"]
    assert st["effective"] == pytest.approx(want, abs=1e-3) and st["independent"] == 2


def test_a_single_missed_block():
    starts = [i * H for i in range(9) if i != 3]
    want = _pairwise("hann", starts)
    r, _ = _live_noise(starts)
    assert r["effectiveAverages"] == pytest.approx(want, abs=1e-3)
    assert r["channels"]["L"]["blocks"]["effective"] == pytest.approx(want, abs=1e-3)
    # exponentially weighted, each block's weight on its own pair separations
    r, g = _live_noise(starts, "Exponential")
    assert r["effectiveAverages"] == pytest.approx(_pairwise("hann", starts, E.exp_weights(g["noise"], len(starts))), abs=1e-3)


def test_even_spacing_is_unchanged():
    starts = [i * H for i in range(8)]
    sp = M.average_spectra([np.random.default_rng(i).standard_normal(N) for i in range(8)], FS, "hann")
    E.effective_averages(sp, starts, [0] * 8)
    assert sp.effective == M.effective_averages_of(M.window("hann", N), H, 8)
    assert sp.effective == pytest.approx(_pairwise("hann", starts), rel=1e-9)
