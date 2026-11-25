"""The Equiripple at an odd transform length is the symmetric design of that length itself, with no zero put before
it: n odd makes the Chebyshev degree n - 1 even and the centre (n - 1) / 2 a whole sample, nothing dropped
[design errata, "The windows" (the windows verdict, implementation note 2)]. A zero before a 4094-point design moved
the centre half a sample and turned every line's phase in the transform."""
import math

import numpy as np
import pytest

from qa403 import measure as M


def _textbook(m, at_db):
    # independent of the code under test: Dolph's construction, T_M(beta cos(pi k / m)) round the circle, inverted
    # and centred, formed directly (good to well under 1e-9 at these lengths)
    order = m - 1
    beta = math.cosh(math.acosh(10 ** (at_db / 20)) / order)
    x = beta * np.cos(np.pi * np.arange(m) / m)
    t = np.where(np.abs(x) <= 1, np.cos(order * np.arccos(np.clip(x, -1, 1))),
                 np.cosh(order * np.arccosh(np.maximum(np.abs(x), 1.0))) * np.where(x < 0, (-1.0) ** order, 1.0))
    w = np.real(np.fft.ifft(t))
    w = np.roll(w, (m - 1) // 2)
    return w / w.max()


@pytest.mark.parametrize("n", [9, 1001, 4095])
def test_an_odd_length_is_the_symmetric_design_of_that_length(n):
    w = M.window("equiripple", n)
    ref = _textbook(n, M.EQUIRIPPLE_DB)
    assert len(w) == n
    assert np.max(np.abs(w - ref)) < 1e-9
    assert np.max(np.abs(w - w[::-1])) == 0.0                     # w[k] = w[n - 1 - k]: centred on (n - 1) / 2
    W, R = np.fft.fft(w), np.fft.fft(ref)
    assert np.max(np.abs(W - R)) < 1e-9 * np.abs(R).max()         # the complex transform, phase and all


def test_an_even_length_keeps_its_zero():
    w = M.window("equiripple", 4096)
    assert w[0] == 0.0 and np.max(np.abs(w[1:] - _textbook(4095, M.EQUIRIPPLE_DB))) < 1e-9
