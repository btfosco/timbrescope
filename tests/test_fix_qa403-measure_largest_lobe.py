"""The leakage message's tone is the largest in the capture [design F4/F5 4], found by the power of its lobe, not its
tallest bin, and looked for everywhere outside the fundamental's own lobe (or its spread), not outside THD+N's
notch. A line half a bin off and 1 dB stronger than a fundamental on its bin peaks 0.4 dB lower through Hann, and
the tallest bin was the fundamental's; a stronger line 100 bins off, inside the octave notch, or 9 bins off (13.2 Hz,
past ±10 Hz but within the notch and a lobe more), was never looked at. (A line inside ±10 Hz is read with the
fundamental, as a spread tone, and is not a separate one.)"""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

FS = 48000
N = 32768
K = 683                                     # the generator's 1000 Hz, rounded to the FFT
BIN = FS / N


def test_a_line_between_bins_stronger_than_the_fundamental_is_found():
    j = np.arange(N)
    kl = 1500.5
    x = math.sqrt(2) * np.cos(2 * np.pi * K * j / N) + math.sqrt(2) * 10 ** (1 / 20) * np.cos(2 * np.pi * kl * j / N + 0.4)
    sp = M.spectrum(x, FS, "hann")
    assert sp.pwr[1500] < sp.pwr[K]                           # its tallest bin under the fundamental's
    fund_power = float(sp.pwr[K - 2:K + 3].sum())
    got = E.largest_tone(sp, K * BIN, fund_power, 2 * BIN)
    assert got is not None
    assert got[0] == pytest.approx(kl * BIN, abs=0.01 * BIN)
    assert 10 * math.log10(got[1] / fund_power) == pytest.approx(1.0, abs=0.05)


def _run(f_line, line_rms, notch, monkeypatch):
    found = []
    real = E.largest_tone

    def spy(*a, **k):
        r = real(*a, **k)
        found.append(r)
        return r

    monkeypatch.setattr(E, "largest_tone", spy)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=5, hum=[(f_line, line_rms)])
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -20.0, "fft": N, "range": 0, "xtalk": "Off", "notch": notch}})
    E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(q, s)), s)
    return found


@pytest.mark.parametrize("bins,notch", [(9, "±10 Hz (QA40x)"), (100, "One octave (AES17-2015)")])
def test_a_stronger_line_inside_the_notch_is_the_largest_tone(monkeypatch, bins, notch):
    f_line = (K + bins) * BIN
    found = _run(f_line, 0.1 * 10 ** (3 / 20), notch, monkeypatch)     # the tone 0.1 V, the line 3 dB over it
    assert found and all(f is not None and f[0] == pytest.approx(f_line, abs=0.05) for f in found), found


def test_a_quieter_line_beside_the_fundamental_leaves_it_the_largest(monkeypatch):
    found = _run((K + 9) * BIN, 0.1 * 10 ** (-3 / 20), "±10 Hz (QA40x)", monkeypatch)
    assert found and all(f is None for f in found)
