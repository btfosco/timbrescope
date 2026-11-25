"""Exponential averaging through the windows whose noise readings are taken through Hann instead (Kaiser 5, Kaiser 7,
Bartlett: app.engine.LEAKY_FOR_NOISE): THD+N, the noise and the SNR are read from Hann's spectrum of the same blocks
averaged as the setting says, each block weighed (1 - 1/N) as much as the next newer one (app.engine.exp_weights),
as they are through Hann chosen. With the residual in the newest of 16 blocks alone and Averages 4, that block holds
1 / sum(0.75^j, j = 0..15) = 0.25253 of the average; an equal average gives it 1/16."""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer

SHARE = 1.0 / sum(0.75 ** j for j in range(16))


def _raw():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=7, noise=False)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -6.0, "fft": 8192, "range": 0, "xtalk": "Off", "avg": 16}})
    raw = E.ACQUIRE["thd"](E.Ctx(q, s))
    rng = np.random.default_rng(11)
    for c in "LR":
        a = raw.arrays[c].astype(float)
        a[-1] += rng.normal(0.0, 1e-3, a.shape[1])            # the residual in the newest block alone (oldest first)
        raw.arrays[c] = a
    return raw


def _read(raw, win, avg_type, avg):
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -6.0, "fft": 8192, "range": 0, "xtalk": "Off", "avg": 16}})
    g = dict(s["thd"], win=win, avgType=avg_type, avg=avg)
    s = dict(s, thd=g)
    return E.ANALYSE["thd"](raw, s)["channels"]["L"]


def test_the_share_through_hann():
    raw = _raw()
    exp, power = _read(raw, "Hann", "Exponential", 4), _read(raw, "Hann", "Power", 16)
    assert exp["thdnLevel"] - power["thdnLevel"] == pytest.approx(10 * math.log10(SHARE * 16), abs=0.02)


@pytest.mark.parametrize("win", ["Kaiser 5", "Kaiser 7", "Bartlett"])
def test_the_hann_fallback_weighs_the_blocks_as_set(win):
    raw = _raw()
    hann = _read(raw, "Hann", "Exponential", 4)
    other = _read(raw, win, "Exponential", 4)
    assert other["noiseWindow"] == "Hann"
    for k in ("thdnLevel", "noiseLevel", "thdn", "snr"):
        assert other[k] is not None and other[k] == pytest.approx(hann[k], abs=0.01), k
    power = _read(raw, "Hann", "Power", 16)
    assert other["thdnLevel"] - power["thdnLevel"] == pytest.approx(10 * math.log10(SHARE * 16), abs=0.02)
