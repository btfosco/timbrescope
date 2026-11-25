"""Noise & hum's leakage message takes the largest tone in the capture [design F4/F5 4] by the power its lobe holds,
not by its tallest bin: through Rectangle a line half a bin off peaks 3.9 dB under its power, so a 60 Hz line on its
bin at -20 dBV outranked a line 2 dB stronger half a bin off, and the message named the weaker line's leak."""
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer

N = 32768
BIN = 48000 / N
HUM_HZ = 41 * BIN                       # 60.06 Hz, on its bin
HALF_HZ = 700.5 * BIN                   # half a bin off, far from any mains multiple's lobe


def _qa(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    return q


def test_the_leak_tested_is_the_line_with_the_most_power():
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": N, "avg": 2, "mains": 60, "win": "Rectangle"}})
    raw = E.ACQUIRE["noise"](E.Ctx(_qa(seed=4, hum=[(HUM_HZ, 0.1), (HALF_HZ, 0.1 * 10 ** (2 / 20))]), s))
    r = E.ANALYSE["noise"](raw, s)
    lk = r["channels"]["L"]["leakLimited"]
    assert lk is not None
    assert lk["toneHz"] == pytest.approx(HALF_HZ, abs=0.05)
