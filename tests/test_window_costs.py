"""What each window costs, what a tone leaks through it, and the overlap figures [design F4/F5 2, 4, 5 and 6]:
qa403.measure.window_costs, window_leak_db, leakage_limited, recommended_overlap, effective_averages.

Heinzel, Ruediger and Schilling, "Spectrum and spectral density estimation by the Discrete Fourier transform (DFT)"
(2002), cited as [Heinzel 2002] and "his" below, is the reference: his Table 2, Table 4 and the window descriptions of
his Appendices C and D. Of our ten windows he lists five exactly as we build them (rectangular C.1, Bartlett C.2, Hann
C.4, Hamming C.5, the four-term Blackman-Harris C.6 "BH92"; each checked against his formula below). He does not list
ours: the flat-top (the five-term one we use is close to his FTSRS, D.2.4, but not it: its last coefficient is 0.0322
against his 0.028), Kaiser 5, 7 and 14 (his Kaiser is ours, parameterised by alpha = beta / pi, but his Table 4 has
alpha 2 to 7 in steps of a half, and ours are 1.59, 2.23 and 4.46), or the Dolph-Chebyshev. Those five are checked a
second way that shares no code with window_costs; the arithmetic itself is also held to every other window he tabulates
(his Kaiser table, the Nuttall, Salvatore, instrument makers' and HFT flat-tops), built here from his coefficients."""
import math
import pathlib
import re
import time
from decimal import Decimal, getcontext

import numpy as np
import pytest

from dac import spectra as S
from qa403 import measure as M

N = 65536


def half_unit(decimals: int) -> float:
    """Agreement to the precision printed: within half a unit of the last digit given (and rounding's own eps)."""
    return 0.5 * 10.0 ** -decimals + 1e-9


def cosine_sum(c, n):
    """w_j = sum_k c_k cos(2 pi k j / n): Heinzel's equations (85), (123) and (160)."""
    z = 2 * np.pi * np.arange(n) / n
    return sum(ck * np.cos(k * z) for k, ck in enumerate(c))


# ---- the windows he lists: his figures, and his definition is ours ------------------------------------------------

def _his_definition(name, n):
    j = np.arange(n)
    z = 2 * np.pi * j / n
    return {"rect": np.ones(n),                                                     # (55)
            "bartlett": np.where(2 * j / n <= 1, 2 * j / n, 2 - 2 * j / n),         # (59), (60)
            "hann": (1 - np.cos(z)) / 2,                                             # (70)
            "hamming": 0.54 - 0.46 * np.cos(z),                                      # (75)
            "blackmanharris": 0.35875 - 0.48829 * np.cos(z) + 0.14128 * np.cos(2 * z) - 0.01168 * np.cos(3 * z),  # (80)
            }[name]


# name: (NENBW bins, first zero bins, e_max dB, highest side lobe dB, where bins), his C.1, C.2, C.4, C.5, C.6
LISTED = {"rect": (1.0000, 1.00, -3.9224, -13.3, 1.43),
          "bartlett": (1.3333, 2.00, -1.8242, -26.5, 2.86),
          "hann": (1.5000, 2.00, -1.4236, -31.5, 2.36),
          "hamming": (1.3628, 2.00, -1.7514, -42.7, 4.50),
          "blackmanharris": (2.0044, 4.00, -0.8256, -92.0, 4.52)}


@pytest.mark.parametrize("name", sorted(LISTED))
def test_the_four_costs_of_the_windows_heinzel_lists_agree_with_his_figures(name):
    assert np.array_equal(M.window(name, N), M.window(name, N))
    assert np.max(np.abs(M.window(name, N) - _his_definition(name, N))) < 1e-12        # his entry is our window
    nenbw, zero, emax, psll, at = LISTED[name]
    c = M.window_costs(name, N)
    assert abs(c.enbw_bins - nenbw) <= half_unit(4)
    assert abs(c.main_lobe_bins - 2 * zero) <= 2 * half_unit(2)
    assert abs(c.first_minimum_bins - zero) <= half_unit(2)
    assert abs(c.between_bins_db - emax) <= half_unit(4)
    assert abs(c.worst_in_bin_db - emax) <= half_unit(4)       # none of these ripples: the worst is at half a bin
    assert abs(c.highest_side_lobe_db - psll) <= half_unit(1)
    assert abs(c.side_lobe_at_bins - at) <= half_unit(2)
    assert c.between_bins_db <= 0 and c.highest_side_lobe_db < 0


# alpha: (highest side lobe dB, NENBW, first zero, e_max dB): his Table 4; beta = pi alpha
KAISER_TABLE = {2.0: (-45.9, 1.4963, 2.24, -1.4527), 2.5: (-57.6, 1.6519, 2.69, -1.2010),
                3.0: (-69.6, 1.7952, 3.16, -1.0226), 3.5: (-81.9, 1.9284, 3.64, -0.8900),
                4.0: (-94.4, 2.0533, 4.12, -0.7877), 4.5: (-107.0, 2.1712, 4.61, -0.7064),
                5.0: (-119.8, 2.2830, 5.10, -0.6403), 5.5: (-132.6, 2.3898, 5.59, -0.5854),
                6.0: (-145.5, 2.4920, 6.08, -0.5392), 6.5: (-158.4, 2.5902, 6.58, -0.4998),
                7.0: (-171.4, 2.6848, 7.07, -0.4657)}
KAISER_AT = {3.0: 3.32, 4.0: 4.25, 5.0: 5.20}                  # where the side lobe is, his C.8 text


def test_his_kaiser_is_ours_and_his_kaiser_table_holds():
    for name, beta in (("kaiser5", 5.0), ("kaiser7", 7.0), ("kaiser14", 14.0)):
        z = 2 * np.arange(N) / N - 1                            # his (110), (111): I0(pi alpha sqrt(1 - z^2)) / I0(pi alpha)
        assert np.max(np.abs(M.window(name, N) - np.i0(beta * np.sqrt(1 - z * z)) / np.i0(beta))) < 1e-12
    for alpha, (psll, nenbw, zero, emax) in KAISER_TABLE.items():
        c = M.window_costs_of(np.kaiser(N + 1, np.pi * alpha)[:N], f"kaiser alpha {alpha}")
        assert abs(c.highest_side_lobe_db - psll) <= half_unit(1), alpha
        assert abs(c.enbw_bins - nenbw) <= half_unit(4), alpha
        assert abs(c.first_minimum_bins - zero) <= half_unit(2), alpha
        assert abs(c.between_bins_db - emax) <= half_unit(4), alpha
        if alpha in KAISER_AT:
            assert abs(c.side_lobe_at_bins - KAISER_AT[alpha]) <= half_unit(2), alpha


# name: (coefficients c_k, NENBW, first zero, e_max dB, highest side lobe dB, where): his Tables 3 and 5, his C.7.1 to
# C.7.7, D.1.1 to D.1.6, D.2.1, D.2.2, D.2.4 and D.3.1 to D.3.9
OTHERS = {
    "Nuttall3": ((0.375, -0.5, 0.125), 1.9444, 3.00, -0.8630, -46.7, 3.33),
    "Nuttall3a": ((0.40897, -0.5, 0.09103), 1.7721, 3.00, -1.0453, -64.2, 4.49),
    "Nuttall3b": ((0.4243801, -0.4973406, 0.0782793), 1.7037, 3.00, -1.1352, -71.5, 3.64),
    "Nuttall4": ((0.3125, -0.46875, 0.1875, -0.03125), 2.3100, 4.00, -0.6184, -60.9, 4.30),
    "Nuttall4a": ((0.338946, -0.481973, 0.161054, -0.018027), 2.1253, 4.00, -0.7321, -82.6, 5.45),
    "Nuttall4b": ((0.355768, -0.487396, 0.144232, -0.012604), 2.0212, 4.00, -0.8118, -93.3, 4.57),
    "Nuttall4c": ((0.3635819, -0.4891775, 0.1365995, -0.0106411), 1.9761, 4.00, -0.8506, -98.1, 6.48),
    "SFT3F": ((0.26526, -0.5, 0.23474), 3.1681, 3.00, 0.0082, -31.7, 3.37),
    "SFT4F": ((0.21706, -0.42103, 0.28294, -0.07897), 3.7970, 4.00, 0.0041, -44.7, 4.33),
    "SFT5F": ((0.1881, -0.36923, 0.28702, -0.13077, 0.02488), 4.3412, 5.00, -0.0025, -57.3, 5.31),
    "SFT3M": ((0.28235, -0.52105, 0.19659), 2.9452, 3.00, -0.0115, -44.2, 5.50),
    "SFT4M": ((0.241906, -0.460841, 0.255381, -0.041872), 3.3868, 4.00, -0.0067, -66.5, 10.50),
    "SFT5M": ((0.209671, -0.407331, 0.281225, -0.092669, 0.0091036), 3.8852, 5.00, 0.0039, -89.9, 5.12),
    "FTNI": ((0.2810639, -0.5208972, 0.1980399), 2.9656, 3.00, 0.0169, -44.4, 3.23),
    "FTHP": ((1.0, -1.912510941, 1.079173272, -0.1832630879), 3.4279, 4.00, 0.0096, -70.4, 4.65),
    "FTSRS": ((1.0, -1.93, 1.29, -0.388, 0.028), 3.7702, 4.72, -0.0156, -76.6, 5.37),
    "HFT70": ((1, -1.90796, 1.07349, -0.18199), 3.4129, 4.00, -0.0065, -70.4, 4.65),
    "HFT95": ((1, -1.9383379, 1.3045202, -0.4028270, 0.0350665), 3.8112, 5.00, 0.0044, -95.0, 7.49),
    "HFT90D": ((1, -1.942604, 1.340318, -0.440811, 0.043097), 3.8832, 5.00, -0.0039, -90.2, 5.58),
    "HFT116D": ((1, -1.9575375, 1.4780705, -0.6367431, 0.1228389, -0.0066288), 4.2186, 6.00, -0.0028, -116.8, 7.52),
    "HFT144D": ((1, -1.96760033, 1.57983607, -0.81123644, 0.22583558, -0.02773848, 0.00090360),
                4.5386, 7.00, 0.0021, -144.1, 7.07),
    "HFT169D": ((1, -1.97441842, 1.65409888, -0.95788186, 0.33673420, -0.06364621, 0.00521942, -0.00010599),
                4.8347, 8.00, 0.0017, -169.5, 10.41),
    "HFT196D": ((1, -1.979280420, 1.710288951, -1.081629853, 0.448734314, -0.112376628, 0.015122992, -0.000871252,
                 0.000011896), 5.1134, 9.00, 0.0013, -196.2, 9.06),
    "HFT223D": ((1, -1.98298997309, 1.75556083063, -1.19037717712, 0.56155440797, -0.17296769663, 0.03233247087,
                 -0.00324954578, 0.00013801040, -0.00000132725), 5.3888, 10.00, -0.0011, -223.0, 11.38),
    "HFT248D": (S.HFT248D, 5.6512, 11.00, 0.0009, -248.4, 13.37),
}


# His HFT169D coefficients are printed to 8 decimals: a rounding of 5e-9 is the size of a -169 dB side lobe, and the
# window built from them is -167.9 dB down (the direct sum at his location says so too). HFT196D and on, printed to 9
# to 12 decimals, agree with his figures.
PRINTED_SHORT = {"HFT169D": -167.88}
# Three of his side lobe levels are off by more than half his last digit, though under one: the direct sum at the lobe
# he names reads Nuttall4c -98.166 dB (he prints -98.1), SFT4M -66.555 (-66.5), and HFT144D -144.065 (-144.1), whose
# lobe at 17.50 bins is a little higher, -144.050. They are held to one unit.
ONE_UNIT = {"Nuttall4c", "SFT4M", "HFT144D"}


@pytest.mark.parametrize("name", sorted(OTHERS))
def test_the_arithmetic_holds_for_every_other_window_heinzel_tabulates(name):
    c_k, nenbw, zero, emax, psll, at = OTHERS[name]
    w = cosine_sum(c_k, N)
    c = M.window_costs_of(w, name)
    assert abs(c.enbw_bins - nenbw) <= half_unit(4)
    assert abs(c.first_minimum_bins - zero) <= half_unit(2)
    # his e_max is the worst anywhere within half a bin; these flat-tops' tops are equiripple, as far above the peak
    # inside the bin as under it at half a bin, and the sign he prints is either
    assert abs(abs(c.worst_in_bin_db) - abs(emax)) <= half_unit(4)
    tol = 0.01 if name in PRINTED_SHORT else 2 * half_unit(1) if name in ONE_UNIT else half_unit(1)
    assert abs(c.highest_side_lobe_db - PRINTED_SHORT.get(name, psll)) <= tol
    # where he puts the highest side lobe there is one as high as ours to his precision (several of these windows have
    # two or more alike: there his location and ours may name different ones)
    his = db(heinzel_a(w, np.linspace(at - 0.006, at + 0.006, 121))).max()
    assert his >= c.highest_side_lobe_db - half_unit(1)
    if abs(c.side_lobe_at_bins - at) > half_unit(2):
        assert abs(his - c.highest_side_lobe_db) <= half_unit(1)


def test_a_flat_top_ripples_inside_the_bin_and_the_worst_error_follows_it():
    # SFT3F's response rises 0.0082 dB above the peak inside the bin and is back near it at half a bin (Heinzel D.1.1)
    c = M.window_costs_of(cosine_sum(OTHERS["SFT3F"][0], N))
    assert c.worst_in_bin_db > 0 and abs(c.worst_in_bin_db) > abs(c.between_bins_db)


# ---- our windows a second way: direct sums by Heinzel's (43) to (46), zero-padded transforms, Parseval -------------

def heinzel_a(w, f):
    """|W(f)| / |W(0)| by Heinzel's equations (43) to (46): the symmetric window's cosine sum, no FFT. A window of odd
    length pairs every sample with its mirror and has no centre sample."""
    n = len(w)
    j = np.arange(1, (n + 1) // 2)
    centre = w[n // 2] if n % 2 == 0 else 0.0
    f = np.atleast_1d(np.asarray(f, dtype=float))
    out = np.empty(len(f))
    step = max(1, min(64, (1 << 25) // max(1, len(j))))        # a 1,048,576-point window: 64 offsets is 268 MB at once
    if n % 2 and w[0] != 0.0 and np.array_equal(w, w[::-1]):
        # symmetric about (n - 1) / 2 (the Equiripple at an odd length): the centre sample and each pair about it
        c = (n - 1) // 2
        jj = np.arange(c)
        for i0 in range(0, len(f), step):
            ff = f[i0:i0 + step, None]
            out[i0:i0 + step] = np.abs(w[c] + 2 * np.sum(w[jj] * np.cos(np.pi * ff * (2 * jj - (n - 1)) / n), axis=1))
        return out / np.sum(w)
    for i0 in range(0, len(f), step):
        ff = f[i0:i0 + step, None]
        a0 = centre + 2 * np.sum(w[j] * np.cos(np.pi * ff * (2 * j / n - 1)), axis=1)
        ar = w[0] + np.cos(np.pi * f[i0:i0 + step]) * a0
        ai = np.sin(np.pi * f[i0:i0 + step]) * a0
        out[i0:i0 + step] = np.sqrt(ar * ar + ai * ai)
    return out / np.sum(w)


def db(a):
    return 20 * np.log10(np.maximum(a, 1e-30))


BIG = 1048576
# Every window at 65,536 points, and the long-side-lobe-free ones (Kaiser and the equiripple, whose first null is deep
# and narrow) at other lengths: short, odd, the 48 kHz second, 131,072 and 1,048,576 (262,144 lies between those two
# and took a second of the file's time).
# The equiripple's first null and the -170 dB lobe after it are a few hundredths of a bin apart at most lengths: a
# search at sixteen points per bin steps over that lobe, and the second null is taken for the first.
SECOND_WAY = ([(name, N) for name in M.WINDOWS]
              + [(name, n) for name in ("kaiser5", "kaiser7", "kaiser14", "equiripple") for n in (4096, 131072)]
              + [("equiripple", n) for n in (1001, 1024, 32768, 48000)]
              + [("kaiser14", BIG), ("equiripple", BIG)])


@pytest.mark.parametrize("name,n", [("equiripple", 1001), ("equiripple", 4096), ("kaiser14", 48000),
                                    ("equiripple", BIG)])
def test_the_main_lobe_at_256_points_a_bin_is_the_direct_sum(name, n):
    # the chirp z-transform the first minimum is searched on, against Heinzel's direct sum at the same offsets, down to
    # the bottom of the main lobe (-176 to -194 dB here): within 1e-14 of the peak, -280 dB
    w = M.window(name, n)
    z = M._main_lobe(w, 7.0, M.COST_FINE)
    assert len(z) == 7 * M.COST_FINE + 1
    m = np.concatenate([np.arange(0, 8), np.arange(1590, 1700, 3), [7 * M.COST_FINE]])
    ref = heinzel_a(w, m / M.COST_FINE)
    assert np.max(np.abs(np.abs(z[m]) / np.sum(w) - ref)) < 1e-14
    assert abs(z[0]) == pytest.approx(np.sum(w), rel=1e-13)


@pytest.mark.parametrize("name,n", SECOND_WAY)
def test_each_cost_a_second_way(name, n):
    w = M.window(name, n)
    if name == "equiripple" and n % 2:
        assert np.max(np.abs(w - w[::-1])) == 0.0                       # symmetric about (n - 1) / 2: heinzel_a's other sum
    else:
        assert np.max(np.abs(w[1:] - w[1:][::-1])) < 1e-12             # symmetric about n/2, as (43) needs
    c = M.window_costs(name, n)
    # noise bandwidth by Parseval: the transform's power over its peak's
    X = np.fft.fft(w)
    assert np.sum(np.abs(X) ** 2) / np.abs(X[0]) ** 2 == pytest.approx(c.enbw_bins, rel=1e-12)
    # the error between bins: W at half a bin by the direct sum
    assert db(heinzel_a(w, 0.5))[0] == pytest.approx(c.between_bins_db, abs=1e-9)
    # the first minimum: lower than either side of it, and no minimum more than 6 dB down before it, scanned every
    # 0.002 bins (a fifth of the narrowest lobe met there, 0.07 bins wide at 1,048,576 points). At 1,048,576 points,
    # where the direct sums take three seconds a bin, the scan starts where the transform, sampled every 0.05 bins,
    # last stands more than 20 dB over the highest side lobe: a minimum missed before that would have a side lobe after
    # it standing 20 dB over every other
    x0 = c.first_minimum_bins
    lo_, at_, hi_ = heinzel_a(w, [x0 - 1e-3, x0, x0 + 1e-3])
    assert at_ <= lo_ and at_ <= hi_
    start = 0.002
    if n >= BIG:
        coarse = np.arange(0.5, x0, 0.05)
        start = coarse[np.flatnonzero(db(heinzel_a(w, coarse)) > c.highest_side_lobe_db + 20)[-1]]
    xs = np.arange(start, x0 - 0.004, 0.002)
    a = heinzel_a(w, xs)
    dips = [xs[i] for i in range(1, len(a) - 1) if a[i] < a[i - 1] and a[i] <= a[i + 1] and a[i] < 0.5]
    assert not dips, (dips, x0)
    # the highest side lobe: the direct sum there reads it, it is a maximum, and a zero-padded transform finds nothing
    # higher anywhere past the first minimum (its samples are under every lobe's top: the bound above holds at any
    # padding; below, the lobes met here are sampled within 0.05 dB of their tops at 32 points per bin, and at the 8
    # that 1,048,576 points can afford within 2 dB: Kaiser 14's first, from 4.57 to 4.9 bins, is read 1.9 dB under its
    # top at 4.625 and 4.75 bins; that top itself is the direct sums' just above)
    s_lo, s_at, s_hi = heinzel_a(w, [c.side_lobe_at_bins - 2e-3, c.side_lobe_at_bins, c.side_lobe_at_bins + 2e-3])
    assert db(s_at) == pytest.approx(c.highest_side_lobe_db, abs=0.01)
    assert s_at >= s_lo * (1 - 1e-6) and s_at >= s_hi * (1 - 1e-6)
    pad, under = (32, 0.05) if n <= 131072 else (8, 2.0)
    P = np.abs(np.fft.rfft(w, pad * n)) / np.sum(w)
    beyond = P[int(math.ceil((x0 + 0.05) * pad)):]
    assert db(beyond.max()) <= c.highest_side_lobe_db + 0.01
    assert db(beyond.max()) >= c.highest_side_lobe_db - under


def test_enbw_keeps_its_values_and_agrees_with_the_costs():
    # enbw() is unchanged: the cosine sums from their coefficients, Bartlett 4/3, Kaiser and the equiripple from the
    # window at 4096 points. The costs take the window at the length in use. The cosine sums agree to rounding;
    # Bartlett's sampled triangle is 4/3 + 8/(3 n^2) (6.2e-10 at 65,536 points); a sampled Kaiser's moves
    # with the length (its end samples are not zero), by 4e-8 for Kaiser 5 between 4096 and 65,536 points. The
    # equiripple moved when it became the cancellation-free (n - 1)-point design (2.516106 before, from the periodic
    # form of a 4097-point design): it is now an (n - 1)-point design and a zero, whose noise bandwidth in bins of n is
    # wider by about 2 ENBW / n, 1.2e-3 at 4096 points and 7.7e-5 at 65,536 (2.516116 to 2.516193 there), so the two
    # lengths differ by 1.14e-3.
    old = {"rect": 1.0, "bartlett": 4 / 3, "hamming": 1.362826, "hann": 1.5, "blackmanharris": 2.004353,
           "flattop": 3.770246, "kaiser5": 1.358964, "kaiser7": 1.569003, "kaiser14": 2.161126, "equiripple": 2.517335}
    tol = {"bartlett": 7e-10, "kaiser5": 5e-8, "kaiser7": 2.5e-8, "kaiser14": 3e-10, "equiripple": 1.2e-3}
    for name in M.WINDOWS:
        assert M.enbw(name) == pytest.approx(old[name], abs=5e-7), name
        assert M.window_costs(name, N).enbw_bins == pytest.approx(M.enbw(name), abs=tol.get(name, 1e-12)), name
    assert M.window_costs("bartlett", N).enbw_bins == pytest.approx(4 / 3 + 8 / (3 * N * N), abs=1e-13)
    n = 4096                                                         # at enbw()'s own length the two are one
    for name in ("kaiser5", "kaiser7", "kaiser14", "equiripple"):
        assert M.window_costs(name, n).enbw_bins == pytest.approx(M.enbw(name), abs=1e-12), name


# ---- the Dolph-Chebyshev: 170 dB at every length [design F4/F5 2, 6] -------------------------------------------------

# even and odd lengths: 4096 and 65,536 (powers of two), 131,072 and 262,144 (past the old construction's limit, where it
# was interpolated), 1,048,576, and two odd ones (period-matched lengths are not powers of two)
EQUIRIPPLE_LENGTHS = (4095, 4096, 65535, 65536, 131072, 262144, BIG)


@pytest.mark.parametrize("n", EQUIRIPPLE_LENGTHS)
def test_the_equiripple_is_170_db_down_at_every_length(n):
    c = M.window_costs("equiripple", n)
    assert c.highest_side_lobe_db == pytest.approx(-M.EQUIRIPPLE_DB, abs=0.5)
    w = M.window("equiripple", n)
    assert abs(w.max() - 1.0) < 1e-12
    if n % 2:
        # odd n: the n-point design, no zero, centred on (n - 1) / 2 [windows verdict, implementation note 2]
        assert w[0] > 0.0 and np.max(np.abs(w - w[::-1])) == 0.0
    else:
        assert w[0] == 0.0                                            # a zero, then the (n - 1)-point design
        assert np.max(np.abs(w[1:] - w[1:][::-1])) == 0.0             # w[k] = w[(n - k) mod n]: centred on n/2


def test_the_equiripple_at_a_million_points_is_within_half_a_db_of_170_down():
    assert M.window_costs("equiripple", BIG).highest_side_lobe_db == pytest.approx(-170.0, abs=0.5)


# [design F4/F5 2] asks the costs at a million points in under 2 s the first time. Held here without a clock (a
# wall-clock limit fails on a loaded machine): the work counted in transforms. A transform of n points is n log2 n
# units, a direct sum of n points at one offset n units; at 1,048,576 points the cold call (the Chebyshev design, the
# 16 FFTs of the grid, the chirp-z across the main lobe and about 50 direct sums for the refinements) is about 26
# FFTs of the window's length, and took 2 s here. Held at 40, so a slower method (the grid by direct sums, say: about
# 400,000 times as much) or a cache that forgets cannot pass. The count sees only the transforms and the direct sums
# (fft, ifft, rfft, irfft and _dtft); work done any other way (a sum by np.dot, say) is held by a ratio beside it: the
# cold call's time against the best of three FFTs of the window's length, taken together so the machine's speed and
# load cancel out. That is 100 to 160 FFTs' time here at every length (the design and the refinements' Python cost more
# than their transforms); held at 500.
COLD_FFTS_MOST = 40
COLD_FFT_TIMES_MOST = 500
_FFT = np.fft.fft                                    # the FFT the ratio is timed against, never a counted one


class _Transforms:
    """Counts the transforms numpy and window_costs do, in units of n log2 n of the window's length; `budget` (in
    those units) stops a call that goes past it at once, so a planted slow method fails fast."""

    class Over(Exception):
        pass

    def __init__(self, monkeypatch, n, budget=float("inf")):
        self.unit, self.budget, self.work, self.calls = n * math.log2(n), budget, 0.0, 0
        fft, ifft, rfft, irfft, dtft = np.fft.fft, np.fft.ifft, np.fft.rfft, np.fft.irfft, M._dtft

        def spend(units):
            self.calls += 1
            self.work += units
            if self.work > self.budget:
                raise _Transforms.Over(f"{self.work:.1f} FFTs of the window's length, more than {self.budget}")

        def size(a, n=None):
            return int(n if n is not None else np.shape(a)[-1])

        def counted_fft(a, n=None, *x, **k):
            m = size(a, n)
            spend(m * math.log2(max(m, 2)) / self.unit)
            return fft(a, n, *x, **k)

        def counted_ifft(a, n=None, *x, **k):
            m = size(a, n)
            spend(m * math.log2(max(m, 2)) / self.unit)
            return ifft(a, n, *x, **k)

        def counted_rfft(a, n=None, *x, **k):          # a real transform: half the complex one's work
            m = size(a, n)
            spend(0.5 * m * math.log2(max(m, 2)) / self.unit)
            return rfft(a, n, *x, **k)

        def counted_irfft(a, n=None, *x, **k):
            m = int(n) if n is not None else 2 * (np.shape(a)[-1] - 1)
            spend(0.5 * m * math.log2(max(m, 2)) / self.unit)
            return irfft(a, n, *x, **k)

        def counted_dtft(w, x):
            spend(len(w) * np.size(x) / self.unit)
            return dtft(w, x)

        monkeypatch.setattr(np.fft, "fft", counted_fft)
        monkeypatch.setattr(np.fft, "ifft", counted_ifft)
        monkeypatch.setattr(np.fft, "rfft", counted_rfft)
        monkeypatch.setattr(np.fft, "irfft", counted_irfft)
        monkeypatch.setattr(M, "_dtft", counted_dtft)


def _forget(name, n):
    """The costs, the window as applied and the Chebyshev design all forgotten, so a call is cold."""
    M._COSTS.pop((name, n), None)
    M._APPLIED.pop((name, n), None)
    M._CHEB_CACHE.pop((n - 1, M.EQUIRIPPLE_DB), None)


def _in_fft_times(call, n):
    """`call`'s time once, in FFTs of n points (the best of three, timed straight after it)."""
    t0 = time.perf_counter()
    call()
    took = time.perf_counter() - t0
    x = np.random.default_rng(3).standard_normal(n)
    best = math.inf
    for _ in range(3):
        t0 = time.perf_counter()
        _FFT(x)
        best = min(best, time.perf_counter() - t0)
    return took / max(best, 1e-12)


def test_the_first_call_at_a_million_points_is_quick_and_later_ones_are_kept(monkeypatch):
    _forget("equiripple", BIG)
    assert ("equiripple", BIG) not in M._COSTS and (BIG - 1, M.EQUIRIPPLE_DB) not in M._CHEB_CACHE
    cold = _Transforms(monkeypatch, BIG, budget=COLD_FFTS_MOST)
    got = []
    ratio = _in_fft_times(lambda: got.append(M.window_costs("equiripple", BIG)), BIG)
    c = got[0]
    assert ratio <= COLD_FFT_TIMES_MOST, f"the cold call took {ratio:.0f} FFTs' time"
    assert (BIG - 1, M.EQUIRIPPLE_DB) in M._CHEB_CACHE            # the design was built inside the counted call
    assert M.COST_STEPS < cold.work <= COLD_FFTS_MOST             # at least the grid's FFTs, and no more than allowed
    warm = _Transforms(monkeypatch, BIG)
    again = M.window_costs("equiripple", BIG)
    assert again is c and warm.calls == 0 and warm.work == 0.0     # kept: nothing transformed the second time


def test_the_transform_count_catches_a_slow_method_and_a_cache_that_forgets(monkeypatch):
    n = 65536
    # planted: the grid of |W|^2 by direct sums at every point, not by FFTs: stopped at once by the budget
    monkeypatch.setattr(M, "_grid_power", lambda w, steps=M.COST_STEPS: np.abs(
        M._dtft(w, np.arange((len(w) // 2) * steps + 1) / steps)) ** 2)
    _forget("equiripple", n)
    _Transforms(monkeypatch, n, budget=COLD_FFTS_MOST)
    with pytest.raises(_Transforms.Over):
        M.window_costs("equiripple", n)
    monkeypatch.undo()
    # planted: extra work the count does not see (direct sums by np.dot at 1000 offsets): the ratio sees it
    w = M.window("equiripple", n)
    k = np.arange(n)

    def with_sums():
        M.window_costs("equiripple", n)
        for f in range(1000):
            np.dot(w, np.exp(-2j * np.pi * (f + 0.5) * k / n))

    _forget("equiripple", n)
    unseen = _Transforms(monkeypatch, n, budget=COLD_FFTS_MOST)
    assert _in_fft_times(with_sums, n) > COLD_FFT_TIMES_MOST and unseen.work <= COLD_FFTS_MOST
    monkeypatch.undo()
    # planted: a transform through rfft is counted like the others
    rf = _Transforms(monkeypatch, n)
    np.fft.rfft(w)
    np.fft.irfft(np.fft.rfft(w), n)
    assert rf.calls == 3 and rf.work == pytest.approx(1.5)
    monkeypatch.undo()
    # planted: costs that are not kept: the second call transforms again
    monkeypatch.setattr(M, "_COSTS", type("Forgets", (dict,), {"__contains__": lambda self, k: False,
                                                                   "get": lambda self, k, d=None: d})())
    M.window_costs("hann", n)
    warm = _Transforms(monkeypatch, n)
    M.window_costs("hann", n)
    assert warm.calls > 0


def test_the_equiripple_at_a_million_points_against_65536():
    big, mid = M.window_costs("equiripple", BIG), M.window_costs("equiripple", N)
    # what it is, pinned, so a change to the window's computation at either length shows here
    assert mid.highest_side_lobe_db == pytest.approx(-170.0, abs=0.01)
    assert big.highest_side_lobe_db == pytest.approx(-170.0, abs=0.01)
    # the four costs agree: the noise bandwidth within 1e-4 (an (n - 1)-point design in bins of n is wider by about
    # 2 ENBW / n: 7.7e-5 at 65,536 points, 4.8e-6 at 1,048,576), the error between bins within 1e-4 dB, the main lobe
    # within 0.01 bins and both within 0.01 of the long design's 2 sqrt((arccosh(10^8.5) / pi)^2 + 1/4) = 12.940
    # (12.910 and 12.984 before, when the dropped end step met the first side lobe), the highest side lobe within
    # 0.02 dB
    assert big.enbw_bins == pytest.approx(mid.enbw_bins, rel=1e-4)
    assert mid.enbw_bins - big.enbw_bins == pytest.approx(2 * big.enbw_bins * (1 / N - 1 / BIG), rel=0.05)
    assert big.between_bins_db == pytest.approx(mid.between_bins_db, abs=1e-4)
    design = 2 * math.sqrt((math.acosh(10 ** (M.EQUIRIPPLE_DB / 20)) / math.pi) ** 2 + 0.25)
    assert big.main_lobe_bins == pytest.approx(mid.main_lobe_bins, abs=0.01)
    assert big.main_lobe_bins == pytest.approx(design, abs=0.01) and mid.main_lobe_bins == pytest.approx(design, abs=0.01)
    assert big.highest_side_lobe_db == pytest.approx(mid.highest_side_lobe_db, abs=0.02)


@pytest.mark.parametrize("n", [8, 9, 1001, 1024, 4095, 4096])
def test_every_window_is_centred_on_half_its_length(n):
    # w[k] = w[(n - k) mod n] for all ten at even n, and for all but the Equiripple at odd n: at odd n that is the
    # n-point design itself, centred on (n - 1) / 2 [windows verdict, implementation note 2]
    k = np.arange(n)
    for name in M.WINDOWS:
        w = M.window(name, n)
        if name == "equiripple" and n % 2:
            assert np.max(np.abs(w - w[::-1])) == 0.0, (name, n)
            continue
        assert np.max(np.abs(w - w[(n - k) % n])) <= 1e-12 * np.max(np.abs(w)), (name, n)


def _old_chebyshev(m, at_db):
    """The construction before the cancellation-free design (beta cos(pi k / m) formed directly), for comparison."""
    order = m - 1.0
    beta = np.cosh(np.arccosh(10 ** (at_db / 20.0)) / order)
    x = beta * np.cos(np.pi * np.arange(m) / m)
    p = np.zeros(m)
    hi, lo, mid = x > 1, x < -1, np.abs(x) <= 1
    p[hi] = np.cosh(order * np.arccosh(x[hi]))
    p[lo] = (2 * (m % 2) - 1) * np.cosh(order * np.arccosh(-x[lo]))
    p[mid] = np.cos(order * np.arccos(x[mid]))
    if m % 2:
        w = np.real(np.fft.fft(p))
        k = (m + 1) // 2
        w = np.concatenate((w[k - 1:0:-1], w[:k]))
    else:
        w = np.real(np.fft.fft(p * np.exp(1j * np.pi / m * np.arange(m))))
        k = m // 2 + 1
        w = np.concatenate((w[k - 1:0:-1], w[1:k]))
    return w / np.max(w)


def test_the_cancellation_free_design_is_the_old_one_where_that_kept_its_digits():
    # at 4095 points (the 4096-point window's design) beta - 1 is 1.1e-5 and the old arithmetic kept most of its
    # digits: the two agree to 1e-10 of the peak, 25 dB under the side lobes against the window's sum (the old one's
    # p_0 was out by 3e-11 of the peak, a constant on every sample, which the reference test below finds in it)
    for m in (4095, 4094):
        assert np.max(np.abs(M._chebyshev(m, M.EQUIRIPPLE_DB) - _old_chebyshev(m, M.EQUIRIPPLE_DB))) < 1e-10, m


# A reference made here in decimal arithmetic at 60 digits: T_M(beta cos(pi k / L)), M = L - 1, the design's frequency
# samples, which its transform at the grid's points must give back.
_PI = Decimal("3.14159265358979323846264338327950288419716939937510582097494459")


def _dcos(x):
    ctx = getcontext()
    x = x % (2 * _PI)
    if x > _PI:
        x -= 2 * _PI
    term, total, k, x2 = Decimal(1), Decimal(1), 0, x * x
    while True:
        k += 2
        term = -term * x2 / (k * (k - 1))
        if abs(term) < Decimal(10) ** -(ctx.prec + 2):
            return total
        total += term


def _dsin(x):
    return _dcos(x - _PI / 2)


def _dacos(z):
    th = Decimal(repr(math.acos(float(z))))
    for _ in range(8):                                   # Newton on cos: quadratic, from 16 digits to 60 in three
        s = _dsin(th)
        if s == 0:
            break
        th = th + (_dcos(th) - z) / s
    return th


def _dcheb(L, k):
    getcontext().prec = 60
    m = L - 1
    r = Decimal(10) ** (Decimal(M.EQUIRIPPLE_DB) / 20)
    a = (r + (r * r - 1).sqrt()).ln()
    beta = ((a / m).exp() + (-a / m).exp()) / 2
    z = beta * _dcos(_PI * k / L)
    if z >= 1:
        b = (z + (z * z - 1).sqrt()).ln()
        return float(((m * b).exp() + (-m * b).exp()) / 2 / r)
    return float(_dcos(m * _dacos(z)) / r)


def _samples(d):
    """The design's transform at the grid's points, about its centre: real for a symmetric design."""
    L = len(d)
    k = np.arange(L)
    return np.real(np.fft.fft(d) * np.exp(1j * np.pi * k * (L - 1) / L))


@pytest.mark.parametrize("L", [4095, 4094, 65535, 65534, BIG - 1])
def test_the_design_against_a_reference_in_sixty_digits(L):
    # the main lobe's samples (where beta cos(..) sits within 1e-9 of 1 and the old arithmetic lost its digits), the
    # first side lobes, and samples across the circle: each within 1e-12 of the peak, 70 dB under the side lobes
    ks = [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 13, 50, 1000, L // 4, L // 2 - 1]
    ref = np.array([_dcheb(L, k) for k in ks])
    got = _samples(M._chebyshev(L, M.EQUIRIPPLE_DB))
    got = got[ks] / got[0]
    assert np.max(np.abs(got - ref)) < 1e-12, (L, np.max(np.abs(got - ref)))
    assert np.max(np.abs(ref[ks.index(13):])) <= 10 ** (-M.EQUIRIPPLE_DB / 20) * (1 + 1e-12)   # the ripple: 170 dB down


def test_the_old_arithmetic_fails_the_same_reference():
    # the planted fault: the construction before the cancellation-free design, at 131,071 points (the 131,072-point
    # window's), reads its own samples wrong by far more than the bound above (it was 160.8 dB down there)
    L = 131071
    ks = [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 13]
    ref = np.array([_dcheb(L, k) for k in ks])
    old = _samples(_old_chebyshev(L, M.EQUIRIPPLE_DB))
    assert np.max(np.abs(old[ks] / old[0] - ref)) > 1e-10
    new = _samples(M._chebyshev(L, M.EQUIRIPPLE_DB))
    assert np.max(np.abs(new[ks] / new[0] - ref)) < 1e-12


# ---- the leak --------------------------------------------------------------------------------------------------------

def dirichlet(x, n):
    x = np.asarray(x, dtype=float)
    return np.exp(-1j * np.pi * x * (n - 1) / n) * np.sin(np.pi * x) / (n * np.sin(np.pi * x / n))


def _closed(name, x, n):
    a = M._COSINE_SUMS[name]                              # w = a0 - a1 cos z + a2 cos 2z - ...
    W = a[0] * dirichlet(x, n)
    for k in range(1, len(a)):
        W = W + (-1) ** k * a[k] / 2 * (dirichlet(x - k, n) + dirichlet(x + k, n))
    return np.abs(W) / a[0]


# The table's error against the transform itself: within this share of the largest |W| within TABLE_SPAN bins either
# side (the samples its interpolation spans), and a floor where the transform is rounding (1e-14 of the peak, -280 dB:
# the FFTs that make the table and the direct sums each round at about 1e-15 of it)
TABLE_REL = 2e-8
TABLE_SPAN = 0.8
TABLE_FLOOR = 1e-14


def test_the_leak_is_the_transform_at_that_length():
    # the cosine sums at finite n in closed form: shifted Dirichlet kernels, far out included, even and odd n
    rng = np.random.default_rng(3)
    for n in (N, 4095):
        x = np.concatenate([rng.uniform(0.01, 40, 40), rng.uniform(40, n / 2 - 1, 40)])
        for name in M._COSINE_SUMS:
            exact = _closed(name, x, n)
            env = np.max([_closed(name, x + d, n) for d in np.linspace(-TABLE_SPAN, TABLE_SPAN, 31)], axis=0)
            got = 10 ** (M.window_leak_db(name, n, x) / 20)
            assert np.all(np.abs(got - exact) <= TABLE_REL * env + TABLE_FLOOR), (name, n)
    # |W| is even and repeats every n bins; a true zero reads -600 dB at a sample and nothing above rounding near it;
    # a scalar gives a scalar
    n = N
    assert M.window_leak_db("hann", n, -3.3) == pytest.approx(float(M.window_leak_db("hann", n, 3.3)), abs=1e-9)
    assert M.window_leak_db("hann", n, 3.3 + n) == pytest.approx(float(M.window_leak_db("hann", n, 3.3)), abs=1e-6)
    assert float(M.window_leak_db("hann", n, 5.0)) <= -300 and np.ndim(M.window_leak_db("hann", n, 5.0)) == 0
    assert float(M.window_leak_db("rect", n, 0.0)) == pytest.approx(0.0, abs=1e-12)


@pytest.mark.parametrize("n", [4096, 4095, N])
def test_the_leak_table_against_direct_sums(n):
    # every window, at offsets drawn at random over the main lobe, the near side lobes and the whole spectrum, and
    # negative and beyond n (the table's symmetry and period)
    rng = np.random.default_rng(n)
    x = np.concatenate([rng.uniform(0, 16, 8), rng.uniform(16, 400, 6), rng.uniform(400, n / 2, 6),
                        -rng.uniform(0, 30, 3), n + rng.uniform(0, 30, 2), [0.0, 1.0, n / 2]])
    for name in M.WINDOWS:
        w, s1 = M._applied(name, n)
        exact = M._dtft(w, x) / s1
        env = np.max([np.abs(M._dtft(w, x + d)) / s1 for d in np.linspace(-TABLE_SPAN, TABLE_SPAN, 7)] + [np.abs(exact)], axis=0)
        got = M._leak(name, n, x)                         # with the phase, as leakage_limited's exact sum takes it
        assert np.all(np.abs(got - exact) <= TABLE_REL * env + TABLE_FLOOR), name
        # the kernel without the phase is real (to rounding) where the first sample is zero
        if M.window(name, n)[0] == 0.0:
            assert np.max(np.abs(M.window_kernel(name, n, x).imag)) < 1e-14, name


def test_the_leak_table_at_a_million_points():
    rng = np.random.default_rng(11)
    x = np.concatenate([rng.uniform(0, 16, 4), rng.uniform(16, BIG / 2, 4)])
    for name in ("kaiser14", "equiripple"):
        w, s1 = M._applied(name, BIG)
        exact = M._dtft(w, x) / s1
        env = np.max([np.abs(M._dtft(w, x + d)) / s1 for d in np.linspace(-TABLE_SPAN, TABLE_SPAN, 5)] + [np.abs(exact)], axis=0)
        assert np.all(np.abs(M._leak(name, BIG, x) - exact) <= TABLE_REL * env + TABLE_FLOOR), name


def test_offsets_sharing_a_fraction_read_as_scattered_ones():
    # every bin against one tone shares one set of weights; mixed in among other fractions each is weighted alone
    n = N
    many = 700 + np.arange(200) + 0.37
    mixed = np.concatenate([many, np.random.default_rng(2).uniform(0, 3000, 100)])
    for name in ("kaiser7", "equiripple", "rect"):
        assert np.max(np.abs(M.window_kernel(name, n, many) - M.window_kernel(name, n, mixed)[:200])) < 1e-15, name


def test_the_tables_are_kept_least_recently_used_first_out(monkeypatch):
    assert M.LEAK_TABLES_MAX >= 4 and M.LEAK_TABLE_BYTES_MAX >= 128 * 2 ** 20       # a million-point table is 67 MB
    saved = M._LEAK_TABLES.copy()
    M._LEAK_TABLES.clear()
    try:
        monkeypatch.setattr(M, "LEAK_TABLES_MAX", 3)
        for n in (512, 600, 700):
            M.leak_ratio("hann", n, 1.5)
        M.leak_ratio("hann", 512, 2.5)                     # used again: now the most recent
        M.leak_ratio("hann", 800, 1.5)                     # a fourth: the least recently used (600) goes
        assert list(M._LEAK_TABLES) == [("hann", 700), ("hann", 512), ("hann", 800)]
        t = M._leak_table("hann", 512)
        assert M._leak_table("hann", 512) is t             # kept, not made again
        # and the bytes: past the most allowed, only the newest is kept, however few
        monkeypatch.setattr(M, "LEAK_TABLE_BYTES_MAX", 1)
        M.leak_ratio("kaiser5", 1024, 1.5)
        assert list(M._LEAK_TABLES) == [("kaiser5", 1024)]
    finally:
        M._LEAK_TABLES.clear()
        M._LEAK_TABLES.update(saved)


def test_the_long_window_model_is_gone():
    # [design F4/F5 4]: one definition of leakage. The long-window model and its tables are retired, and nothing in the
    # program calls a function of that name
    for gone in ("leakage", "_kaiser_leakage", "_kaiser_edge", "_kernel", "_kernel_real", "_KERNEL_POINTS", "_CHEB_EXACT"):
        assert not hasattr(M, gone), gone
    root = pathlib.Path(__file__).resolve().parents[1]
    for pkg in ("app", "qa403", "dac"):
        for p in (root / pkg).rglob("*.py"):
            assert not re.search(r"(?<![\w.])(?:M|measure)\.leakage\(|(?<![\w])leakage\(", p.read_text()), p


@pytest.mark.parametrize("name", M.WINDOWS)
def test_the_leak_against_a_tone_through_the_window(name):
    # a tone half-way between bins, phases formed exactly: its spectrum is the window's transform at the tone and at
    # its mirror image, as leakage_limited's exact sum says
    n = 8192
    k2 = 2 * 300 + 1                                             # the tone at 300.5 bins: 2 x the bin, whole
    j = np.arange(n)
    phase = 0.7
    tone = np.cos(2 * np.pi * ((k2 * j) % (2 * n)) / (2 * n) + phase)
    w = M.window(name, n)
    X = np.fft.rfft(tone * w)
    amp = np.abs(X) * 2 / np.sum(w)                              # the amplitude reading, against the tone's own
    bins = np.arange(320, 3000)
    chk = M.leakage_limited(name, n, k2 / 2, 0.0, bins, -400.0, tone_phase=phase)
    ok = chk.leak_db > -200
    assert np.max(np.abs(db(amp[bins]) - chk.leak_db)[ok]) < 1e-4
    bound = M.leakage_limited(name, n, k2 / 2, 0.0, bins, -400.0)
    assert np.all(bound.leak_db >= chk.leak_db - 1e-9)           # without the phase: the most the two can make



def test_leakage_limited_scales_margin_and_floors():
    n = N
    bins = np.arange(4000, 4010)
    a = M.leakage_limited("hamming", n, 1000.5, 0.0, bins, -100.0)
    p = M.leakage_limited("hamming", n, 1000.5, 0.0, bins, -100.0, scale="power")
    assert np.allclose(a.leak_db - p.leak_db, 10 * np.log10(M.window_costs("hamming", n).enbw_bins))
    # the margin: a leak 9 dB under the floor is limited, 11 dB under is not
    lv = float(a.leak_db[0])
    assert M.leakage_limited("hamming", n, 1000.5, 0.0, bins[:1], lv + 9.0).limited[0]
    assert not M.leakage_limited("hamming", n, 1000.5, 0.0, bins[:1], lv + 11.0).limited[0]
    assert M.LEAK_MARGIN_DB == 10.0
    assert not M.leakage_limited("hamming", n, 1000.5, 0.0, bins[:1], lv + 9.0, margin_db=8.0).limited[0]
    # one floor for all, or one per bin; the worst; a tone level moves every leak with it
    per = M.leakage_limited("hamming", n, 1000.5, -20.0, bins, np.full(len(bins), -300.0))
    assert per.any and per.worst_db == pytest.approx(float(np.max(a.leak_db)) - 20.0, abs=1e-9)
    assert not M.leakage_limited("hamming", n, 1000.5, 0.0, bins, 0.0).any
    assert M.leakage_limited("hamming", n, 1000.5, 0.0, bins, 0.0).worst_db is None
    with pytest.raises(ValueError):
        M.leakage_limited("hamming", n, 1000.5, 0.0, bins, 0.0, scale="volts")
    with pytest.raises(ValueError):
        M.leakage_limited("hamming", n, 1000.5, 0.0, bins, 0.0, combine="max")


def test_a_band_reading_is_tested_on_its_sums():
    # one bin over its floor less the margin flags a reading a bin or two wide; a band of thousands of bins sums that
    # bin with the rest, and only the leak summed over the floor summed counts
    n = N
    near = np.arange(1006, 1007)                                       # 5.5 bins from a tone at 1000.5, through Kaiser 14
    far = np.arange(1006, 9006)
    one = M.leakage_limited("kaiser14", n, 1000.5, 0.0, near, -400.0, scale="power")
    fl = float(one.leak_db[0]) + 5.0                                   # that bin's leak 5 dB under the floor: within the margin
    each = M.leakage_limited("kaiser14", n, 1000.5, 0.0, far, fl, scale="power")
    summed = M.leakage_limited("kaiser14", n, 1000.5, 0.0, far, fl, scale="power", combine="sum")
    assert each.any and each.limited[0] and each.combine == "each"
    assert not summed.any and summed.worst_db is None
    # the sums are the powers summed, in dB
    assert summed.leak_total_db == pytest.approx(10 * np.log10(np.sum(10 ** (summed.leak_db / 10))), abs=1e-9)
    assert summed.floor_total_db == pytest.approx(fl + 10 * np.log10(len(far)), abs=1e-9)
    assert summed.leak_total_db < summed.floor_total_db - M.LEAK_MARGIN_DB
    # a floor low enough that the summed leak stands within the margin of it: flagged, the worst the summed leak
    lo_fl = summed.leak_total_db - 10 * np.log10(len(far)) + 5.0
    s2 = M.leakage_limited("kaiser14", n, 1000.5, 0.0, far, lo_fl, scale="power", combine="sum")
    assert s2.any and s2.worst_db == pytest.approx(s2.leak_total_db, abs=1e-12)
    with pytest.raises(ValueError):
        M.window_costs("nuttall", n)
    with pytest.raises(ValueError):
        M.window_costs_of(np.ones(4))


# ---- one recording through all ten windows, twice --------------------------------------------------------------------

FS = 48000
K0 = 1000
READ = np.arange(8000, 16001)                     # 5.9 to 11.7 kHz: offsets 7000 to 15000 bins from the tone
FLOOR_DB = -140.0                                 # the noise per bin, power, against the tone's (1 V RMS)
# between bins the leak (tone and image) stands over the floor less the margin through these, and 18 dB or more under
# it through the others; on a bin it is 18 dB or more under it through all ten
LIMITED_BETWEEN = {"rect", "hamming", "flattop", "kaiser5", "kaiser7"}


def _recording(offset):
    sigma = 10 ** (FLOOR_DB / 20) * math.sqrt(N / 2)
    noise = np.random.default_rng(5).normal(0.0, sigma, N)
    j = np.arange(N)
    k2 = int(round(2 * (K0 + offset)))
    tone = math.sqrt(2) * np.cos(2 * np.pi * ((k2 * j) % (2 * N)) / (2 * N))
    return tone + noise, noise, sigma


@pytest.mark.parametrize("offset", [0.0, 0.5])
def test_one_recording_through_all_ten_windows(offset):
    x, noise, sigma = _recording(offset)
    truth = sigma ** 2 / (N / 2)                                  # V^2 per bin
    band = M.band_power(M.spectrum(noise, FS, "rect"))            # this noise's own power in 20 Hz to 20 kHz
    flagged = set()
    for name in M.WINDOWS:
        c = M.window_costs(name, N)
        sp = M.spectrum(x, FS, name)
        sd_db = 10 * np.log10(1 + M.noise_rel_sd(name, len(READ), 1, median=False))
        reads_db = 10 * np.log10(np.mean(sp.pwr[READ]) / truth)
        chk = M.leakage_limited(name, N, K0 + offset, 0.0, READ, FLOOR_DB, scale="power")
        if chk.any:
            flagged.add(name)
            assert reads_db > 10 * sd_db, name                    # the reading departs, as the flag says
        else:
            assert abs(reads_db) < 4 * sd_db, name                # the noise density agrees within its scatter
        # the tone's level: on a bin its own bin reads it; half-way it reads low by the error between bins
        peak_db = 20 * np.log10(sp.amp[K0])
        assert abs(peak_db - (c.between_bins_db if offset else 0.0)) < 0.003, name
        assert abs(peak_db) <= abs(c.between_bins_db) + 0.003, name
        if not offset:
            r = M.analyse_tone(x, FS, K0 * FS / N, window_name=name)
            assert r.level_dbv == pytest.approx(0.0, abs=0.001), name
            sd_thdn = 10 * np.log10(1 + M.noise_rel_sd(name, int(19980 / (FS / N)), 1, median=False))
            assert abs(r.thdn_db - 10 * np.log10(band)) < 4 * sd_thdn, name     # THD+N: the noise, through every window
    assert flagged == (LIMITED_BETWEEN if offset else set())


# ---- overlap and the effective number of averages [design F4/F5 5; Heinzel 2002, section 10] -------------------------

def test_one_definition_of_the_overlap_figures():
    assert S.overlap_correlation is M.overlap_correlation and S.flatness is M.overlap_flatness
    assert S.effective_averages is M.effective_averages_of and S._hop is M.overlap_hop


def test_recommended_overlap_and_the_figures_beside_it_against_heinzel():
    # Hann (his C.4): 50.0 %, amplitude flatness 1.000, power flatness 0.707, overlap correlation 0.167
    assert M.recommended_overlap("hann", 8192) == pytest.approx(0.500, abs=1e-9)
    w = M.window("hann", 8192)
    assert M.overlap_flatness(w, 0.5) == pytest.approx(1.000, abs=half_unit(3))
    assert M.overlap_flatness(w, 0.5, power=True) == pytest.approx(0.707, abs=half_unit(3))
    assert M.overlap_correlation(w, M.overlap_hop(8192, 0.5)) == pytest.approx(0.167, abs=half_unit(3))
    # HFT248D (his D.3.9): 84.1 %, 0.934, 0.659, 0.080; it is dac.spectra's window, not one of measure's ten. The
    # three figures at 65,536 points: at 8192 the hop rounds to 1302 samples and the power flatness reads 0.6585
    h = S.window("hft248d", 8192)
    assert M.recommended_overlap_of(h) == pytest.approx(0.841, abs=1e-9)
    assert S.recommended_overlap("hft248d") == pytest.approx(0.841, abs=1e-9)
    h = S.window("hft248d", N)
    assert M.overlap_flatness(h, 0.841) == pytest.approx(0.934, abs=half_unit(3))
    assert M.overlap_flatness(h, 0.841, power=True) == pytest.approx(0.659, abs=half_unit(3))
    assert M.overlap_correlation(h, M.overlap_hop(N, 0.841)) == pytest.approx(0.080, abs=half_unit(3))
    # his others among ours: Bartlett and Hamming 50.0 % (C.2, C.5), Blackman-Harris 66.1 % (C.6)
    assert M.recommended_overlap("bartlett", 8192) == pytest.approx(0.500, abs=1e-9)
    assert M.recommended_overlap("hamming", 8192) == pytest.approx(0.500, abs=1e-9)
    assert M.recommended_overlap("blackmanharris", 8192) == pytest.approx(0.661, abs=1e-9)
    assert M.recommended_overlap("hann", 8192) is M.recommended_overlap("hann", 8192)       # kept


def test_effective_averages_against_heinzels_correlation():
    # Hann at 50 %: only neighbours overlap, so M / (1 + 2 (1 - 1/M) c^2) with his c = 0.167, taken to his three
    # figures: c anywhere from 0.1665 to 0.1675
    for m in (2, 8, 100):
        got = M.effective_averages("hann", 8192, m)                     # at its recommended overlap
        lo_, hi_ = (m / (1 + 2 * (1 - 1 / m) * c * c) for c in (0.1675, 0.1665))
        assert lo_ <= got <= hi_
        assert M.effective_averages("hann", 8192, m, overlap=0.0) == m      # no overlap: the number of blocks
    # HFT248D at 84.1 %: six neighbours overlap; the sum taken here from the correlations directly
    h = S.window("hft248d", 8192)
    hop = M.overlap_hop(8192, 0.841)
    m = 40
    rho = [float(np.dot(h[:8192 - k * hop], h[k * hop:]) / np.dot(h, h)) ** 2 for k in range(1, 7)]
    assert M.effective_averages_of(h, hop, m) == pytest.approx(m / (1 + 2 * sum((1 - k / m) * r for k, r in
                                                                                  enumerate(rho, 1))), rel=1e-12)
    assert M.effective_averages_of(h, 8192, m) == m


@pytest.mark.parametrize("which,overlap", [("hann", None), ("hft248d", None), ("hann", 0.75), ("hft248d", 0.93)])
def test_effective_averages_match_the_scatter_of_simulated_averages(which, overlap):
    # at the recommended overlap (None: Hann 50 %, HFT248D 84.1 %) the effective number is near the count, which is
    # what makes it the recommended one; overlapped further the count is visibly wrong and the effective number not
    n, m, trials = 512, 12, 500
    w = S.window(which, n)
    r = M.recommended_overlap_of(w) if overlap is None else overlap
    hop = M.overlap_hop(n, r)
    m_eff = M.effective_averages_of(w, hop, m)
    rng = np.random.default_rng(17)
    est = []
    for _ in range(trials):
        x = rng.normal(0, 1, (m - 1) * hop + n)
        blk = np.stack([x[i * hop:i * hop + n] * w for i in range(m)])
        est.append(np.mean(np.abs(np.fft.rfft(blk, axis=1)[:, 8:n // 2 - 8]) ** 2, axis=0))
    est = np.array(est)
    rel_var = float(np.mean(est.var(axis=0) / est.mean(axis=0) ** 2))
    assert rel_var * m_eff == pytest.approx(1.0, abs=0.04)
    if overlap is None:
        assert m_eff > 0.94 * m
    else:
        assert m_eff < 0.7 * m and abs(rel_var * m - 1.0) > 0.4


def test_effective_averages_is_the_finite_count_form():
    # M / (1 + 2 sum_k (1 - k/M) rho_k), rho_k = c(k hop)^2, is the variance of a mean of M blocks exactly; the
    # form n / (1 + 2 sum rho_j) of [design F4/F5 5] is its limit for many blocks (both textbook: the variance of a
    # mean of correlated estimates). Two Hann blocks at 50 %: 1.946 against 1.895,
    # and the scatter of 4000 simulated averages tells them apart (its own error is under 0.3 %)
    n, m, trials = 512, 2, 4000
    w = M.window("hann", n)
    hop = M.overlap_hop(n, 0.5)
    c = M.overlap_correlation(w, hop)
    m_eff = M.effective_averages_of(w, hop, m)
    assert m_eff == pytest.approx(m / (1 + 2 * (1 - 1 / m) * c * c), rel=1e-12)
    limit = m / (1 + 2 * c * c)
    rng = np.random.default_rng(17)
    x = rng.normal(0, 1, (trials, (m - 1) * hop + n))
    blk = np.stack([x[:, i * hop:i * hop + n] * w for i in range(m)], axis=1)
    est = np.mean(np.abs(np.fft.rfft(blk, axis=2)[:, :, 8:n // 2 - 8]) ** 2, axis=1)
    rel_var = float(np.mean(est.var(axis=0) / est.mean(axis=0) ** 2))
    assert rel_var * m_eff == pytest.approx(1.0, abs=0.01)
    assert rel_var * limit < 0.985                                   # the many-block form counts too few here
