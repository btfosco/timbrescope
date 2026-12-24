"""What versions after 0.59.0 changed on purpose in AES17's figures and in how the analyzer's own is read, put back as
0.59.0 had it: the runs stored before (tests/char_golden.py, tests/peak_golden.py) are then still compared figure for
figure and word for word, so nothing else in them has moved. Each change has tests of its own, named here."""
import functools
import math

import numpy as np


def put_back(monkeypatch):
    """monkeypatch: pytest's, or its MonkeyPatch in a script."""
    from app import characterise as CH
    from dac import capture as C
    from dac.meas import aes17 as A
    from dac.meas import checks as K

    # a loopback figure between two distances read off the line between them, now the larger of the two
    # (tests/test_dacfix_ae_analyzers_own.py)
    by_under_now = C._by_under

    def by_under(points, u, hold_further):
        if points and min(points) <= u <= max(points):
            return C._interp(list(points), list(points.values()), u), None
        return by_under_now(points, u, hold_further)
    monkeypatch.setattr(C, "_by_under", by_under)
    monkeypatch.setattr(C, "larger_between", lambda points, u: "")

    # no noise saved above the audio band, now for AES17 6.4.3 (tests/test_dacfix_ae_out_of_band_noise.py)
    monkeypatch.setattr(CH, "high_noise_dbv", lambda x, fs: None)

    # the two methods' time-domain chain half-way down at 20 Hz, now flat there (tests/test_dacfix_ae_chain_low_edge.py)
    @functools.lru_cache(maxsize=16)
    def fir(fs, lo, hi):
        a = K.CHAIN_STOP_DB + 20.0 * math.log10(2.0)
        n = int(math.ceil((a - 7.95) / (14.36 * 40.0 / fs))) + 1
        n += 1 - n % 2
        k = np.arange(n) - (n - 1) / 2.0
        hi = hi + 20.0
        h = 2.0 * hi / fs * np.sinc(2.0 * hi / fs * k) - 2.0 * lo / fs * np.sinc(2.0 * lo / fs * k)
        return h * np.kaiser(n, K._chain_kaiser_beta(a))
    monkeypatch.setattr(K, "chain_band_fir", fir)

    # no word of an L2 saved without its input range, as the stand-ins for a DAC check here save it
    # (tests/test_dacfix_ae_range_pairs.py)
    on_range, of_run = A.l2_on_range, A._l2_of_run

    def l2_on_range(*args):
        v, words = on_range(*args)
        return v, words.replace("; " + A.L2_RANGE_NOT_SAVED, "")

    def l2_of_run(ctx, ch):
        v, notes = of_run(ctx, ch)
        return v, [n for n in notes if n != A.L2_RANGE_NOT_SAVED]
    monkeypatch.setattr(A, "l2_on_range", l2_on_range)
    monkeypatch.setattr(A, "_l2_of_run", l2_of_run)

    # the ladder's levels compared on the 0 dBV range's basis whatever ranges they were read on, now on the basis the most
    # of them can be put on (tests/test_dacfix_ae_range_pairs.py)
    monkeypatch.setattr(A, "_common_basis", lambda ctx, ranges: 0)

    # the ladder's shortfall on the graph of its THD+N, now a graph of its own (tests/test_dacfix_ae_graph_quantities.py)
    monkeypatch.setattr(A, "SHORTFALL_GRAPH", ("levels", "dB"))
