"""Noise & hum's leakage message looks for the largest tone over the whole capture [design F4/F5 4], up to half the
rate: a tone above 0.45 x the rate (22 kHz at 48 kHz) is captured, and through a window with high side lobes it leaks
into the bins the hiss is read from. It was looked for only up to 0.45 x the rate, so the message named nothing."""
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def _qa(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    return q


def test_a_tone_above_the_band_top_is_the_tone_the_message_names():
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 32768, "avg": 2, "mains": 60, "win": "Rectangle"}})
    raw = E.ACQUIRE["noise"](E.Ctx(_qa(seed=4, hum=[(22000.37, 1e-2)]), s))
    assert raw.fs == 48000
    lk = E.ANALYSE["noise"](raw, s)["channels"]["L"]["leakLimited"]
    assert lk and "hiss" in lk["readings"]
    assert lk["toneHz"] == pytest.approx(22000.37, abs=0.1)


def test_the_low_end_still_reaches_the_band_on_a_coarse_transform(monkeypatch):
    # at 4096 points Hann's lobe past DC ends at 35 Hz: a 25 Hz tone in a 20 Hz to 20 kHz band is the tone the leakage
    # is judged from, not its own skirt at 46.9 Hz
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 4096, "avg": 4, "mains": 60, "win": "Hann"}})
    raw = E.ACQUIRE["noise"](E.Ctx(_qa(seed=4, hum=[(25.3, 0.3)]), s))
    judged = []
    real = E.leak_limited

    def seen(sp, f_t, *a, **k):
        judged.append(f_t)
        return real(sp, f_t, *a, **k)

    monkeypatch.setattr(E, "leak_limited", seen)
    E.ANALYSE["noise"](raw, s)
    assert judged and all(abs(f - 25.3) < 2.0 for f in judged), judged
