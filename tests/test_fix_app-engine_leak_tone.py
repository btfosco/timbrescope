"""Noise & hum's leakage message takes the largest tone in the capture [design F4/F5 4], not the largest in the band the
noise is summed over: the noise density is read at fixed frequencies whatever that band, and a tone beside one of
them leaks into it however narrow the band is."""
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


def test_a_narrow_noise_band_keeps_the_density_beside_a_tone_flagged():
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 32768, "avg": 2, "mains": 60, "win": "Hann"}})
    raw = E.ACQUIRE["noise"](E.Ctx(_qa(seed=4, hum=[(60.0, 3e-5), (1000.37, 1e-2)]), s))
    wide = E.ANALYSE["noise"](raw, s)
    narrow_s = ST.validate_patch(s, {"noise": {"band": "Custom", "lo": 40.0, "hi": 80.0}})
    narrow = E.ANALYSE["noise"](raw, narrow_s)
    a, b = wide["channels"]["L"], narrow["channels"]["L"]
    assert b["density"]["at"]["1000"] == a["density"]["at"]["1000"]          # the density's own bins: unchanged
    assert a["leakLimited"] and "density:1000" in a["leakLimited"]["readings"]
    lk = b["leakLimited"]
    assert lk and "density:1000" in lk["readings"]
    assert lk["toneHz"] == a["leakLimited"]["toneHz"] == pytest.approx(1000.37, abs=0.05)
    assert lk["each"]["density:1000"] == a["leakLimited"]["each"]["density:1000"]
